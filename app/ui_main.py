import os
import sys
import shutil
from typing import Optional
from PyQt6.QtCore import Qt, pyqtSignal, QThread, QTimer, QEvent
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTextEdit,
    QPushButton, QComboBox, QSplitter, QFrame, QDialog, QProgressBar,
    QMessageBox, QLineEdit, QCheckBox, QGroupBox, QStatusBar,
    QCompleter, QSizePolicy, QScrollArea, QGridLayout, QKeySequenceEdit,
    QFileDialog, QApplication, QSlider, QTabWidget
)
from PyQt6.QtGui import QKeySequence, QShortcut

from app.config import (
    config, LANGUAGES, APP_DIR, APP_VERSION, get_windows_drives,
    get_effective_models_root, resolve_nllb_model_dir
)
from app.languages_data import (
    get_language_info, get_display_name, get_sorted_languages
)
from app.i18n import tr, UI_LANGUAGES
from app.translator_nllb import nllb_translator
from app.translator_lmstudio import lmstudio_translator
from app.model_downloader import (
    ModelDownloader, Cudnn9Downloader, WHISPER_CATALOG, is_whisper_model_complete
)
from app.speech_recognizer import (
    VoiceInputController, speech_engine, list_audio_input_devices
)
from app.audio_devices import (
    list_audio_output_devices,
    get_endpoint_volume_and_mute,
    set_endpoint_volume,
)
from app.voice_commands import (
    parse_voice_commands,
    render_tokens_for_plain_editor,
    COMMAND_ACTION_KEYS,
    get_effective_trigger,
    get_effective_phrases,
    get_preset_for_lang,
)
from app.tts_service import tts_service
from app.hotkey_service import (
    set_clipboard_text, get_clipboard_text,
    pynput_to_qt, qt_to_pynput
)
from app.ui_snippet import ScreenSnipper, pixmap_to_base64
from app.theme import (
    is_dark_mode, get_palette, get_main_window_qss,
    get_dialog_qss, AudioWaveformWidget, VuLevelMeterWidget,
    install_combo_hover_view, ComboHoverDelegate, HoverListView
)


def format_app_window_title() -> str:
    base = tr("app_title")
    if "Local Translator" in base:
        return base.replace("Local Translator", f"Local Translator v{APP_VERSION}", 1)
    return f"{base} (v{APP_VERSION})"


class VoiceLaunchCardButton(QFrame):
    """
    Two-line studio voice recording launch button (Auto-stop vs Continuous Manual),
    matching the Adobe Audition-inspired light & dark UI mockup.
    """

    clicked = pyqtSignal()

    def __init__(self, variant: str = "autostop", parent=None):
        super().__init__(parent)
        self.variant = variant  # "autostop" | "manual"
        self.is_active_recording = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(48)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 5, 10, 5)
        lay.setSpacing(8)

        self.icon_lbl = QLabel("🎤" if variant == "autostop" else "🎙", self)
        self.icon_lbl.setFixedWidth(22)
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.icon_lbl)

        v = QVBoxLayout()
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(1)
        self.title_lbl = QLabel("", self)
        self.sub_lbl = QLabel("", self)
        v.addWidget(self.title_lbl)
        v.addWidget(self.sub_lbl)
        lay.addLayout(v, 1)

        self.retranslate()
        self.apply_style()

    def retranslate(self):
        sec = str(config.get("stt_silence_seconds", 1.8) or 1.8).replace(".", ",")
        if self.variant == "autostop":
            prefix = "⏹ " if self.is_active_recording else ""
            self.title_lbl.setText(f"{prefix}{tr('voice_rec_autostop_title')}")
            self.sub_lbl.setText(tr("voice_rec_autostop_sub").format(sec=sec))
        else:
            prefix = "⏹ " if self.is_active_recording else ""
            self.title_lbl.setText(f"{prefix}{tr('voice_rec_manual_title')}")
            self.sub_lbl.setText(tr("voice_rec_manual_sub"))

    def set_recording_active(self, active: bool):
        self.is_active_recording = active
        self.retranslate()
        self.apply_style()

    def apply_style(self):
        dark = is_dark_mode()
        obj_name = f"voiceCard_{self.variant}"
        self.setObjectName(obj_name)

        if self.variant == "autostop":
            if dark:
                bg = "#1e3a8a" if self.is_active_recording else "#142238"
                hover = "#1d4ed8" if self.is_active_recording else "#1b3152"
                bdr = "2px solid #60a5fa" if self.is_active_recording else "1px solid #2563eb"
                t_col = "#ffffff" if self.is_active_recording else "#bfdbfe"
                s_col = "#dbeafe" if self.is_active_recording else "#60a5fa"
            else:
                bg = "#dbeafe" if self.is_active_recording else "#eff6ff"
                hover = "#bfdbfe" if self.is_active_recording else "#e0f2fe"
                bdr = "2px solid #2563eb" if self.is_active_recording else "1px solid #93c5fd"
                t_col = "#1e3a8a"
                s_col = "#2563eb"
        else:
            if dark:
                bg = "#4c1d95" if self.is_active_recording else "#211836"
                hover = "#5b21b6" if self.is_active_recording else "#2e224d"
                bdr = "2px solid #c4b5fd" if self.is_active_recording else "1px solid #7c3aed"
                t_col = "#ffffff" if self.is_active_recording else "#e9d5ff"
                s_col = "#ede9fe" if self.is_active_recording else "#a78bfa"
            else:
                bg = "#ede9fe" if self.is_active_recording else "#f5f3ff"
                hover = "#ddd6fe" if self.is_active_recording else "#ede9fe"
                bdr = "2px solid #7c3aed" if self.is_active_recording else "1px solid #c4b5fd"
                t_col = "#4c1d95"
                s_col = "#7c3aed"

        self.setStyleSheet(f"""
            QFrame#{obj_name} {{
                background-color: {bg};
                border: {bdr};
                border-radius: 8px;
            }}
            QFrame#{obj_name}:hover {{
                background-color: {hover};
            }}
        """)
        self.icon_lbl.setStyleSheet("font-size: 17px; background: transparent; border: none;")
        self.title_lbl.setStyleSheet(f"color: {t_col}; font-size: 12px; font-weight: 700; background: transparent; border: none;")
        self.sub_lbl.setStyleSheet(f"color: {s_col}; font-size: 10px; font-weight: 500; background: transparent; border: none;")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


def make_compact_combo(combo: QComboBox, min_chars: int = 12) -> QComboBox:
    """Prevent QComboBox with long item labels from stretching parent layouts horizontally & enable hover highlight."""
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(min_chars)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    install_combo_hover_view(combo)
    return combo


def get_gpu_display_name() -> str:
    """Detect NVIDIA GPU name dynamically so UI shows the user's real GPU."""
    if sys.platform == "win32":
        try:
            import subprocess
            res = subprocess.run(
                ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=1.5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip().splitlines()[0].strip()
        except Exception:
            pass
    return "NVIDIA GPU"


def is_windows_autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, "LocalTranslator")
            return bool(val)
    except OSError:
        return False


def set_windows_autostart(enable: bool) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        if getattr(sys, "frozen", False):
            cmd = f'"{sys.executable}" --tray'
        else:
            pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            exe = pyw if os.path.exists(pyw) else sys.executable
            main_py = os.path.join(APP_DIR, "main.py")
            cmd = f'"{exe}" "{main_py}" --tray'

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as key:
            if enable:
                winreg.SetValueEx(key, "LocalTranslator", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, "LocalTranslator")
                except OSError:
                    pass
        return True
    except Exception as e:
        print(f"[Autostart] Error: {e}")
        return False


# --- Worker Threads ---

class DownloadWorker(QThread):
    progress = pyqtSignal(int, int, float, float, str)
    completed = pyqtSignal(bool, str)

    def __init__(self, downloader: ModelDownloader):
        super().__init__()
        self.downloader = downloader

    def run(self):
        try:
            success = self.downloader.download_all(self._on_progress)
            self.completed.emit(success, "" if success else "Загрузка была отменена.")
        except Exception as e:
            self.completed.emit(False, str(e))

    def _on_progress(self, cur, total, speed, eta, status):
        self.progress.emit(cur, total, speed, eta, status)

    def cancel(self):
        self.downloader.cancel()


class NllbWorker(QThread):
    finished = pyqtSignal(int, str, float, str)

    def __init__(self, req_id: int, text: str, src: str, tgt: str):
        super().__init__()
        self.req_id = req_id
        self.text = text
        self.src = src
        self.tgt = tgt

    def run(self):
        try:
            res, lat = nllb_translator.translate(self.text, self.src, self.tgt)
            self.finished.emit(self.req_id, res, lat, "")
        except Exception as e:
            self.finished.emit(self.req_id, "", 0.0, str(e))


class LmsWorker(QThread):
    finished = pyqtSignal(int, str, float, str, str)

    def __init__(self, req_id: int, text: str, src: str, tgt: str):
        super().__init__()
        self.req_id = req_id
        self.text = text
        self.src = src
        self.tgt = tgt

    def run(self):
        try:
            res, lat, model = lmstudio_translator.translate(self.text, self.src, self.tgt)
            self.finished.emit(self.req_id, res, lat, model, "")
        except Exception as e:
            self.finished.emit(self.req_id, "", 0.0, "", str(e))


class OcrWorker(QThread):
    finished = pyqtSignal(int, str, float, str, str)

    def __init__(self, req_id: int, image_base64: str):
        super().__init__()
        self.req_id = req_id
        self.image_base64 = image_base64

    def run(self):
        try:
            res, lat, model = lmstudio_translator.recognize_image(self.image_base64)
            self.finished.emit(self.req_id, res, lat, model, "")
        except Exception as e:
            self.finished.emit(self.req_id, "", 0.0, "", str(e))


# --- Universal Model Download Dialog (NLLB & Whisper) ---

class DownloadDialog(QDialog):
    def __init__(self, parent=None, kind: str = "nllb", whisper_size: Optional[str] = None):
        super().__init__(parent)
        self.kind = kind
        self.whisper_size = whisper_size or config.get("stt_model_size", "turbo")
        self.succeeded = False
        dark = is_dark_mode()
        p = get_palette(dark)

        if kind == "whisper":
            spec = WHISPER_CATALOG.get(self.whisper_size, WHISPER_CATALOG["turbo"])
            title = f"Загрузка модели речи • {spec['title']}"
            header = f"Загрузка модели распознавания речи {spec['title']}..."
            self.downloader = ModelDownloader.for_whisper(self.whisper_size, proxy=config.get("proxy", ""))
        elif kind == "cudnn9":
            title = "Загрузка ускорения GPU • NVIDIA cuDNN 9"
            header = "Загрузка библиотек NVIDIA cuDNN 9 для GPU-ускорения Whisper..."
            self.downloader = Cudnn9Downloader(proxy=config.get("proxy", ""))
        else:
            title = "Загрузка офлайн-переводчика NLLB-200 1.3B"
            header = "Загрузка модели Meta NLLB-200 1.3B (~1.38 ГБ)..."
            self.downloader = ModelDownloader(proxy=config.get("proxy", ""))

        self.setWindowTitle(title)
        self.setFixedSize(530, 245)
        self.setStyleSheet(get_dialog_qss(dark) + f"""
            QProgressBar {{
                background-color: {p['input_dlg_bg']};
                border: 1px solid {p['input_border']};
                border-radius: 6px;
                text-align: center;
                color: {p['text_main']};
                height: 22px;
            }}
            QProgressBar::chunk {{
                background-color: #2563eb;
                border-radius: 5px;
            }}
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        self.title_lbl = QLabel(header, self)
        self.title_lbl.setStyleSheet(f"font-weight: bold; font-size: 13px; color: {p['text_main']};")
        layout.addWidget(self.title_lbl)

        self.path_lbl = QLabel(f"📁 Папка сохранения: {self.downloader.target_dir}", self)
        self.path_lbl.setStyleSheet(f"color: {p['text_dim']}; font-size: 11px;")
        self.path_lbl.setWordWrap(True)
        layout.addWidget(self.path_lbl)

        self.status_lbl = QLabel("Подготовка к загрузке (поддерживается докачка при обрыве)...", self)
        layout.addWidget(self.status_lbl)

        self.pbar = QProgressBar(self)
        self.pbar.setRange(0, 100)
        self.pbar.setValue(0)
        layout.addWidget(self.pbar)

        self.info_lbl = QLabel("", self)
        self.info_lbl.setStyleSheet(f"color: {p['text_muted']}; font-size: 11px;")
        layout.addWidget(self.info_lbl)

        layout.addStretch()

        h_btn = QHBoxLayout()
        h_btn.addStretch()
        self.cancel_btn = QPushButton("Отмена", self)
        self.cancel_btn.setObjectName("secBtn")
        self.cancel_btn.clicked.connect(self.cancel_download)
        h_btn.addWidget(self.cancel_btn)
        layout.addLayout(h_btn)

        self.worker: Optional[DownloadWorker] = None

    def start(self) -> bool:
        self.worker = DownloadWorker(self.downloader)
        self.worker.progress.connect(self.on_progress)
        self.worker.completed.connect(self.on_completed)
        self.worker.start()
        self.exec()
        return self.succeeded

    def on_progress(self, cur, total, speed, eta, status):
        pct = int(cur / total * 100) if total > 0 else 0
        self.pbar.setValue(min(100, pct))
        self.status_lbl.setText(status)
        cur_mb = cur / (1024 * 1024)
        tot_mb = total / (1024 * 1024)
        self.info_lbl.setText(f"{cur_mb:.1f} / {tot_mb:.1f} МБ  •  Скорость: {speed:.2f} МБ/с  •  Осталось: ~{eta:.0f} сек")

    def on_completed(self, success, err):
        self.succeeded = bool(success)
        if success:
            self.accept()
        else:
            if err and "отменена" not in err.lower():
                QMessageBox.critical(self, "Ошибка загрузки", f"Не удалось загрузить файлы модели:\n{err}")
            self.reject()

    def cancel_download(self):
        if self.worker:
            self.worker.cancel()
        self.reject()


# --- Friendly Setup Wizard for Unprepared Users ---

class SetupWizardDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        dark = is_dark_mode()
        p = get_palette(dark)
        self.setWindowTitle(f"{tr('wizard_title')} • v{APP_VERSION}")
        self.resize(650, 580)
        self.setMinimumSize(580, 520)
        self.setStyleSheet(get_dialog_qss(dark))

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        hdr = QLabel("🪄 Быстрая настройка Local Translator", self)
        hdr.setStyleSheet(f"font-size: 17px; font-weight: bold; color: {p['text_main']};")
        root.addWidget(hdr)

        sub = QLabel(
            "Программа работает полностью локально и бесплатно на вашем ПК. "
            "Выберите диск для хранения моделей и при необходимости скачайте офлайн-переводчик и голосовой ввод.",
            self,
        )
        sub.setWordWrap(True)
        sub.setStyleSheet(f"color: {p['text_muted']}; font-size: 12px;")
        root.addWidget(sub)

        # Card 1: Storage Drive Selector
        c1 = QFrame(self)
        c1.setObjectName("wizCard")
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(14, 12, 14, 12)
        l1.setSpacing(8)
        t1 = QLabel("1. Диск и папка хранения моделей (чтобы не занимать системный диск C:)", self)
        t1.setWordWrap(True)
        t1.setStyleSheet(f"font-weight: bold; color: {p['text_main']}; font-size: 13px;")
        l1.addWidget(t1)

        h_dir = QHBoxLayout()
        self.drive_combo = make_compact_combo(QComboBox(self), 16)
        self.drive_combo.setMinimumHeight(34)
        cur_root = os.path.realpath(get_effective_models_root())
        added_paths = set()

        self.drive_combo.addItem(f"📁 Текущая папка: {cur_root}", cur_root)
        added_paths.add(os.path.normcase(os.path.normpath(cur_root)))

        for drv in get_windows_drives():
            try:
                free_gb = shutil.disk_usage(drv).free / (1024 ** 3)
                cand = os.path.join(drv, "Models_Translator")
                nc = os.path.normcase(os.path.normpath(cand))
                if nc not in added_paths:
                    self.drive_combo.addItem(f"💽 Диск {drv} ({cand}) — свободно {free_gb:.1f} ГБ", cand)
                    added_paths.add(nc)
            except Exception:
                pass

        self.drive_combo.currentIndexChanged.connect(self._on_drive_selected)
        h_dir.addWidget(self.drive_combo, 1)

        browse_btn = QPushButton("Обзор...", self)
        browse_btn.setObjectName("secBtn")
        browse_btn.setMinimumHeight(34)
        browse_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        browse_btn.clicked.connect(self._browse_folder)
        h_dir.addWidget(browse_btn)
        l1.addLayout(h_dir)
        root.addWidget(c1)

        # Card 2: Offline NLLB 1.3B Translator
        c2 = QFrame(self)
        c2.setObjectName("wizCard")
        l2 = QHBoxLayout(c2)
        l2.setContentsMargins(14, 12, 14, 12)
        l2.setSpacing(12)
        v2 = QVBoxLayout()
        t2 = QLabel("2. Офлайн-переводчик Meta NLLB 1.3B (200+ языков, без интернета)", self)
        t2.setWordWrap(True)
        t2.setStyleSheet(f"font-weight: bold; color: {p['text_main']}; font-size: 13px;")
        v2.addWidget(t2)
        self.nllb_status_lbl = QLabel("", self)
        self.nllb_status_lbl.setWordWrap(True)
        v2.addWidget(self.nllb_status_lbl)
        l2.addLayout(v2, 1)
        self.nllb_dl_btn = QPushButton("⬇ Скачать (~1.38 ГБ)", self)
        self.nllb_dl_btn.setMinimumHeight(36)
        self.nllb_dl_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.nllb_dl_btn.clicked.connect(self._download_nllb)
        l2.addWidget(self.nllb_dl_btn)
        root.addWidget(c2)

        # Card 3: Voice Input (Faster-Whisper)
        c3 = QFrame(self)
        c3.setObjectName("wizCard")
        l3 = QVBoxLayout(c3)
        l3.setContentsMargins(14, 12, 14, 12)
        l3.setSpacing(8)
        t3 = QLabel("3. Голосовой ввод с микрофона (диктовка как в смартфоне • Whisper AI)", self)
        t3.setWordWrap(True)
        t3.setStyleSheet(f"font-weight: bold; color: {p['text_main']}; font-size: 13px;")
        l3.addWidget(t3)

        h3 = QHBoxLayout()
        self.whisper_combo = make_compact_combo(QComboBox(self), 16)
        self.whisper_combo.setMinimumHeight(34)
        self.whisper_combo.addItem("⭐ Large-v3 Turbo (~809 МБ) — максимальная точность и скорость (GPU / 99 языков)", "turbo")
        self.whisper_combo.addItem("🚀 NVIDIA Parakeet TDT 0.6B (~630 МБ) — резервный быстрый движок для CPU без GPU", "parakeet_v3")
        self.whisper_combo.addItem("⚡ Whisper Small (~465 МБ) — оптимальный баланс для любых ПК", "small")
        self.whisper_combo.addItem("🪶 Whisper Base (~145 МБ) — лёгкая модель для слабых ноутбуков", "base")
        w_idx = self.whisper_combo.findData(config.get("stt_model_size", "turbo"))
        if w_idx >= 0:
            self.whisper_combo.setCurrentIndex(w_idx)
        self.whisper_combo.currentIndexChanged.connect(self._on_whisper_tier_changed)
        h3.addWidget(self.whisper_combo, 1)

        self.whisper_dl_btn = QPushButton("⬇ Скачать", self)
        self.whisper_dl_btn.setMinimumHeight(34)
        self.whisper_dl_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.whisper_dl_btn.clicked.connect(self._download_whisper)
        h3.addWidget(self.whisper_dl_btn)
        l3.addLayout(h3)

        self.whisper_status_lbl = QLabel("", self)
        self.whisper_status_lbl.setWordWrap(True)
        l3.addWidget(self.whisper_status_lbl)
        root.addWidget(c3)

        # Card 4: Auto-discovered Local LLMs
        c4 = QFrame(self)
        c4.setObjectName("wizCard")
        l4 = QVBoxLayout(c4)
        l4.setContentsMargins(14, 10, 14, 10)
        t4 = QLabel("4. Дополнительные локальные нейросети (LM Studio / Ollama / Скриншот OCR)", self)
        t4.setWordWrap(True)
        t4.setStyleSheet(f"font-weight: bold; color: {p['text_main']}; font-size: 13px;")
        l4.addWidget(t4)
        self.llm_status_lbl = QLabel("", self)
        self.llm_status_lbl.setWordWrap(True)
        l4.addWidget(self.llm_status_lbl)
        root.addWidget(c4)

        root.addStretch()

        # Footer
        footer = QHBoxLayout()
        self.autostart_cb = QCheckBox("Запускать переводчик в трее вместе с Windows", self)
        self.autostart_cb.setChecked(is_windows_autostart_enabled())
        footer.addWidget(self.autostart_cb)
        footer.addStretch()

        done_btn = QPushButton("Готово — Начать работу ✓", self)
        done_btn.setMinimumHeight(38)
        done_btn.clicked.connect(self._finish)
        footer.addWidget(done_btn)
        root.addLayout(footer)

        self.refresh_statuses()

    def _on_drive_selected(self):
        folder = self.drive_combo.currentData()
        if folder:
            config.set("models_root_dir", folder)
            nllb_translator.refresh_model_path()
            self.refresh_statuses()

    def _browse_folder(self):
        cur = get_effective_models_root()
        chosen = QFileDialog.getExistingDirectory(self, "Выберите папку для хранения моделей", cur)
        if chosen:
            config.set("models_root_dir", chosen)
            self.drive_combo.insertItem(0, f"📁 Выбрано: {chosen}", chosen)
            self.drive_combo.setCurrentIndex(0)
            nllb_translator.refresh_model_path()
            self.refresh_statuses()

    def _on_whisper_tier_changed(self):
        tier = self.whisper_combo.currentData() or "turbo"
        config.set("stt_model_size", tier)
        speech_engine.unload_model()
        self.refresh_statuses()

    def _download_nllb(self):
        dlg = DownloadDialog(self, kind="nllb")
        if dlg.start():
            nllb_translator.refresh_model_path()
        self.refresh_statuses()

    def _download_whisper(self):
        tier = self.whisper_combo.currentData() or "turbo"
        config.set("stt_model_size", tier)
        dlg = DownloadDialog(self, kind="whisper", whisper_size=tier)
        dlg.start()
        self.refresh_statuses()

    def refresh_statuses(self):
        ok_col = "#059669" if not is_dark_mode() else "#10b981"
        warn_col = "#d97706" if not is_dark_mode() else "#f59e0b"
        muted_col = get_palette(is_dark_mode())["text_muted"]

        dl = ModelDownloader()
        if dl.is_model_complete():
            self.nllb_status_lbl.setText(f"✓ Готова к работе: {resolve_nllb_model_dir()}")
            self.nllb_status_lbl.setStyleSheet(f"color: {ok_col}; font-weight: 600;")
            self.nllb_dl_btn.setText("✓ Установлена")
            self.nllb_dl_btn.setEnabled(False)
        else:
            self.nllb_status_lbl.setText("Не установлена • Скачивается один раз и работает полностью без интернета.")
            self.nllb_status_lbl.setStyleSheet(f"color: {warn_col};")
            self.nllb_dl_btn.setText("⬇ Скачать (~1.38 ГБ)")
            self.nllb_dl_btn.setEnabled(True)

        tier = self.whisper_combo.currentData() or "turbo"
        if is_whisper_model_complete(tier):
            self.whisper_status_lbl.setText("✓ Модель распознавания речи установлена и готова к диктовке с микрофона!")
            self.whisper_status_lbl.setStyleSheet(f"color: {ok_col}; font-weight: 600;")
            self.whisper_dl_btn.setText("✓ Установлена")
            self.whisper_dl_btn.setEnabled(False)
        else:
            self.whisper_status_lbl.setText("Нажмите «Скачать», чтобы включить быстрый голосовой ввод с микрофона (Ctrl+Shift+M).")
            self.whisper_status_lbl.setStyleSheet(f"color: {muted_col};")
            self.whisper_dl_btn.setText("⬇ Скачать")
            self.whisper_dl_btn.setEnabled(True)

        from app.local_models import get_all_local_models, pick_best_local_model
        models = get_all_local_models()
        best = pick_best_local_model(config.get("lm_studio_model", ""), config.get("local_model_backend", "auto"))
        if models and best:
            b_name = "Ollama" if best.get("backend") == "ollama" else "LM Studio / GGUF"
            self.llm_status_lbl.setText(
                f"✓ Автоматически обнаружено локальных LLM на дисках: {len(models)} шт. "
                f"Активная: [{b_name}] {best['name']}"
            )
            self.llm_status_lbl.setStyleSheet(f"color: {ok_col}; font-weight: 500;")
        else:
            self.llm_status_lbl.setText(
                "ℹ️ LM Studio / Ollama не обнаружены (не обязательны — встроенный переводчик NLLB и голос Whisper работают самостоятельно)."
            )
            self.llm_status_lbl.setStyleSheet(f"color: {muted_col};")

    def _finish(self):
        set_windows_autostart(self.autostart_cb.isChecked())
        config.set("first_run_completed", True)
        from app.local_models import pick_best_local_model
        if not pick_best_local_model() and config.get("engine") == "compare":
            config.set("engine", "nllb")
        self.accept()


# --- Tabbed Settings Dialog (Zero Clipping, Minimal Scrolling + Customizable Multilingual Commands) ---

class SettingsDialog(QDialog):
    free_vram_clicked = pyqtSignal()
    global_free_vram_clicked = pyqtSignal()

    def __init__(self, parent=None, scroll_to_voice: bool = False, initial_tab: Optional[str] = None):
        super().__init__(parent)
        dark = is_dark_mode()
        p = get_palette(dark)
        self._initial_gain = float(config.get("stt_mic_gain", 1.0) or 1.0)
        self._initial_out_dev = config.get("audio_output_device", "") or ""
        self._initial_out_vol = int(config.get("audio_output_volume", 80) or 80)
        self._mic_tester = VoiceInputController(self)
        self._mic_tester.waveform_updated.connect(self._on_test_waveform)

        self.setWindowTitle(f"{tr('settings_title')} • v{APP_VERSION}")
        self.resize(750, 700)
        self.setMinimumSize(650, 520)
        self.setStyleSheet(get_dialog_qss(dark))

        dialog_layout = QVBoxLayout(self)
        dialog_layout.setContentsMargins(14, 12, 14, 12)
        dialog_layout.setSpacing(10)

        self.tabs = QTabWidget(self)
        self.tabs.setDocumentMode(False)
        self._tab_scrolls = []

        def _make_tab_page() -> tuple:
            sc = QScrollArea(self)
            sc.setWidgetResizable(True)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            sc.setFrameShape(QFrame.Shape.NoFrame)
            w = QWidget()
            w.setStyleSheet("background: transparent;")
            lay = QVBoxLayout(w)
            lay.setContentsMargins(10, 8, 12, 10)
            lay.setSpacing(10)
            sc.setWidget(w)
            self._tab_scrolls.append(sc)
            return sc, lay

        # =====================================================================
        # TAB 0: ⚙ Основные (UI Language, Close/Tray/Autostart, Models Folder & VRAM)
        # =====================================================================
        sc_gen, lay_gen = _make_tab_page()
        self._scroll_area = sc_gen  # backward-compatible reference

        self.lang_group = QGroupBox(tr("settings_ui_lang"), self)
        lang_layout = QHBoxLayout(self.lang_group)
        lang_layout.setContentsMargins(12, 8, 12, 8)
        self.ui_lang_combo = make_compact_combo(QComboBox(self))
        self.ui_lang_combo.setMinimumHeight(34)
        for code, name in UI_LANGUAGES:
            self.ui_lang_combo.addItem(name, code)
        idx = self.ui_lang_combo.findData(config.get("ui_language", "ru"))
        if idx >= 0:
            self.ui_lang_combo.setCurrentIndex(idx)
        self.ui_lang_combo.currentIndexChanged.connect(self.on_ui_lang_changed)
        lang_layout.addWidget(self.ui_lang_combo)
        lay_gen.addWidget(self.lang_group)

        self.tray_group = QGroupBox(tr("settings_tray_group"), self)
        tray_layout = QVBoxLayout(self.tray_group)
        tray_layout.setContentsMargins(12, 8, 12, 10)
        tray_layout.setSpacing(8)

        self.close_action_lbl = QLabel(tr("settings_close_action"), self)
        self.close_action_lbl.setStyleSheet(f"font-weight: 600; color: {p['text_main']};")
        tray_layout.addWidget(self.close_action_lbl)

        self.close_action_combo = make_compact_combo(QComboBox(self))
        self.close_action_combo.setMinimumHeight(34)
        self.close_action_combo.addItem(tr("settings_close_to_tray"), True)
        self.close_action_combo.addItem(tr("settings_close_quit"), False)
        ca_idx = self.close_action_combo.findData(bool(config.get("minimize_to_tray", True)))
        self.close_action_combo.setCurrentIndex(ca_idx if ca_idx >= 0 else 0)
        tray_layout.addWidget(self.close_action_combo)

        self.start_min_cb = QCheckBox(tr("settings_start_min"), self)
        self.start_min_cb.setChecked(config.get("start_minimized", False))
        tray_layout.addWidget(self.start_min_cb)

        self.win_autostart_cb = QCheckBox("Запускать автоматически при входе в Windows (в системном трее)", self)
        self.win_autostart_cb.setChecked(is_windows_autostart_enabled())
        tray_layout.addWidget(self.win_autostart_cb)
        lay_gen.addWidget(self.tray_group)

        self.storage_group = QGroupBox(tr("settings_storage_group"), self)
        st_layout = QVBoxLayout(self.storage_group)
        st_layout.setContentsMargins(12, 8, 12, 10)
        st_layout.setSpacing(8)

        self.models_dir_lbl = QLabel(tr("settings_models_dir"), self)
        self.models_dir_lbl.setWordWrap(True)
        st_layout.addWidget(self.models_dir_lbl)

        h_mdir = QHBoxLayout()
        h_mdir.setSpacing(8)
        cur_mdir = config.get("models_root_dir", "") or os.path.realpath(get_effective_models_root())
        self.models_dir_edit = QLineEdit(cur_mdir, self)
        self.models_dir_edit.setMinimumHeight(34)
        h_mdir.addWidget(self.models_dir_edit, 1)

        self.browse_dir_btn = QPushButton(tr("settings_browse_btn"), self)
        self.browse_dir_btn.setObjectName("secBtn")
        self.browse_dir_btn.setMinimumHeight(34)
        self.browse_dir_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.browse_dir_btn.clicked.connect(self._browse_models_dir)
        h_mdir.addWidget(self.browse_dir_btn)
        st_layout.addLayout(h_mdir)

        self.vram_live_info_lbl = QLabel("", self)
        self.vram_live_info_lbl.setWordWrap(True)
        st_layout.addWidget(self.vram_live_info_lbl)

        vram_grid = QGridLayout()
        vram_grid.setHorizontalSpacing(10)
        vram_grid.setVerticalSpacing(8)

        self.vram_cap_lbl = QLabel(tr("settings_vram_cap_lbl"), self)
        self.vram_cap_combo = make_compact_combo(QComboBox(self))
        self.vram_cap_combo.setMinimumHeight(34)
        self.vram_cap_combo.addItem(tr("settings_vram_cap_70"), 70)
        self.vram_cap_combo.addItem(tr("settings_vram_cap_80"), 80)
        self.vram_cap_combo.addItem(tr("settings_vram_cap_90"), 90)
        self.vram_cap_combo.addItem(tr("settings_vram_cap_off"), 0)
        vc_idx = self.vram_cap_combo.findData(int(config.get("llm_max_vram_pct", 80) if config.get("llm_max_vram_pct") is not None else 80))
        self.vram_cap_combo.setCurrentIndex(vc_idx if vc_idx >= 0 else 1)
        vram_grid.addWidget(self.vram_cap_lbl, 0, 0)
        vram_grid.addWidget(self.vram_cap_combo, 0, 1)

        self.vram_lbl = QLabel(tr("settings_vram_timeout"), self)
        self.vram_combo = make_compact_combo(QComboBox(self))
        self.vram_combo.setMinimumHeight(34)
        self.vram_combo.addItem(tr("settings_vram_off"), 0)
        self.vram_combo.addItem(tr("settings_vram_5m"), 5)
        self.vram_combo.addItem(tr("settings_vram_15m"), 15)
        self.vram_combo.addItem(tr("settings_vram_30m"), 30)
        v_idx = self.vram_combo.findData(int(config.get("vram_timeout_minutes", 15) or 0))
        self.vram_combo.setCurrentIndex(v_idx if v_idx >= 0 else 2)
        vram_grid.addWidget(self.vram_lbl, 1, 0)
        vram_grid.addWidget(self.vram_combo, 1, 1)
        vram_grid.setColumnStretch(1, 1)
        st_layout.addLayout(vram_grid)

        h_vram_btns = QHBoxLayout()
        h_vram_btns.setSpacing(8)

        self.free_vram_btn = QPushButton(tr("settings_free_vram_btn"), self)
        self.free_vram_btn.setMinimumHeight(34)
        self.free_vram_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        vram_btn_bg = "#1e293b" if dark else "#fffbeb"
        vram_btn_fg = "#f59e0b" if dark else "#b45309"
        self.free_vram_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {vram_btn_bg}; color: {vram_btn_fg}; border: 1px solid #d97706;
                border-radius: 6px; padding: 5px 12px; font-size: 12px; font-weight: 600;
            }}
            QPushButton:hover {{ background-color: #d97706; color: white; }}
        """)
        self.free_vram_btn.clicked.connect(self._on_free_vram)
        h_vram_btns.addWidget(self.free_vram_btn, 1)

        self.global_vram_btn = QPushButton(tr("settings_global_vram_btn"), self)
        self.global_vram_btn.setMinimumHeight(34)
        self.global_vram_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.global_vram_btn.setToolTip(tr("top_global_vram_tip"))
        glob_bg = "#3b1219" if dark else "#fef2f2"
        glob_fg = "#fca5a5" if dark else "#b91c1c"
        self.global_vram_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {glob_bg}; color: {glob_fg}; border: 1px solid #ef4444;
                border-radius: 6px; padding: 5px 12px; font-size: 12px; font-weight: 700;
            }}
            QPushButton:hover {{ background-color: #dc2626; color: white; }}
        """)
        self.global_vram_btn.clicked.connect(self._on_global_free_vram)
        h_vram_btns.addWidget(self.global_vram_btn, 1)
        st_layout.addLayout(h_vram_btns)

        self.vram_action_status_lbl = QLabel("", self)
        self.vram_action_status_lbl.setWordWrap(True)
        self.vram_action_status_lbl.hide()
        st_layout.addWidget(self.vram_action_status_lbl)
        self._refresh_settings_vram_label()
        lay_gen.addWidget(self.storage_group)
        lay_gen.addStretch()
        self.tabs.addTab(sc_gen, tr("tab_general"))

        # =====================================================================
        # TAB 1: 🎤 Голос и микрофон (Mic, Gain, Whisper / Parakeet 0.6B, DSP, Hotwords)
        # =====================================================================
        sc_voice, lay_voice = _make_tab_page()

        self.voice_group = QGroupBox(tr("settings_voice_group"), self)
        v_layout = QVBoxLayout(self.voice_group)
        v_layout.setContentsMargins(12, 8, 12, 10)
        v_layout.setSpacing(8)

        # Side-by-side 2-column grid: Left = Microphone Input, Right = Playback Output & Volume
        io_grid = QGridLayout()
        io_grid.setHorizontalSpacing(14)
        io_grid.setVerticalSpacing(6)

        # --- Left column: Microphone ---
        self.voice_mic_lbl = QLabel(tr("settings_voice_mic"), self)
        io_grid.addWidget(self.voice_mic_lbl, 0, 0)

        self.mic_combo = make_compact_combo(QComboBox(self), 8)
        self.mic_combo.setMinimumHeight(34)
        self.mic_combo.addItem(f"🎙 {tr('settings_voice_mic_default')}", "")
        saved_mic = config.get("stt_mic_device", "")
        sel_mic_idx = 0
        for i, dev in enumerate(list_audio_input_devices(), start=1):
            self.mic_combo.addItem(f"🎙 {dev['name']}", dev["id"])
            if saved_mic and dev["id"] == saved_mic:
                sel_mic_idx = i
        self.mic_combo.setCurrentIndex(sel_mic_idx)
        self.mic_combo.currentIndexChanged.connect(self._restart_mic_test_if_active)
        io_grid.addWidget(self.mic_combo, 1, 0)

        gain_pct = int(round(self._initial_gain * 100))
        self.gain_lbl = QLabel(f"{tr('settings_voice_gain')} {gain_pct}%", self)
        self.gain_lbl.setStyleSheet(f"font-weight: 600; color: {p['text_main']};")
        io_grid.addWidget(self.gain_lbl, 2, 0)

        h_gain_ctrl = QHBoxLayout()
        h_gain_ctrl.setSpacing(6)
        self.gain_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.gain_slider.setRange(50, 300)
        self.gain_slider.setSingleStep(10)
        self.gain_slider.setPageStep(25)
        self.gain_slider.setValue(max(50, min(300, gain_pct)))
        self.gain_slider.valueChanged.connect(self._on_gain_slider_changed)
        h_gain_ctrl.addWidget(self.gain_slider, 1)

        self.test_mic_btn = QPushButton(tr("settings_voice_test_btn"), self)
        self.test_mic_btn.setObjectName("secBtn")
        self.test_mic_btn.setMinimumHeight(30)
        self.test_mic_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.test_mic_btn.clicked.connect(self._toggle_mic_test)
        h_gain_ctrl.addWidget(self.test_mic_btn)
        io_grid.addLayout(h_gain_ctrl, 3, 0)

        # --- Right column: Playback Device & Volume ---
        self.audio_out_lbl = QLabel(tr("settings_audio_out_lbl"), self)
        io_grid.addWidget(self.audio_out_lbl, 0, 1)

        self.out_dev_combo = make_compact_combo(QComboBox(self), 8)
        self.out_dev_combo.setMinimumHeight(34)
        self.out_dev_combo.addItem(f"🔊 {tr('settings_audio_out_default')}", "")
        sel_out_idx = 0
        for i, dev in enumerate(list_audio_output_devices(), start=1):
            self.out_dev_combo.addItem(f"🔊 {dev['name']}", dev["id"])
            if self._initial_out_dev and dev["id"] == self._initial_out_dev:
                sel_out_idx = i
        self.out_dev_combo.setCurrentIndex(sel_out_idx)
        io_grid.addWidget(self.out_dev_combo, 1, 1)

        sys_vol, _ = get_endpoint_volume_and_mute(self._initial_out_dev)
        init_vol = sys_vol if sys_vol is not None else self._initial_out_vol
        self._initial_sys_out_vol = sys_vol

        self.out_vol_lbl = QLabel(f"{tr('settings_audio_out_vol')} {init_vol}%", self)
        self.out_vol_lbl.setStyleSheet(f"font-weight: 600; color: {p['text_main']};")
        io_grid.addWidget(self.out_vol_lbl, 2, 1)

        h_out_ctrl = QHBoxLayout()
        h_out_ctrl.setSpacing(6)
        self.out_vol_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.out_vol_slider.setRange(0, 100)
        self.out_vol_slider.setSingleStep(5)
        self.out_vol_slider.setPageStep(10)
        self.out_vol_slider.setValue(max(0, min(100, init_vol)))
        self.out_vol_slider.valueChanged.connect(self._on_out_vol_changed)
        h_out_ctrl.addWidget(self.out_vol_slider, 1)

        self.test_out_btn = QPushButton(tr("settings_audio_out_test"), self)
        self.test_out_btn.setObjectName("secBtn")
        self.test_out_btn.setMinimumHeight(30)
        self.test_out_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.test_out_btn.clicked.connect(self._test_audio_output)
        h_out_ctrl.addWidget(self.test_out_btn)
        io_grid.addLayout(h_out_ctrl, 3, 1)

        io_grid.setColumnStretch(0, 1)
        io_grid.setColumnStretch(1, 1)
        v_layout.addLayout(io_grid)

        self.out_dev_combo.currentIndexChanged.connect(self._on_out_dev_changed)

        self.mute_on_rec_cb = QCheckBox(tr("settings_mute_on_rec"), self)
        self.mute_on_rec_cb.setChecked(bool(config.get("stt_mute_output_on_record", True)))
        v_layout.addWidget(self.mute_on_rec_cb)

        self.test_waveform = AudioWaveformWidget(bar_count=120, height=42, parent=self)
        self.test_waveform.hide()
        v_layout.addWidget(self.test_waveform)

        self.voice_model_lbl = QLabel(tr("settings_voice_model"), self)
        v_layout.addWidget(self.voice_model_lbl)
        h_vm = QHBoxLayout()
        h_vm.setSpacing(8)
        self.voice_model_combo = make_compact_combo(QComboBox(self))
        self.voice_model_combo.setMinimumHeight(34)
        self.voice_model_combo.addItem("⭐ Whisper Large-v3 Turbo (~809 MB • GPU CUDA / 99+ языков)", "turbo")
        self.voice_model_combo.addItem("🚀 NVIDIA Parakeet TDT 0.6B v3 (~630 MB • Резервный быстрый ONNX для CPU)", "parakeet_v3")
        self.voice_model_combo.addItem("⚡ Whisper Small (~465 MB • Оптимальный баланс, 99+ языков)", "small")
        self.voice_model_combo.addItem("🪶 Whisper Base (~145 MB • Компактная для слабых ПК)", "base")
        vm_idx = self.voice_model_combo.findData(config.get("stt_model_size", "turbo"))
        if vm_idx >= 0:
            self.voice_model_combo.setCurrentIndex(vm_idx)
        self.voice_model_combo.currentIndexChanged.connect(self._update_voice_model_status)
        h_vm.addWidget(self.voice_model_combo, 1)

        self.voice_dl_btn = QPushButton(tr("settings_voice_download"), self)
        self.voice_dl_btn.setMinimumHeight(34)
        self.voice_dl_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.voice_dl_btn.clicked.connect(self._download_selected_voice_model)
        h_vm.addWidget(self.voice_dl_btn)
        v_layout.addLayout(h_vm)

        self.voice_status_lbl = QLabel("", self)
        self.voice_status_lbl.setWordWrap(True)
        v_layout.addWidget(self.voice_status_lbl)

        self.voice_model_hint_lbl = QLabel("", self)
        self.voice_model_hint_lbl.setWordWrap(True)
        v_layout.addWidget(self.voice_model_hint_lbl)

        dev_grid = QGridLayout()
        dev_grid.setHorizontalSpacing(10)
        dev_grid.setVerticalSpacing(8)

        self.voice_dev_lbl = QLabel(tr("settings_voice_device"), self)
        self.voice_dev_combo = make_compact_combo(QComboBox(self))
        self.voice_dev_combo.setMinimumHeight(34)
        self.voice_dev_combo.addItem(tr("settings_voice_dev_auto"), "auto")
        self.voice_dev_combo.addItem(tr("settings_voice_dev_cpu"), "cpu")
        self.voice_dev_combo.addItem(tr("settings_voice_dev_cuda"), "cuda")
        vd_idx = self.voice_dev_combo.findData(config.get("stt_device", "auto"))
        if vd_idx >= 0:
            self.voice_dev_combo.setCurrentIndex(vd_idx)
        dev_grid.addWidget(self.voice_dev_lbl, 0, 0)
        dev_grid.addWidget(self.voice_dev_combo, 0, 1)

        self.voice_vram_lbl = QLabel(tr("settings_voice_vram_min"), self)
        self.voice_vram_combo = make_compact_combo(QComboBox(self))
        self.voice_vram_combo.setMinimumHeight(34)
        self.voice_vram_combo.addItem("≥ 1.5 ГБ (1536 МБ)", 1536)
        self.voice_vram_combo.addItem("≥ 2.5 ГБ (Рекомендуется)", 2500)
        self.voice_vram_combo.addItem("≥ 4.0 ГБ (4096 МБ)", 4096)
        self.voice_vram_combo.addItem("≥ 6.0 ГБ (6144 МБ)", 6144)
        vv_idx = self.voice_vram_combo.findData(int(config.get("stt_min_free_vram_mb", 2500) or 2500))
        self.voice_vram_combo.setCurrentIndex(vv_idx if vv_idx >= 0 else 1)
        dev_grid.addWidget(self.voice_vram_lbl, 1, 0)
        dev_grid.addWidget(self.voice_vram_combo, 1, 1)
        dev_grid.setColumnStretch(1, 1)
        v_layout.addLayout(dev_grid)

        self.voice_vram_combo.setEnabled(self.voice_dev_combo.currentData() == "auto")
        self.voice_dev_combo.currentIndexChanged.connect(self._on_voice_dev_combo_changed)
        self.voice_vram_combo.currentIndexChanged.connect(self._refresh_voice_gpu_badge)

        self.voice_gpu_info_lbl = QLabel("", self)
        self.voice_gpu_info_lbl.setWordWrap(True)
        v_layout.addWidget(self.voice_gpu_info_lbl)

        self.cudnn_dl_btn = QPushButton(tr("settings_cudnn_btn"), self)
        self.cudnn_dl_btn.setMinimumHeight(32)
        self.cudnn_dl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cudnn_dl_btn.clicked.connect(self._download_cudnn9)
        self.cudnn_dl_btn.hide()
        v_layout.addWidget(self.cudnn_dl_btn)

        self.voice_noise_cb = QCheckBox(tr("settings_voice_noise_filter"), self)
        self.voice_noise_cb.setChecked(config.get("stt_noise_filter", True))
        v_layout.addWidget(self.voice_noise_cb)

        self.voice_agc_cb = QCheckBox(tr("settings_voice_agc"), self)
        self.voice_agc_cb.setChecked(config.get("stt_agc", True))
        v_layout.addWidget(self.voice_agc_cb)

        self.voice_autostop_cb = QCheckBox(tr("settings_voice_autostop"), self)
        self.voice_autostop_cb.setChecked(config.get("stt_auto_stop_silence", True))
        v_layout.addWidget(self.voice_autostop_cb)

        self.voice_live_cb = QCheckBox(tr("settings_voice_live"), self)
        self.voice_live_cb.setChecked(config.get("stt_live_preview", True))
        v_layout.addWidget(self.voice_live_cb)

        self.voice_autotran_cb = QCheckBox(tr("settings_voice_autotran"), self)
        self.voice_autotran_cb.setChecked(config.get("stt_auto_translate", True))
        v_layout.addWidget(self.voice_autotran_cb)

        self.voice_hotwords_lbl = QLabel(tr("settings_voice_hotwords_lbl"), self)
        self.voice_hotwords_lbl.setWordWrap(True)
        v_layout.addWidget(self.voice_hotwords_lbl)

        self.voice_hotwords_edit = QLineEdit(config.get("stt_hotwords", ""), self)
        self.voice_hotwords_edit.setPlaceholderText(tr("settings_voice_hotwords_ph"))
        self.voice_hotwords_edit.setMinimumHeight(34)
        v_layout.addWidget(self.voice_hotwords_edit)

        self._update_voice_model_status()
        self._refresh_voice_gpu_badge()
        lay_voice.addWidget(self.voice_group)
        lay_voice.addStretch()
        self.tabs.addTab(sc_voice, tr("tab_voice"))

        # =====================================================================
        # TAB 2: 📄 Диктовка и команды (Document HUD + Customizable Multilingual Commands)
        # =====================================================================
        sc_cmd, lay_cmd = _make_tab_page()

        self.gdict_group = QGroupBox(tr("settings_gdict_group"), self)
        gd_layout = QVBoxLayout(self.gdict_group)
        gd_layout.setContentsMargins(12, 8, 12, 10)
        gd_layout.setSpacing(8)

        gd_grid = QGridLayout()
        gd_grid.setHorizontalSpacing(10)
        gd_grid.setVerticalSpacing(8)

        self.gdict_hk_lbl = QLabel(tr("settings_gdict_hk"), self)
        self.gdict_hk_edit = QKeySequenceEdit(
            QKeySequence(pynput_to_qt(config.get("hotkey_global_dictate", "<ctrl>+<shift>+<space>"))),
            self,
        )
        self.gdict_hk_edit.setMinimumHeight(32)
        gd_grid.addWidget(self.gdict_hk_lbl, 0, 0)
        gd_grid.addWidget(self.gdict_hk_edit, 0, 1)

        self.gdict_mode_lbl = QLabel(tr("settings_gdict_mode_lbl"), self)
        self.gdict_mode_combo = make_compact_combo(QComboBox(self))
        self.gdict_mode_combo.setMinimumHeight(34)
        self.gdict_mode_combo.addItem(tr("settings_gdict_mode_stream"), False)
        self.gdict_mode_combo.addItem(tr("settings_gdict_mode_auto"), True)
        gm_idx = self.gdict_mode_combo.findData(bool(config.get("global_dictate_autostop", False)))
        self.gdict_mode_combo.setCurrentIndex(gm_idx if gm_idx >= 0 else 0)
        gd_grid.addWidget(self.gdict_mode_lbl, 1, 0)
        gd_grid.addWidget(self.gdict_mode_combo, 1, 1)

        self.gdict_method_lbl = QLabel(tr("settings_gdict_method_lbl"), self)
        self.gdict_method_combo = make_compact_combo(QComboBox(self))
        self.gdict_method_combo.setMinimumHeight(34)
        self.gdict_method_combo.addItem(tr("settings_gdict_method_unicode"), "unicode")
        self.gdict_method_combo.addItem(tr("settings_gdict_method_clip"), "clipboard")
        gmeth_idx = self.gdict_method_combo.findData(config.get("global_dictate_method", "unicode"))
        self.gdict_method_combo.setCurrentIndex(gmeth_idx if gmeth_idx >= 0 else 0)
        gd_grid.addWidget(self.gdict_method_lbl, 2, 0)
        gd_grid.addWidget(self.gdict_method_combo, 2, 1)
        gd_grid.setColumnStretch(1, 1)
        gd_layout.addLayout(gd_grid)

        self.gdict_keep_open_cb = QCheckBox(tr("settings_gdict_keep_open"), self)
        self.gdict_keep_open_cb.setChecked(bool(config.get("global_dictate_keep_open", True)))
        gd_layout.addWidget(self.gdict_keep_open_cb)
        lay_cmd.addWidget(self.gdict_group)

        # Customizable Voice Formatting Commands Group
        self.vcmd_group = QGroupBox(tr("vcmd_group_title"), self)
        vc_lay = QVBoxLayout(self.vcmd_group)
        vc_lay.setContentsMargins(12, 8, 12, 10)
        vc_lay.setSpacing(8)

        self.voice_commands_cb = QCheckBox(tr("settings_voice_commands_cb"), self)
        self.voice_commands_cb.setChecked(bool(config.get("voice_commands_enabled", True)))
        vc_lay.addWidget(self.voice_commands_cb)

        self.auto_nl_heading_cb = QCheckBox(tr("settings_auto_nl_heading_cb"), self)
        self.auto_nl_heading_cb.setChecked(bool(config.get("auto_newline_after_heading", True)))
        vc_lay.addWidget(self.auto_nl_heading_cb)

        self.vcmd_editor_box = QWidget(self)
        vce_lay = QVBoxLayout(self.vcmd_editor_box)
        vce_lay.setContentsMargins(0, 2, 0, 0)
        vce_lay.setSpacing(8)

        # Language Preset Selector + Fill Button
        h_preset = QHBoxLayout()
        h_preset.setSpacing(8)
        h_preset.addWidget(QLabel(tr("vcmd_preset_lbl"), self))
        self.vcmd_preset_combo = make_compact_combo(QComboBox(self), 10)
        self.vcmd_preset_combo.setMinimumHeight(32)
        for code, name in UI_LANGUAGES:
            self.vcmd_preset_combo.addItem(name, code)
        p_idx = self.vcmd_preset_combo.findData(config.get("ui_language", "ru"))
        if p_idx >= 0:
            self.vcmd_preset_combo.setCurrentIndex(p_idx)
        h_preset.addWidget(self.vcmd_preset_combo, 1)

        self.vcmd_apply_preset_btn = QPushButton(tr("vcmd_preset_apply_btn"), self)
        self.vcmd_apply_preset_btn.setObjectName("secBtn")
        self.vcmd_apply_preset_btn.setMinimumHeight(32)
        self.vcmd_apply_preset_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.vcmd_apply_preset_btn.clicked.connect(self._apply_selected_vcmd_preset)
        h_preset.addWidget(self.vcmd_apply_preset_btn)
        vce_lay.addLayout(h_preset)

        # Trigger Keyword Editor
        trig_lbl = QLabel(tr("vcmd_trigger_lbl"), self)
        trig_lbl.setStyleSheet(f"font-weight: 700; color: {p['text_main']};")
        trig_lbl.setWordWrap(True)
        vce_lay.addWidget(trig_lbl)

        self.vcmd_trigger_edit = QLineEdit(get_effective_trigger(), self)
        self.vcmd_trigger_edit.setMinimumHeight(34)
        self.vcmd_trigger_edit.setPlaceholderText("команда, макрос / command")
        vce_lay.addWidget(self.vcmd_trigger_edit)

        ph_hint = QLabel(tr("vcmd_phrases_hint"), self)
        ph_hint.setWordWrap(True)
        ph_hint.setStyleSheet(f"color: {p['text_muted']}; font-size: 11px;")
        vce_lay.addWidget(ph_hint)

        # Editable Action Phrases Grid
        cur_phrases = get_effective_phrases()
        self.vcmd_phrase_edits = {}
        ph_grid = QGridLayout()
        ph_grid.setHorizontalSpacing(10)
        ph_grid.setVerticalSpacing(6)

        for row_i, act_key in enumerate(COMMAND_ACTION_KEYS):
            lbl_a = QLabel(tr(f"vcmd_act_{act_key}"), self)
            ed_a = QLineEdit(cur_phrases.get(act_key, ""), self)
            ed_a.setMinimumHeight(30)
            self.vcmd_phrase_edits[act_key] = ed_a
            ph_grid.addWidget(lbl_a, row_i, 0)
            ph_grid.addWidget(ed_a, row_i, 1)
        ph_grid.setColumnStretch(1, 1)
        vce_lay.addLayout(ph_grid)

        vc_lay.addWidget(self.vcmd_editor_box)
        self.vcmd_editor_box.setEnabled(self.voice_commands_cb.isChecked())
        self.auto_nl_heading_cb.setEnabled(self.voice_commands_cb.isChecked())
        self.voice_commands_cb.toggled.connect(self.vcmd_editor_box.setEnabled)
        self.voice_commands_cb.toggled.connect(self.auto_nl_heading_cb.setEnabled)

        lay_cmd.addWidget(self.vcmd_group)
        lay_cmd.addStretch()
        self.tabs.addTab(sc_cmd, tr("tab_commands"))

        # =====================================================================
        # TAB 3: 🤖 Перевод и LLM (LM Studio / Ollama, NLLB 1.3B & Proxy)
        # =====================================================================
        sc_eng, lay_eng = _make_tab_page()

        self.lms_group = QGroupBox(tr("settings_lms_group"), self)
        lms_layout = QVBoxLayout(self.lms_group)
        lms_layout.setContentsMargins(12, 8, 12, 10)
        lms_layout.setSpacing(8)

        self.lms_model_lbl = QLabel(tr("settings_lms_model_select"), self)
        lms_layout.addWidget(self.lms_model_lbl)
        self.lms_model_combo = make_compact_combo(QComboBox(self))
        self.lms_model_combo.setMinimumHeight(34)
        self.lms_model_combo.currentIndexChanged.connect(self.on_lms_model_changed)
        lms_layout.addWidget(self.lms_model_combo)

        h_model_btns = QHBoxLayout()
        h_model_btns.setSpacing(10)
        self.refresh_models_btn = QPushButton(tr("settings_lms_refresh_btn"), self)
        self.refresh_models_btn.setObjectName("secBtn")
        self.refresh_models_btn.setMinimumHeight(30)
        self.refresh_models_btn.clicked.connect(self.refresh_local_models)
        h_model_btns.addWidget(self.refresh_models_btn)

        self.load_model_btn = QPushButton(tr("settings_lms_load_btn"), self)
        self.load_model_btn.setObjectName("secBtn")
        self.load_model_btn.setMinimumHeight(30)
        self.load_model_btn.clicked.connect(self.load_selected_model)
        h_model_btns.addWidget(self.load_model_btn)

        self.lms_global_vram_btn = QPushButton("🔥 Очистить VRAM", self)
        self.lms_global_vram_btn.setMinimumHeight(30)
        self.lms_global_vram_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lms_global_vram_btn.setToolTip(tr("top_global_vram_tip"))
        self.lms_global_vram_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {'#3b1219' if dark else '#fef2f2'};
                color: {'#fca5a5' if dark else '#b91c1c'};
                border: 1px solid #ef4444; border-radius: 6px;
                padding: 4px 10px; font-size: 12px; font-weight: 700;
            }}
            QPushButton:hover {{ background-color: #dc2626; color: white; }}
        """)
        self.lms_global_vram_btn.clicked.connect(self._on_global_free_vram)
        h_model_btns.addWidget(self.lms_global_vram_btn)
        lms_layout.addLayout(h_model_btns)

        self.lms_url_lbl = QLabel(tr("settings_lms_url"), self)
        lms_layout.addWidget(self.lms_url_lbl)
        self.lms_url = QLineEdit(config.get("lm_studio_url", "http://127.0.0.1:1234/v1"))
        self.lms_url.setMinimumHeight(34)
        lms_layout.addWidget(self.lms_url)

        h_lms = QHBoxLayout()
        h_lms.setSpacing(10)
        self.test_lms_btn = QPushButton(f"🔍 {tr('settings_test_btn')}", self)
        self.test_lms_btn.setObjectName("secBtn")
        self.test_lms_btn.setMinimumHeight(34)
        self.test_lms_btn.clicked.connect(self.test_lms)
        h_lms.addWidget(self.test_lms_btn)

        self.start_lms_btn = QPushButton(tr("settings_start_lms_btn"), self)
        self.start_lms_btn.setObjectName("secBtn")
        self.start_lms_btn.setMinimumHeight(34)
        self.start_lms_btn.clicked.connect(self.start_lms)
        h_lms.addWidget(self.start_lms_btn)
        lms_layout.addLayout(h_lms)

        self.auto_start_lms_cb = QCheckBox(tr("settings_auto_start_lms"), self)
        self.auto_start_lms_cb.setChecked(config.get("auto_start_local_server", True))
        lms_layout.addWidget(self.auto_start_lms_cb)

        self.lms_status_lbl = QLabel("", self)
        self.lms_status_lbl.setWordWrap(True)
        lms_layout.addWidget(self.lms_status_lbl)
        lay_eng.addWidget(self.lms_group)

        self.populate_local_models()

        self.nllb_group = QGroupBox(tr("settings_nllb_group"), self)
        nllb_layout = QGridLayout(self.nllb_group)
        nllb_layout.setContentsMargins(12, 8, 12, 10)
        nllb_layout.setHorizontalSpacing(10)
        nllb_layout.setVerticalSpacing(8)

        self.dev_lbl = QLabel(tr("settings_device"), self)
        self.device_combo = make_compact_combo(QComboBox(self))
        self.device_combo.setMinimumHeight(34)
        gpu_name = get_gpu_display_name()
        nllb_auto_lbl = (
            f"⚡ Авто → выбран GPU CUDA ({gpu_name})"
            if nllb_translator.check_cuda_available()
            else tr("settings_dev_auto")
        )
        self.device_combo.addItem(nllb_auto_lbl, "auto")
        self.device_combo.addItem(f"NVIDIA CUDA ({gpu_name})", "cuda")
        self.device_combo.addItem(tr("settings_dev_cpu"), "cpu")
        idx = self.device_combo.findData(config.get("device", "auto"))
        if idx >= 0:
            self.device_combo.setCurrentIndex(idx)
        nllb_layout.addWidget(self.dev_lbl, 0, 0)
        nllb_layout.addWidget(self.device_combo, 0, 1)

        self.proxy_lbl = QLabel(tr("settings_proxy"), self)
        self.proxy_edit = QLineEdit(config.get("proxy", ""))
        self.proxy_edit.setPlaceholderText("Необязательно (например http://127.0.0.1:10808)")
        self.proxy_edit.setMinimumHeight(34)
        nllb_layout.addWidget(self.proxy_lbl, 1, 0)
        nllb_layout.addWidget(self.proxy_edit, 1, 1)
        nllb_layout.setColumnStretch(1, 1)
        lay_eng.addWidget(self.nllb_group)
        lay_eng.addStretch()
        self.tabs.addTab(sc_eng, tr("tab_engines"))

        # =====================================================================
        # TAB 4: ⌨ Клавиши (Global Hotkeys & Wrong Layout Auto-Fix)
        # =====================================================================
        sc_hk, lay_hk = _make_tab_page()

        self.hk_group = QGroupBox(tr("settings_hk_group"), self)
        hk_layout = QVBoxLayout(self.hk_group)
        hk_layout.setContentsMargins(12, 8, 12, 10)
        hk_layout.setSpacing(8)

        self.hk_enabled_cb = QCheckBox(tr("settings_hk_enable"), self)
        self.hk_enabled_cb.setChecked(config.get("hotkeys_enabled", True))
        hk_layout.addWidget(self.hk_enabled_cb)

        self.fix_layout_cb = QCheckBox(tr("settings_fix_layout"), self)
        self.fix_layout_cb.setChecked(config.get("fix_layout_on_translate", True))
        hk_layout.addWidget(self.fix_layout_cb)

        self.hk_container = QWidget(self)
        hk_grid = QGridLayout(self.hk_container)
        hk_grid.setContentsMargins(0, 4, 0, 4)
        hk_grid.setHorizontalSpacing(10)
        hk_grid.setVerticalSpacing(8)

        self.lbl_hk_trans = QLabel(tr("settings_hk_trans"), self)
        self.edit_hk_trans = QKeySequenceEdit(QKeySequence(pynput_to_qt(config.get("hotkey_translate", "<ctrl>+q"))), self)
        self.edit_hk_trans.setMinimumHeight(32)
        hk_grid.addWidget(self.lbl_hk_trans, 0, 0)
        hk_grid.addWidget(self.edit_hk_trans, 0, 1)

        self.lbl_hk_repl = QLabel(tr("settings_hk_replace"), self)
        self.edit_hk_repl = QKeySequenceEdit(QKeySequence(pynput_to_qt(config.get("hotkey_replace", "<ctrl>+<shift>+q"))), self)
        self.edit_hk_repl.setMinimumHeight(32)
        hk_grid.addWidget(self.lbl_hk_repl, 1, 0)
        hk_grid.addWidget(self.edit_hk_repl, 1, 1)

        self.lbl_hk_layout = QLabel(tr("settings_hk_layout"), self)
        self.edit_hk_layout = QKeySequenceEdit(QKeySequence(pynput_to_qt(config.get("hotkey_layout", "<pause>"))), self)
        self.edit_hk_layout.setMinimumHeight(32)
        hk_grid.addWidget(self.lbl_hk_layout, 2, 0)
        hk_grid.addWidget(self.edit_hk_layout, 2, 1)

        self.lbl_hk_layout_trans = QLabel(tr("settings_hk_layout_trans"), self)
        self.edit_hk_layout_trans = QKeySequenceEdit(QKeySequence(pynput_to_qt(config.get("hotkey_layout_translate", "<ctrl>+<shift>+r"))), self)
        self.edit_hk_layout_trans.setMinimumHeight(32)
        hk_grid.addWidget(self.lbl_hk_layout_trans, 3, 0)
        hk_grid.addWidget(self.edit_hk_layout_trans, 3, 1)

        self.lbl_hk_ocr = QLabel(tr("settings_hk_ocr"), self)
        self.edit_hk_ocr = QKeySequenceEdit(QKeySequence(pynput_to_qt(config.get("hotkey_ocr", "<ctrl>+<shift>+s"))), self)
        self.edit_hk_ocr.setMinimumHeight(32)
        hk_grid.addWidget(self.lbl_hk_ocr, 4, 0)
        hk_grid.addWidget(self.edit_hk_ocr, 4, 1)

        self.lbl_hk_voice = QLabel(tr("settings_hk_voice"), self)
        self.edit_hk_voice = QKeySequenceEdit(QKeySequence(pynput_to_qt(config.get("hotkey_voice", "<ctrl>+<shift>+m"))), self)
        self.edit_hk_voice.setMinimumHeight(32)
        hk_grid.addWidget(self.lbl_hk_voice, 5, 0)
        hk_grid.addWidget(self.edit_hk_voice, 5, 1)

        self.lbl_hk_gdict = QLabel(tr("settings_hk_global_dictate"), self)
        self.edit_hk_gdict = QKeySequenceEdit(QKeySequence(pynput_to_qt(config.get("hotkey_global_dictate", "<ctrl>+<shift>+<space>"))), self)
        self.edit_hk_gdict.setMinimumHeight(32)
        hk_grid.addWidget(self.lbl_hk_gdict, 6, 0)
        hk_grid.addWidget(self.edit_hk_gdict, 6, 1)
        hk_grid.setColumnStretch(1, 1)

        self.gdict_hk_edit.keySequenceChanged.connect(
            lambda seq: self.edit_hk_gdict.setKeySequence(seq) if self.edit_hk_gdict.keySequence() != seq else None
        )
        self.edit_hk_gdict.keySequenceChanged.connect(
            lambda seq: self.gdict_hk_edit.setKeySequence(seq) if self.gdict_hk_edit.keySequence() != seq else None
        )

        h_reset = QHBoxLayout()
        self.reset_hk_btn = QPushButton(f"↺ {tr('settings_hk_reset')}", self)
        self.reset_hk_btn.setObjectName("secBtn")
        self.reset_hk_btn.setMinimumHeight(28)
        self.reset_hk_btn.clicked.connect(self.reset_hotkeys_to_default)
        h_reset.addWidget(self.reset_hk_btn)
        h_reset.addStretch()
        hk_grid.addLayout(h_reset, 7, 0, 1, 2)

        hk_layout.addWidget(self.hk_container)
        self.hk_container.setEnabled(self.hk_enabled_cb.isChecked())
        self.hk_enabled_cb.toggled.connect(self.hk_container.setEnabled)

        self.hk_info = QLabel(tr("settings_hk_info"), self)
        self.hk_info.setWordWrap(True)
        self.hk_info.setStyleSheet(f"color: {p['text_dim']}; font-size: 11px;")
        hk_layout.addWidget(self.hk_info)
        lay_hk.addWidget(self.hk_group)
        lay_hk.addStretch()
        self.tabs.addTab(sc_hk, tr("tab_hotkeys"))

        dialog_layout.addWidget(self.tabs, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        self.cancel_btn = QPushButton(tr("settings_cancel"), self)
        self.cancel_btn.setObjectName("secBtn")
        self.cancel_btn.setMinimumHeight(36)
        self.cancel_btn.clicked.connect(self.reject)
        btns.addWidget(self.cancel_btn)

        self.save_btn = QPushButton(tr("settings_save"), self)
        self.save_btn.setMinimumHeight(36)
        self.save_btn.clicked.connect(self.save_settings)
        btns.addWidget(self.save_btn)
        dialog_layout.addLayout(btns)

        # Open requested initial tab directly
        tab_map = {"general": 0, "voice": 1, "commands": 2, "engines": 3, "hotkeys": 4}
        if initial_tab in tab_map:
            self.tabs.setCurrentIndex(tab_map[initial_tab])
        elif scroll_to_voice:
            self.tabs.setCurrentIndex(1)

    def _apply_selected_vcmd_preset(self):
        lang_code = self.vcmd_preset_combo.currentData() or "ru"
        preset = get_preset_for_lang(lang_code)
        self.vcmd_trigger_edit.setText(str(preset.get("trigger", "command")))
        ph_dict = preset.get("phrases", {})
        if isinstance(ph_dict, dict):
            for act_key, ed in self.vcmd_phrase_edits.items():
                ed.setText(str(ph_dict.get(act_key, "")))

    def _on_voice_dev_combo_changed(self):
        self.voice_vram_combo.setEnabled(self.voice_dev_combo.currentData() == "auto")
        self._refresh_voice_gpu_badge()

    def _refresh_voice_gpu_badge(self):
        dark = is_dark_mode()
        ok_col = "#10b981" if dark else "#059669"
        info_col = "#38bdf8" if dark else "#0284c7"
        tier = self.voice_model_combo.currentData() or "turbo"
        if tier == "parakeet_v3":
            self.cudnn_dl_btn.hide()
            self.voice_gpu_info_lbl.setText("✓ Режим ONNX Runtime INT8: быстрая работа напрямую на процессоре CPU (VRAM видеокарты не расходуется).")
            self.voice_gpu_info_lbl.setStyleSheet(f"color: {ok_col}; font-weight: 600; font-size: 11px;")
            return

        sel_dev = self.voice_dev_combo.currentData() or "auto"
        sel_vram = int(self.voice_vram_combo.currentData() or 2500)

        has_gpu = speech_engine.has_nvidia_cuda_device()
        has_cudnn = speech_engine.check_cuda_available() if has_gpu else False
        auto_idx = self.voice_dev_combo.findData("auto")

        if not has_gpu:
            if auto_idx >= 0:
                self.voice_dev_combo.setItemText(auto_idx, "⚡ Авто → сейчас CPU INT8 (GPU не обнаружен)")
        elif not has_cudnn:
            if auto_idx >= 0:
                self.voice_dev_combo.setItemText(auto_idx, "⚡ Авто → сейчас CPU INT8 (требуется cuDNN 9)")

        if sel_dev == "cpu":
            self.voice_gpu_info_lbl.setText("ℹ️ Выбран режим Только CPU INT8 (видеопамять GPU не расходуется).")
            self.voice_gpu_info_lbl.setStyleSheet(f"color: {info_col}; font-size: 11px;")
            self.cudnn_dl_btn.hide()
        elif not has_gpu:
            self.voice_gpu_info_lbl.setText("ℹ️ Видеокарта NVIDIA CUDA не обнаружена — активен быстрый режим CPU INT8.")
            self.voice_gpu_info_lbl.setStyleSheet(f"color: {info_col}; font-size: 11px;")
            self.cudnn_dl_btn.hide()
        elif not has_cudnn:
            self.voice_gpu_info_lbl.setText(
                "⚡ Обнаружена видеокарта NVIDIA, но на ПК не найдены библиотеки cuDNN 9. "
                "Скачайте их в 1 клик ниже для многократного ускорения распознавания речи на GPU:"
            )
            self.voice_gpu_info_lbl.setStyleSheet("color: #d97706; font-weight: 600; font-size: 11px;")
            self.cudnn_dl_btn.show()
        else:
            from app.speech_recognizer import get_free_gpu_vram_mb
            free_mb = get_free_gpu_vram_mb()
            self.cudnn_dl_btn.hide()
            if 0 <= free_mb < sel_vram:
                if auto_idx >= 0:
                    self.voice_dev_combo.setItemText(
                        auto_idx,
                        f"⚡ Авто → временно CPU INT8 (свободно {free_mb / 1024.0:.1f} ГБ < {sel_vram / 1024.0:.1f} ГБ)",
                    )
            else:
                if auto_idx >= 0:
                    free_gb_txt = f" • свободно {free_mb / 1024.0:.1f} ГБ VRAM" if free_mb >= 0 else ""
                    self.voice_dev_combo.setItemText(auto_idx, f"⚡ Авто → выбран GPU CUDA{free_gb_txt}")

            if sel_dev == "auto" and 0 <= free_mb < sel_vram:
                self.voice_gpu_info_lbl.setText(
                    f"ℹ️ cuDNN 9 активен, но сейчас свободно {free_mb} МБ VRAM (< порога {sel_vram} МБ) — временно используется CPU."
                )
                self.voice_gpu_info_lbl.setStyleSheet(f"color: {info_col}; font-weight: 600; font-size: 11px;")
            else:
                vram_txt = f" (свободно {free_mb} МБ VRAM)" if free_mb >= 0 else ""
                self.voice_gpu_info_lbl.setText(f"✓ GPU-ускорение NVIDIA CUDA + cuDNN 9 активно и готово{vram_txt}!")
                self.voice_gpu_info_lbl.setStyleSheet(f"color: {ok_col}; font-weight: 600; font-size: 11px;")

    def _download_cudnn9(self):
        mdir = self.models_dir_edit.text().strip()
        if mdir:
            config.set("models_root_dir", mdir)
        dlg = DownloadDialog(self, kind="cudnn9")
        if dlg.start():
            speech_engine.reset_cuda_cache()
            speech_engine.unload_model()
        self._refresh_voice_gpu_badge()

    def _on_gain_slider_changed(self, val: int):
        self.gain_lbl.setText(f"{tr('settings_voice_gain')} {val}%")
        # Update runtime gain immediately so live mic test reflects slider movement in real time
        config.data["stt_mic_gain"] = round(val / 100.0, 2)

    def _on_out_dev_changed(self):
        dev_id = self.out_dev_combo.currentData() or ""
        config.data["audio_output_device"] = dev_id
        sys_vol, _ = get_endpoint_volume_and_mute(dev_id)
        if sys_vol is not None:
            self.out_vol_slider.blockSignals(True)
            self.out_vol_slider.setValue(max(0, min(100, sys_vol)))
            self.out_vol_slider.blockSignals(False)
            self.out_vol_lbl.setText(f"{tr('settings_audio_out_vol')} {sys_vol}%")
            config.data["audio_output_volume"] = sys_vol

    def _on_out_vol_changed(self, val: int):
        self.out_vol_lbl.setText(f"{tr('settings_audio_out_vol')} {val}%")
        config.data["audio_output_volume"] = int(val)
        dev_id = self.out_dev_combo.currentData() or ""
        set_endpoint_volume(dev_id, int(val))

    def _test_audio_output(self):
        config.data["audio_output_device"] = self.out_dev_combo.currentData() or ""
        config.data["audio_output_volume"] = int(self.out_vol_slider.value())
        sample = "Проверка звука." if config.get("ui_language", "ru") == "ru" else "Audio output test."
        tts_service.toggle_speak(sample, lang_hint=config.get("ui_language", "ru"), tag="settings_test")

    def _toggle_mic_test(self):
        if self._mic_tester.is_recording:
            self._stop_mic_test()
        else:
            dev_id = self.mic_combo.currentData() or ""
            self.test_waveform.reset()
            self.test_waveform.show()
            if self._mic_tester.start_recording(test_only=True, device_id_override=dev_id):
                self.test_mic_btn.setText(tr("settings_voice_test_stop"))
            else:
                self.test_waveform.hide()

    def _restart_mic_test_if_active(self):
        if self._mic_tester.is_recording:
            self._stop_mic_test()
            self._toggle_mic_test()

    def _stop_mic_test(self):
        if self._mic_tester.is_recording:
            self._mic_tester.stop_recording(cancel=True)
        self.test_mic_btn.setText(tr("settings_voice_test_btn"))
        self.test_waveform.hide()

    def _on_test_waveform(self, peaks: list, speech_active: bool):
        self.test_waveform.push_samples(peaks, speech_active)

    def reject(self):
        self._stop_mic_test()
        tts_service.stop()
        config.data["stt_mic_gain"] = self._initial_gain
        config.data["audio_output_device"] = self._initial_out_dev
        config.data["audio_output_volume"] = self._initial_out_vol
        if self._initial_sys_out_vol is not None:
            set_endpoint_volume(self._initial_out_dev, self._initial_sys_out_vol)
        super().reject()

    def closeEvent(self, event):
        self._stop_mic_test()
        tts_service.stop()
        super().closeEvent(event)

    def _browse_models_dir(self):
        cur = self.models_dir_edit.text().strip() or get_effective_models_root()
        chosen = QFileDialog.getExistingDirectory(self, "Папка хранения моделей NLLB и Whisper", cur)
        if chosen:
            self.models_dir_edit.setText(chosen)
            config.set("models_root_dir", chosen)
            self._update_voice_model_status()

    def _refresh_settings_vram_label(self):
        if not hasattr(self, "vram_live_info_lbl"):
            return
        from app.local_models import get_gpu_vram_stats_mb
        stats = get_gpu_vram_stats_mb(max_age_sec=0.0)
        dark = is_dark_mode()
        if not stats or stats[2] <= 0:
            self.vram_live_info_lbl.hide()
            return
        used_mb, free_mb, total_mb = stats
        pct = int(round((used_mb / max(total_mb, 1)) * 100))
        if pct >= 85:
            col = "#ef4444"
            icon = "🔥"
        elif pct >= 70:
            col = "#f59e0b" if dark else "#d97706"
            icon = "⚠️"
        else:
            col = "#10b981" if dark else "#059669"
            icon = "📊"
        self.vram_live_info_lbl.setText(
            f"{icon} Видеопамять GPU сейчас: занято {used_mb / 1024.0:.1f} из {total_mb / 1024.0:.1f} ГБ "
            f"({pct}% • свободно {free_mb / 1024.0:.1f} ГБ)"
        )
        self.vram_live_info_lbl.setStyleSheet(f"color: {col}; font-weight: 700; font-size: 12px;")
        self.vram_live_info_lbl.show()

    def _after_vram_button_action(self, fallback_msg: str):
        msg = fallback_msg
        if self.parent() and hasattr(self.parent(), "_last_vram_clean_msg") and self.parent()._last_vram_clean_msg:
            msg = self.parent()._last_vram_clean_msg
        ok_col = "#059669" if not is_dark_mode() else "#10b981"
        self.vram_action_status_lbl.setText(f"✓ {msg}")
        self.vram_action_status_lbl.setStyleSheet(f"color: {ok_col}; font-weight: 700; font-size: 12px;")
        self.vram_action_status_lbl.show()
        self.lms_status_lbl.setText(f"✓ {msg}")
        self.lms_status_lbl.setStyleSheet(f"color: {ok_col}; font-weight: bold;")
        self._refresh_settings_vram_label()
        self._refresh_voice_gpu_badge()
        self.populate_local_models()

    def _on_free_vram(self):
        self.free_vram_clicked.emit()
        self._after_vram_button_action("Видеопамять (VRAM) переводчика освобождена.")

    def _on_global_free_vram(self):
        self.global_free_vram_clicked.emit()
        self._after_vram_button_action("Глобальная очистка VRAM выполнена.")

    def _update_voice_model_status(self):
        tier = self.voice_model_combo.currentData() or "turbo"
        dark = is_dark_mode()
        p = get_palette(dark)
        ok_col = "#059669" if not dark else "#10b981"
        warn_col = "#d97706" if not dark else "#f59e0b"
        if is_whisper_model_complete(tier):
            self.voice_status_lbl.setText(tr("settings_voice_ready"))
            self.voice_status_lbl.setStyleSheet(f"color: {ok_col}; font-weight: 600;")
            self.voice_dl_btn.setEnabled(False)
            self.voice_dl_btn.setText("✓ Скачана")
        else:
            self.voice_status_lbl.setText("Модель ещё не скачана на диск.")
            self.voice_status_lbl.setStyleSheet(f"color: {warn_col};")
            self.voice_dl_btn.setEnabled(True)
            self.voice_dl_btn.setText(tr("settings_voice_download"))

        if hasattr(self, "voice_model_hint_lbl"):
            is_pk = tier == "parakeet_v3"
            self.voice_model_hint_lbl.setText(tr("parakeet_hint_active") if is_pk else tr("whisper_hint_active"))
            hint_bg = ("#172554" if dark else "#eff6ff") if is_pk else p["tool_bg"]
            hint_fg = ("#93c5fd" if dark else "#1e40af") if is_pk else p["text_muted"]
            hint_bdr = "#3b82f6" if is_pk else p["card_border"]
            self.voice_model_hint_lbl.setStyleSheet(f"""
                QLabel {{
                    background-color: {hint_bg}; color: {hint_fg}; border: 1px solid {hint_bdr};
                    border-radius: 6px; padding: 6px 8px; font-size: 11px;
                }}
            """)
        if hasattr(self, "voice_dev_combo"):
            is_pk = tier == "parakeet_v3"
            self.voice_dev_combo.setEnabled(not is_pk)
            self.voice_vram_combo.setEnabled((not is_pk) and self.voice_dev_combo.currentData() == "auto")
            self._refresh_voice_gpu_badge()

    def _download_selected_voice_model(self):
        mdir = self.models_dir_edit.text().strip()
        if mdir:
            config.set("models_root_dir", mdir)
        tier = self.voice_model_combo.currentData() or "turbo"
        config.set("stt_model_size", tier)
        dlg = DownloadDialog(self, kind="whisper", whisper_size=tier)
        dlg.start()
        self._update_voice_model_status()

    def on_ui_lang_changed(self):
        new_lang = self.ui_lang_combo.currentData()
        if new_lang:
            config.set("ui_language", new_lang)
            if self.parent() and hasattr(self.parent(), "retranslate_ui"):
                self.parent().retranslate_ui()

    def reset_hotkeys_to_default(self):
        self.edit_hk_trans.setKeySequence(QKeySequence("Ctrl+Q"))
        self.edit_hk_repl.setKeySequence(QKeySequence("Ctrl+Shift+Q"))
        self.edit_hk_layout.setKeySequence(QKeySequence("Pause"))
        self.edit_hk_layout_trans.setKeySequence(QKeySequence("Ctrl+Shift+R"))
        self.edit_hk_ocr.setKeySequence(QKeySequence("Ctrl+Shift+S"))
        self.edit_hk_voice.setKeySequence(QKeySequence("Ctrl+Shift+M"))
        self.edit_hk_gdict.setKeySequence(QKeySequence("Ctrl+Shift+Space"))
        self.gdict_hk_edit.setKeySequence(QKeySequence("Ctrl+Shift+Space"))
        self.fix_layout_cb.setChecked(True)

    def populate_local_models(self):
        self.lms_model_combo.blockSignals(True)
        self.lms_model_combo.clear()

        from app.local_models import get_all_local_models, get_active_lms_model, is_model_match, get_gpu_vram_stats_mb
        models = get_all_local_models()
        active_model = get_active_lms_model()
        configured_model = (config.get("lm_studio_model", "") or "").strip()
        configured_backend = (config.get("local_model_backend", "auto") or "auto").strip()
        vram_stats = get_gpu_vram_stats_mb(max_age_sec=5.0)
        hard_vram_bytes = int(vram_stats[2] * 0.88 * 1024 * 1024) if (vram_stats and vram_stats[2] > 0) else 0

        # Item 0: Explicit Auto-select option so opening & saving Settings never overwrites "" with a random 27B model!
        self.lms_model_combo.addItem(tr("settings_lms_model_auto"), {
            "id": "",
            "backend": "auto",
            "url": "http://127.0.0.1:1234/v1",
        })

        selected_idx = 0
        matched_cfg = False
        for idx, m in enumerate(models, start=1):
            badge = "[LM Studio]" if m.get("backend") == "lmstudio" else "[Ollama]"
            vis_tag = " 📷" if m.get("is_vision") else ""
            sz_part = f" ({m['size_str']})" if m.get("size_str") else ""
            item_text = f"{badge} {m['name']}{sz_part}{vis_tag}"
            if hard_vram_bytes > 0 and int(m.get("size_bytes", 0) or 0) > hard_vram_bytes:
                item_text += " [⚠️ > VRAM]"
            if active_model and is_model_match(active_model, m["id"]):
                item_text += " [В памяти]"
            self.lms_model_combo.addItem(item_text, m)
            if configured_model and not matched_cfg and is_model_match(m["id"], configured_model):
                selected_idx = idx
                matched_cfg = True

        self.lms_model_combo.addItem(tr("settings_lms_model_manual"), {
            "id": "",
            "backend": "custom",
            "url": self.lms_url.text().strip() or "http://127.0.0.1:1234/v1",
        })
        if configured_backend == "custom" and not configured_model:
            selected_idx = self.lms_model_combo.count() - 1

        self.lms_model_combo.setCurrentIndex(selected_idx)
        self.lms_model_combo.blockSignals(False)
        self.on_lms_model_changed(selected_idx)

    def on_lms_model_changed(self, index: int):
        data = self.lms_model_combo.currentData()
        if not data:
            return
        backend = data.get("backend", "auto")
        if backend == "ollama":
            self.lms_url.setText("http://127.0.0.1:11434/v1")
        elif backend == "lmstudio":
            self.lms_url.setText("http://127.0.0.1:1234/v1")

    def refresh_local_models(self):
        self.lms_status_lbl.setText("Сканирование локальных моделей на всех дисках...")
        self.lms_status_lbl.setStyleSheet("color: #0284c7;")
        QApplication.processEvents()
        self.populate_local_models()
        count = max(0, self.lms_model_combo.count() - 2)
        ok_col = "#059669" if not is_dark_mode() else "#10b981"
        self.lms_status_lbl.setText(f"✓ Найдено локальных моделей: {count}")
        self.lms_status_lbl.setStyleSheet(f"color: {ok_col};")

    def load_selected_model(self):
        data = self.lms_model_combo.currentData()
        if not data:
            return
        model_id = data.get("id", "")
        backend = data.get("backend", "auto")
        self.lms_status_lbl.setText(f"Запуск сервера и загрузка '{model_id or 'авто'}' в память...")
        self.lms_status_lbl.setStyleSheet("color: #0284c7;")
        QApplication.processEvents()

        from app.local_models import ensure_model_ready
        ok, msg, eff_url, eff_mod = ensure_model_ready(model_id, backend=backend)
        if ok:
            if eff_url:
                self.lms_url.setText(eff_url)
            ok_col = "#059669" if not is_dark_mode() else "#10b981"
            self.lms_status_lbl.setText(f"✓ {msg} ({eff_mod})")
            self.lms_status_lbl.setStyleSheet(f"color: {ok_col}; font-weight: bold;")
            self._refresh_settings_vram_label()
            self.populate_local_models()
        else:
            self.lms_status_lbl.setText(f"✕ {msg}")
            self.lms_status_lbl.setStyleSheet("color: #ef4444; font-weight: bold;")

    def test_lms(self):
        url = self.lms_url.text().strip()
        lmstudio_translator.base_url = url
        is_on, model, _ = lmstudio_translator.check_connection()
        ok_col = "#059669" if not is_dark_mode() else "#10b981"
        if is_on:
            loaded_info = f", активна: {model}" if model else ""
            self.lms_status_lbl.setText(f"✓ Подключено к {lmstudio_translator.base_url}{loaded_info}")
            self.lms_status_lbl.setStyleSheet(f"color: {ok_col}; font-weight: bold;")
        else:
            avail, b_lbl, m_lbl = lmstudio_translator.get_offline_ready_summary()
            if avail and self.auto_start_lms_cb.isChecked():
                self.lms_status_lbl.setText(f"💤 Сервер спит, но модель [{b_lbl}] {m_lbl} найдена на диске и запустится автоматически при переводе!")
                self.lms_status_lbl.setStyleSheet("color: #0284c7; font-weight: 600;")
            else:
                self.lms_status_lbl.setText(f"✕ Сервер пока не запущен ({url}). Нажмите «Запустить сервер».")
                self.lms_status_lbl.setStyleSheet("color: #d97706; font-weight: bold;")

    def start_lms(self):
        self.load_selected_model()

    def save_settings(self):
        self._stop_mic_test()
        data = self.lms_model_combo.currentData() or {}
        config.set("lm_studio_model", data.get("id", ""))
        config.set("local_model_backend", data.get("backend", "auto"))
        config.set("auto_start_local_server", self.auto_start_lms_cb.isChecked())
        config.set("lm_studio_url", self.lms_url.text().strip())

        mdir = self.models_dir_edit.text().strip()
        old_mdir = config.get("models_root_dir", "")
        config.set("models_root_dir", mdir)
        config.set("vram_timeout_minutes", int(self.vram_combo.currentData() or 0))
        cap_val = self.vram_cap_combo.currentData()
        config.set("llm_max_vram_pct", int(cap_val) if cap_val is not None else 80)

        # Voice
        old_stt = config.get("stt_model_size", "turbo")
        old_stt_dev = config.get("stt_device", "auto")
        old_stt_vram = int(config.get("stt_min_free_vram_mb", 2500) or 2500)
        new_stt = self.voice_model_combo.currentData() or "turbo"
        new_stt_dev = self.voice_dev_combo.currentData() or "auto"
        new_stt_vram = int(self.voice_vram_combo.currentData() or 2500)
        config.set("stt_model_size", new_stt)
        config.set("stt_device", new_stt_dev)
        config.set("stt_min_free_vram_mb", new_stt_vram)
        config.set("stt_mic_device", self.mic_combo.currentData() or "")
        config.set("stt_mic_gain", round(self.gain_slider.value() / 100.0, 2))
        config.set("audio_output_device", self.out_dev_combo.currentData() or "")
        config.set("audio_output_volume", int(self.out_vol_slider.value()))
        config.set("stt_mute_output_on_record", self.mute_on_rec_cb.isChecked())
        config.set("stt_noise_filter", self.voice_noise_cb.isChecked())
        config.set("stt_agc", self.voice_agc_cb.isChecked())
        config.set("stt_hotwords", self.voice_hotwords_edit.text().strip())
        config.set("stt_auto_stop_silence", self.voice_autostop_cb.isChecked())
        config.set("stt_live_preview", self.voice_live_cb.isChecked())
        config.set("stt_auto_translate", self.voice_autotran_cb.isChecked())
        config.set("global_dictate_autostop", bool(self.gdict_mode_combo.currentData()))
        config.set("global_dictate_method", self.gdict_method_combo.currentData() or "unicode")
        config.set("global_dictate_keep_open", self.gdict_keep_open_cb.isChecked())
        config.set("voice_commands_enabled", self.voice_commands_cb.isChecked())
        config.set("auto_newline_after_heading", self.auto_nl_heading_cb.isChecked())
        config.set("voice_command_trigger", self.vcmd_trigger_edit.text().strip())
        saved_phrases = {}
        for act_key, ed in self.vcmd_phrase_edits.items():
            val = ed.text().strip()
            if val:
                saved_phrases[act_key] = val
        config.set("voice_command_phrases", saved_phrases)
        if old_stt != new_stt or old_stt_dev != new_stt_dev or old_stt_vram != new_stt_vram or old_mdir != mdir:
            speech_engine.unload_model()

        # NLLB & Proxy
        old_dev = config.get("device", "auto")
        new_dev = self.device_combo.currentData()
        config.set("device", new_dev)
        config.set("proxy", self.proxy_edit.text().strip())
        config.set("minimize_to_tray", bool(self.close_action_combo.currentData()))
        config.set("start_minimized", self.start_min_cb.isChecked())
        config.set("ui_language", self.ui_lang_combo.currentData() or "ru")
        set_windows_autostart(self.win_autostart_cb.isChecked())

        # Hotkeys
        config.set("hotkeys_enabled", self.hk_enabled_cb.isChecked())
        config.set("fix_layout_on_translate", self.fix_layout_cb.isChecked())

        for edit_w, cfg_key in (
            (self.edit_hk_trans, "hotkey_translate"),
            (self.edit_hk_repl, "hotkey_replace"),
            (self.edit_hk_layout, "hotkey_layout"),
            (self.edit_hk_layout_trans, "hotkey_layout_translate"),
            (self.edit_hk_ocr, "hotkey_ocr"),
            (self.edit_hk_voice, "hotkey_voice"),
            (self.edit_hk_gdict, "hotkey_global_dictate"),
        ):
            seq = edit_w.keySequence().toString()
            if seq:
                p_str = qt_to_pynput(seq)
                if p_str:
                    config.set(cfg_key, p_str)

        nllb_translator.refresh_model_path()
        if old_dev != new_dev and nllb_translator.is_loaded:
            nllb_translator.reload_model()
        self.accept()


# --- Searchable Language ComboBox Component ---

class SearchableLanguageComboBox(QComboBox):
    def __init__(self, is_source: bool = True, parent=None):
        super().__init__(parent)
        self.is_source = is_source
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setMinimumWidth(140)
        make_compact_combo(self, 10)
        self.setMaxVisibleItems(18)

        le = self.lineEdit()
        le.setPlaceholderText(tr("search_src_tip") if is_source else tr("search_tgt_tip"))
        le.setClearButtonEnabled(True)
        le.returnPressed.connect(self._on_return_pressed)
        le.installEventFilter(self)

        self.completer = QCompleter(self.model(), self)
        self.completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        comp_lv = HoverListView()
        comp_lv.setItemDelegate(ComboHoverDelegate(comp_lv))
        self.completer.setPopup(comp_lv)
        self.setCompleter(self.completer)
        self.completer.activated.connect(self._on_completer_activated)

        self.apply_popup_theme()
        self.populate_items()

    def apply_popup_theme(self):
        p = get_palette(is_dark_mode())
        self.completer.popup().setStyleSheet(f"""
            QListView {{
                background-color: {p['card_bg']};
                color: {p['text_main']};
                border: 1px solid #3b82f6;
                border-radius: 6px;
                padding: 3px;
                outline: none;
                font-size: 12px;
            }}
        """)

    def eventFilter(self, obj, event):
        if obj == self.lineEdit():
            if event.type() == QEvent.Type.FocusIn:
                QTimer.singleShot(0, self.lineEdit().selectAll)
            elif event.type() == QEvent.Type.FocusOut:
                self._on_return_pressed()
        return super().eventFilter(obj, event)

    def populate_items(self, selected_code: Optional[str] = None):
        curr = selected_code if selected_code is not None else (self.currentData() or "auto")
        self.blockSignals(True)
        self.clear()

        self.addItem(tr("auto_detect") if self.is_source else tr("auto_pair"), "auto")
        ui_lang = config.get("ui_language", "ru")

        cfg_key = "recent_source_langs" if self.is_source else "recent_target_langs"
        recents = config.get(cfg_key, ["ru", "en"])
        if not isinstance(recents, list):
            recents = ["ru", "en"]

        valid_recents = [c for c in recents if c and c != "auto" and c in LANGUAGES]
        if valid_recents:
            self.insertSeparator(self.count())
            for code in valid_recents:
                info = get_language_info(code)
                disp = get_display_name(code, locale=ui_lang)
                self.addItem(f"⭐ {disp}", info["key"])

        self.insertSeparator(self.count())
        for item in get_sorted_languages(locale=ui_lang):
            disp = get_display_name(item["key"], locale=ui_lang)
            self.addItem(disp, item["key"])

        idx = self.findData(curr)
        self.setCurrentIndex(idx if idx >= 0 else 0)
        self.blockSignals(False)

    def select_code(self, code: str, record: bool = True):
        idx = self.findData(code)
        if idx < 0:
            info = get_language_info(code)
            idx = self.findData(info.get("key", code))
        if idx >= 0:
            self.setCurrentIndex(idx)
        if record and code != "auto":
            self.record_recent(code)

    def record_recent(self, code: str):
        if not code or code == "auto":
            return
        info = get_language_info(code)
        key = info.get("key", code)
        cfg_key = "recent_source_langs" if self.is_source else "recent_target_langs"
        recents = [c for c in (config.get(cfg_key, ["ru", "en"]) or []) if c and c != "auto"]
        if key in recents:
            recents.remove(key)
        recents.insert(0, key)
        config.set(cfg_key, recents[:6])

    def showPopup(self):
        self.populate_items(self.currentData() or "auto")
        super().showPopup()

    def _on_return_pressed(self):
        text = self.lineEdit().text().strip().lower()
        if not text:
            idx = self.findData("auto")
            if idx >= 0:
                self.setCurrentIndex(idx)
            return
        for exact in (True, False):
            for i in range(self.count()):
                d = self.itemData(i)
                if not d:
                    continue
                it_low = self.itemText(i).lower()
                d_low = str(d).lower()
                if (exact and (text == it_low or text == d_low)) or (not exact and (text in it_low or text in d_low)):
                    self.setCurrentIndex(i)
                    self.lineEdit().clearFocus()
                    return
        self.setEditText(self.itemText(self.currentIndex()))

    def _on_completer_activated(self, text: str):
        for i in range(self.count()):
            if self.itemText(i) == text:
                self.setCurrentIndex(i)
                self.lineEdit().clearFocus()
                break

    def retranslate(self):
        self.lineEdit().setPlaceholderText(tr("search_src_tip") if self.is_source else tr("search_tgt_tip"))
        self.populate_items(self.currentData() or "auto")


# --- Main Window ---

class MainWindow(QMainWindow):
    ui_language_changed = pyqtSignal()
    theme_changed = pyqtSignal()
    hotkeys_changed = pyqtSignal()
    free_vram_requested = pyqtSignal()
    global_free_vram_requested = pyqtSignal()
    global_dictate_hud_requested = pyqtSignal()
    exit_app_requested = pyqtSignal()
    _vram_stats_ready = pyqtSignal(int, int, int)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(format_app_window_title())
        self.resize(1080, 720)
        self.setMinimumSize(780, 520)

        self.current_req_id = 0
        self.nllb_worker: Optional[NllbWorker] = None
        self.lms_worker: Optional[LmsWorker] = None
        self.ocr_worker: Optional[OcrWorker] = None
        self.snipper: Optional[ScreenSnipper] = None
        self.active_workers_count = 0
        self.downloader_checker = ModelDownloader()
        self._gpu_name = get_gpu_display_name()
        self._last_vram_clean_msg: str = ""
        self._vram_stats: Optional[tuple] = None
        self._vram_poll_busy: bool = False
        self._vram_stats_ready.connect(self._on_vram_stats_updated)

        self._last_pre_layout_text: Optional[str] = None
        self._suppress_layout_autofix_once: bool = False

        self.voice_controller = VoiceInputController(self)
        self._voice_before_cursor: str = ""
        self._voice_after_cursor: str = ""
        self._voice_orig_cursor_pos: int = 0
        self._connect_voice_signals()
        tts_service.state_changed.connect(self._on_tts_state_changed)

        self.init_ui()
        self.apply_theme()
        self.update_lang_buttons_ui()
        self.check_backends_status()

        self._vram_poll_timer = QTimer(self)
        self._vram_poll_timer.setInterval(8000)
        self._vram_poll_timer.timeout.connect(self._poll_vram_async)
        self._vram_poll_timer.start()
        self._poll_vram_async(force_fresh=True)

    def _connect_voice_signals(self):
        vc = self.voice_controller
        vc.recording_started.connect(self._on_voice_started)
        vc.level_updated.connect(self._on_voice_level)
        vc.waveform_updated.connect(self._on_voice_waveform)
        vc.partial_transcript.connect(self._on_voice_partial)
        vc.transcribing_final.connect(self._on_voice_transcribing_final)
        vc.final_transcript.connect(self._on_voice_final)
        vc.error_occurred.connect(self._on_voice_error)
        vc.recording_cancelled.connect(self._on_voice_cancelled)

    def closeEvent(self, event):
        if config.get("minimize_to_tray", True):
            event.ignore()
            self.hide()
        else:
            event.accept()
            self.exit_app_requested.emit()

    def toggle_theme(self):
        """Instant on-the-fly Dark <-> Light theme switch (button to the right of Settings gear)."""
        new_dark = not is_dark_mode()
        config.set("dark_mode", new_dark)
        self.apply_theme()
        self.update_lang_buttons_ui()
        self.check_backends_status()
        self.theme_changed.emit()

    def apply_theme(self):
        dark = is_dark_mode()
        p = get_palette(dark)
        self.setStyleSheet(get_main_window_qss(dark))

        if hasattr(self, "app_title_lbl"):
            self.app_title_lbl.setStyleSheet(f"font-size: 16px; font-weight: bold; color: {p['text_main']};")
        if hasattr(self, "version_badge_lbl"):
            v_bg = "#1e293b" if dark else "#e2e8f0"
            v_fg = "#93c5fd" if dark else "#334155"
            v_bdr = "#334155" if dark else "#cbd5e1"
            self.version_badge_lbl.setStyleSheet(f"""
                QLabel {{
                    background-color: {v_bg}; color: {v_fg}; border: 1px solid {v_bdr};
                    border-radius: 5px; padding: 2px 7px; font-size: 11px; font-weight: 700;
                }}
            """)

        if hasattr(self, "theme_btn"):
            self.theme_btn.setText("☀️" if dark else "🌙")
            self.theme_btn.setToolTip(tr("theme_light_tip") if dark else tr("theme_dark_tip"))
        if hasattr(self, "top_vram_btn"):
            self._style_top_vram_btn()

        for btn in getattr(self, "_mode_btns", ()):
            btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {p['tab_bg']}; color: {p['tab_text']};
                    border: 1px solid {p['card_border']}; border-radius: 7px;
                    padding: 6px 14px; font-size: 12px; font-weight: 600;
                }}
                QPushButton:checked {{
                    background-color: #2563eb; color: #ffffff; border: 1px solid #3b82f6;
                }}
                QPushButton:hover:!checked {{
                    background-color: {p['tab_hover']}; color: {p['text_main']};
                }}
            """)

        if hasattr(self, "banner_frame"):
            self.banner_frame.setStyleSheet(f"""
                QFrame {{
                    background-color: {p['banner_bg']}; border: 1px solid {p['banner_border']};
                    border-radius: 8px; padding: 5px 12px;
                }}
            """)
            self.banner_text.setStyleSheet(f"color: {p['banner_text']}; font-size: 12px; font-weight: 500;")

        if hasattr(self, "src_title_lbl"):
            self.src_title_lbl.setStyleSheet(f"font-weight: 600; color: {p['text_main']}; font-size: 12px;")
            self.char_count_lbl.setStyleSheet(f"color: {p['text_dim']}; font-size: 11px;")

        if hasattr(self, "splitter"):
            self.splitter.setStyleSheet(f"QSplitter::handle {{ background-color: {p['card_border']}; width: 5px; border-radius: 2px; }}")

        if hasattr(self, "btn_rec_autostop"):
            self.btn_rec_autostop.apply_style()
            self.btn_rec_manual.apply_style()
            self._style_voice_autotran_pill()

        if hasattr(self, "voice_bar_frame"):
            vb_bg = "#131824" if dark else "#ffffff"
            vb_bdr = "#2e3a52" if dark else "#cbd5e1"
            self.voice_bar_frame.setStyleSheet(f"""
                QFrame#voiceBar {{
                    background-color: {vb_bg}; border: 1px solid {vb_bdr};
                    border-radius: 9px;
                }}
            """)
            self.voice_timer_lbl.setStyleSheet(f"color: {p['text_main']}; font-size: 14px; font-weight: 800; border: none; background: transparent;")
            self.voice_sub_lbl.setStyleSheet("color: #dc2626; font-size: 10px; font-weight: 600; border: none; background: transparent;")
            self.voice_gain_btn.setStyleSheet(f"""
                QPushButton {{
                    background: transparent; color: {p['text_sub']}; border: none;
                    font-size: 11px; font-weight: 600; padding: 1px 3px;
                }}
                QPushButton:hover {{ color: #2563eb; }}
            """)
            self.voice_waveform.update()
            self.voice_vu_meter.update()

        if hasattr(self, "layout_undo_frame"):
            self.layout_undo_frame.setStyleSheet(f"""
                QFrame#undoBar {{
                    background-color: {p['undo_bg']}; border: 1px solid {p['undo_border']};
                    border-radius: 7px; padding: 3px 8px;
                }}
            """)
            self.layout_undo_lbl.setStyleSheet(f"color: {p['undo_text']}; font-size: 11px; border: none;")

        if hasattr(self, "src_combo"):
            self.src_combo.apply_popup_theme()
            self.tgt_combo.apply_popup_theme()

    def init_ui(self):
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(16, 12, 16, 12)
        main_layout.setSpacing(10)

        # 1. Top Bar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        self.app_title_lbl = QLabel("🌐 Local Translator", self)
        top_bar.addWidget(self.app_title_lbl)
        self.version_badge_lbl = QLabel(f"v{APP_VERSION}", self)
        self.version_badge_lbl.setToolTip(f"Local Translator Build v{APP_VERSION}")
        top_bar.addWidget(self.version_badge_lbl)
        top_bar.addSpacing(6)

        self.btn_mode_nllb = QPushButton(tr("mode_nllb"), self)
        self.btn_mode_lms = QPushButton(tr("mode_lms"), self)
        self.btn_mode_compare = QPushButton(tr("mode_compare"), self)
        self._mode_btns = (self.btn_mode_nllb, self.btn_mode_lms, self.btn_mode_compare)

        for btn in self._mode_btns:
            btn.setCheckable(True)

        self.btn_mode_nllb.clicked.connect(lambda: self.set_engine_mode("nllb"))
        self.btn_mode_lms.clicked.connect(lambda: self.set_engine_mode("lmstudio"))
        self.btn_mode_compare.clicked.connect(lambda: self.set_engine_mode("compare"))

        top_bar.addWidget(self.btn_mode_nllb)
        top_bar.addWidget(self.btn_mode_lms)
        top_bar.addWidget(self.btn_mode_compare)
        top_bar.addStretch()

        self.translate_btn = QPushButton(tr("translate_btn"), self)
        self.translate_btn.setObjectName("actionBtn")
        self.translate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.translate_btn.clicked.connect(self.trigger_translation)
        top_bar.addWidget(self.translate_btn)

        self.top_vram_btn = QPushButton("🔥 VRAM", self)
        self.top_vram_btn.setMinimumHeight(32)
        self.top_vram_btn.setToolTip(tr("top_global_vram_tip"))
        self.top_vram_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.top_vram_btn.clicked.connect(self.global_free_vram_requested.emit)
        top_bar.addWidget(self.top_vram_btn)

        self.wizard_btn = QPushButton("🪄", self)
        self.wizard_btn.setObjectName("toolBtn")
        self.wizard_btn.setFixedSize(36, 32)
        self.wizard_btn.setToolTip(tr("wizard_btn_tip"))
        self.wizard_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.wizard_btn.clicked.connect(self.open_setup_wizard)
        top_bar.addWidget(self.wizard_btn)

        self.settings_btn = QPushButton("⚙", self)
        self.settings_btn.setObjectName("toolBtn")
        self.settings_btn.setFixedSize(36, 32)
        self.settings_btn.setToolTip(tr("settings_btn_tip"))
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(self.open_settings)
        top_bar.addWidget(self.settings_btn)

        # Theme Toggle Icon to the right of Settings gear!
        self.theme_btn = QPushButton("☀️" if is_dark_mode() else "🌙", self)
        self.theme_btn.setObjectName("toolBtn")
        self.theme_btn.setFixedSize(36, 32)
        self.theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_btn.clicked.connect(self.toggle_theme)
        top_bar.addWidget(self.theme_btn)

        main_layout.addLayout(top_bar)

        # 2. Missing NLLB Banner
        self.banner_frame = QFrame(self)
        banner_layout = QHBoxLayout(self.banner_frame)
        banner_layout.setContentsMargins(8, 3, 8, 3)
        banner_layout.addWidget(QLabel("⚠️", self))
        self.banner_text = QLabel(tr("banner_missing"), self)
        banner_layout.addWidget(self.banner_text)
        banner_layout.addStretch()

        self.banner_btn = QPushButton(tr("banner_download"), self)
        self.banner_btn.setStyleSheet("""
            QPushButton {
                background-color: #4f46e5; color: white; border: none;
                border-radius: 5px; padding: 5px 12px; font-size: 11px; font-weight: 600;
            }
            QPushButton:hover { background-color: #4338ca; }
        """)
        self.banner_btn.clicked.connect(self.open_downloader)
        banner_layout.addWidget(self.banner_btn)
        main_layout.addWidget(self.banner_frame)

        # 3. Language Bar
        lang_bar = QHBoxLayout()
        lang_bar.setSpacing(6)

        src_btn_layout = QHBoxLayout()
        src_btn_layout.setSpacing(3)
        self.src_btn_auto = QPushButton(tr("btn_auto"), self)
        self.src_btn_ru = QPushButton("RU", self)
        self.src_btn_en = QPushButton("EN", self)
        for b, code in ((self.src_btn_auto, "auto"), (self.src_btn_ru, "ru"), (self.src_btn_en, "en")):
            b.setObjectName("langQuickBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _, c=code: self.set_src_lang(c))
            src_btn_layout.addWidget(b)
        lang_bar.addLayout(src_btn_layout)

        self.src_combo = SearchableLanguageComboBox(is_source=True, parent=self)
        self.src_combo.currentIndexChanged.connect(self.on_src_combo_changed)
        lang_bar.addWidget(self.src_combo, 1)

        self.swap_btn = QPushButton("⇄", self)
        self.swap_btn.setObjectName("toolBtn")
        self.swap_btn.setFixedSize(36, 32)
        self.swap_btn.setToolTip(tr("swap_tip"))
        self.swap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.swap_btn.clicked.connect(self.swap_languages)
        lang_bar.addWidget(self.swap_btn)

        tgt_btn_layout = QHBoxLayout()
        tgt_btn_layout.setSpacing(3)
        self.tgt_btn_ru = QPushButton("RU", self)
        self.tgt_btn_en = QPushButton("EN", self)
        self.tgt_btn_auto = QPushButton(tr("btn_auto"), self)
        for b, code in ((self.tgt_btn_ru, "ru"), (self.tgt_btn_en, "en"), (self.tgt_btn_auto, "auto")):
            b.setObjectName("langQuickBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _, c=code: self.set_tgt_lang(c))
            tgt_btn_layout.addWidget(b)
        lang_bar.addLayout(tgt_btn_layout)

        self.tgt_combo = SearchableLanguageComboBox(is_source=False, parent=self)
        self.tgt_combo.currentIndexChanged.connect(self.on_tgt_combo_changed)
        lang_bar.addWidget(self.tgt_combo, 1)

        lang_bar.addSpacing(4)
        self.auto_trans_cb = QCheckBox(tr("translate_on_type"), self)
        self.auto_trans_cb.setChecked(False)
        lang_bar.addWidget(self.auto_trans_cb)
        main_layout.addLayout(lang_bar)

        # 4. Central Splitter
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)

        # --- Left: Source Card ---
        src_card = QFrame(self)
        src_card.setObjectName("card")
        src_layout = QVBoxLayout(src_card)
        src_layout.setContentsMargins(12, 10, 12, 10)
        src_layout.setSpacing(6)

        src_title_row = QHBoxLayout()
        src_title_row.setSpacing(8)
        self.src_title_lbl = QLabel(tr("source_title"), self)
        src_title_row.addWidget(self.src_title_lbl)

        # Explicit GUI toggle pill for automatic translation right after voice dictation!
        self.voice_autotran_btn = QPushButton("", self)
        self.voice_autotran_btn.setCheckable(True)
        self.voice_autotran_btn.setChecked(bool(config.get("stt_auto_translate", True)))
        self.voice_autotran_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.voice_autotran_btn.setToolTip(tr("voice_autotran_tip"))
        self.voice_autotran_btn.clicked.connect(self._on_toggle_voice_autotran)
        src_title_row.addWidget(self.voice_autotran_btn)

        src_title_row.addStretch()
        self.char_count_lbl = QLabel(tr("chars_words").format(chars=0, words=0), self)
        src_title_row.addWidget(self.char_count_lbl)
        src_layout.addLayout(src_title_row)

        src_tools_row = QHBoxLayout()
        src_tools_row.setSpacing(5)

        self.mic_stop_btn = QPushButton(f"⏹ {tr('mic_btn_stop')}", self)
        self.mic_stop_btn.setObjectName("micBtnRec")
        self.mic_stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mic_stop_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.mic_stop_btn.clicked.connect(lambda: self.voice_controller.stop_recording(cancel=False))
        self.mic_stop_btn.hide()
        src_tools_row.addWidget(self.mic_stop_btn)

        self.paste_btn = QPushButton(f"📋 {tr('paste_btn')}", self)
        self.paste_btn.setObjectName("toolBtn")
        self.paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.paste_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.paste_btn.clicked.connect(self.paste_source)
        src_tools_row.addWidget(self.paste_btn)

        self.ocr_btn = QPushButton(f"📷 {tr('ocr_btn')}", self)
        self.ocr_btn.setObjectName("toolBtn")
        self.ocr_btn.setToolTip(tr("ocr_btn_tip"))
        self.ocr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ocr_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.ocr_btn.clicked.connect(self.start_screen_ocr)
        src_tools_row.addWidget(self.ocr_btn)

        self.layout_btn = QPushButton(f"🔄 {tr('layout_btn')}", self)
        self.layout_btn.setObjectName("toolBtn")
        self.layout_btn.setToolTip(tr("layout_btn_tip"))
        self.layout_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.layout_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.layout_btn.clicked.connect(self.toggle_source_layout)
        src_tools_row.addWidget(self.layout_btn)

        self.src_tts_btn = QPushButton("🔊", self)
        self.src_tts_btn.setObjectName("toolBtn")
        self.src_tts_btn.setFixedWidth(34)
        self.src_tts_btn.setToolTip(tr("tts_listen_tip"))
        self.src_tts_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.src_tts_btn.clicked.connect(
            lambda: tts_service.toggle_speak(
                self.src_text.toPlainText(),
                lang_hint=self.src_combo.currentData() or "auto",
                tag="src",
            )
        )
        src_tools_row.addWidget(self.src_tts_btn)

        src_tools_row.addStretch()

        self.clear_btn = QPushButton(f"✕ {tr('clear_btn')}", self)
        self.clear_btn.setObjectName("toolBtn")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.clear_btn.clicked.connect(self.clear_source)
        src_tools_row.addWidget(self.clear_btn)
        src_layout.addLayout(src_tools_row)

        # Two Separate Voice Recording Start Buttons (Auto-stop vs Continuous Manual) + Quick Voice Gear!
        voice_launch_row = QHBoxLayout()
        voice_launch_row.setSpacing(6)

        self.btn_rec_autostop = VoiceLaunchCardButton(variant="autostop", parent=self)
        self.btn_rec_autostop.setToolTip(tr("mic_btn_tip"))
        self.btn_rec_autostop.clicked.connect(lambda: self.start_or_stop_voice_mode(auto_stop=True))
        voice_launch_row.addWidget(self.btn_rec_autostop, 1)

        self.btn_rec_manual = VoiceLaunchCardButton(variant="manual", parent=self)
        self.btn_rec_manual.setToolTip("Непрерывная запись речи без автоостановки на паузах — до нажатия «Стоп»")
        self.btn_rec_manual.clicked.connect(lambda: self.start_or_stop_voice_mode(auto_stop=False))
        voice_launch_row.addWidget(self.btn_rec_manual, 1)

        self.btn_doc_hud = QPushButton(tr("voice_to_doc_btn"), self)
        self.btn_doc_hud.setObjectName("toolBtn")
        self.btn_doc_hud.setFixedHeight(48)
        self.btn_doc_hud.setCursor(Qt.CursorShape.PointingHandCursor)
        hk_disp = pynput_to_qt(config.get("hotkey_global_dictate", "<ctrl>+<shift>+<space>"))
        self.btn_doc_hud.setToolTip(tr("voice_to_doc_tip").format(hk=hk_disp))
        self.btn_doc_hud.clicked.connect(self.global_dictate_hud_requested.emit)
        voice_launch_row.addWidget(self.btn_doc_hud)

        self.voice_cfg_btn = QPushButton("⚙", self)
        self.voice_cfg_btn.setObjectName("toolBtn")
        self.voice_cfg_btn.setFixedSize(34, 48)
        self.voice_cfg_btn.setToolTip("Настройки микрофона, громкости, GPU и словаря терминов")
        self.voice_cfg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.voice_cfg_btn.clicked.connect(lambda: self.open_settings(scroll_to_voice=True))
        voice_launch_row.addWidget(self.voice_cfg_btn)

        src_layout.addLayout(voice_launch_row)

        # Active Recording Panel — Adobe Audition Waveform + Red Playhead + VU Meter + Gain!
        self.voice_bar_frame = QFrame(self)
        self.voice_bar_frame.setObjectName("voiceBar")
        vb_layout = QHBoxLayout(self.voice_bar_frame)
        vb_layout.setContentsMargins(10, 6, 8, 6)
        vb_layout.setSpacing(10)

        vb_left = QVBoxLayout()
        vb_left.setContentsMargins(0, 0, 0, 0)
        vb_left.setSpacing(1)
        self.voice_timer_lbl = QLabel("🔴 0:00,0", self)
        self.voice_timer_lbl.setMinimumWidth(78)
        self.voice_sub_lbl = QLabel(tr("voice_recording_now"), self)
        vb_left.addWidget(self.voice_timer_lbl)
        vb_left.addWidget(self.voice_sub_lbl)
        vb_layout.addLayout(vb_left)

        self.voice_waveform = AudioWaveformWidget(bar_count=148, height=46, parent=self)
        vb_layout.addWidget(self.voice_waveform, 1)

        vb_right = QVBoxLayout()
        vb_right.setContentsMargins(0, 2, 0, 0)
        vb_right.setSpacing(2)
        self.voice_vu_meter = VuLevelMeterWidget(segments=8, parent=self)
        vb_right.addWidget(self.voice_vu_meter, 0, Qt.AlignmentFlag.AlignCenter)

        self.voice_gain_btn = QPushButton("🔊 100%", self)
        self.voice_gain_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.voice_gain_btn.setToolTip("Усиление микрофона • Крутите колесо мыши (±10%) или нажмите для настройки")
        self.voice_gain_btn.installEventFilter(self)
        self.voice_gain_btn.clicked.connect(self._show_quick_gain_popup)
        vb_right.addWidget(self.voice_gain_btn, 0, Qt.AlignmentFlag.AlignCenter)
        vb_layout.addLayout(vb_right)

        self.voice_cancel_btn = QPushButton("✕", self)
        self.voice_cancel_btn.setFixedSize(24, 24)
        self.voice_cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.voice_cancel_btn.setToolTip("Отменить запись без вставки текста")
        self.voice_cancel_btn.setStyleSheet("""
            QPushButton { background: transparent; color: #ef4444; border: none; font-size: 14px; font-weight: bold; }
            QPushButton:hover { color: #b91c1c; background-color: rgba(239, 68, 68, 0.14); border-radius: 5px; }
        """)
        self.voice_cancel_btn.clicked.connect(lambda: self.voice_controller.stop_recording(cancel=True))
        vb_layout.addWidget(self.voice_cancel_btn)
        self.voice_bar_frame.hide()
        src_layout.addWidget(self.voice_bar_frame)

        # Layout Auto-Fix Undo Banner
        self.layout_undo_frame = QFrame(self)
        self.layout_undo_frame.setObjectName("undoBar")
        lu_layout = QHBoxLayout(self.layout_undo_frame)
        lu_layout.setContentsMargins(6, 2, 6, 2)
        self.layout_undo_lbl = QLabel("", self)
        lu_layout.addWidget(self.layout_undo_lbl, 1)
        self.layout_undo_btn = QPushButton(tr("layout_undo_btn"), self)
        self.layout_undo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.layout_undo_btn.setStyleSheet("""
            QPushButton {
                background-color: #0284c7; color: white; border: none;
                border-radius: 4px; padding: 3px 10px; font-size: 11px; font-weight: 600;
            }
            QPushButton:hover { background-color: #0369a1; }
        """)
        self.layout_undo_btn.clicked.connect(self.undo_layout_autofix)
        lu_layout.addWidget(self.layout_undo_btn)
        self.layout_undo_frame.hide()
        src_layout.addWidget(self.layout_undo_frame)

        self.src_text = QTextEdit(self)
        self.src_text.setPlaceholderText(tr("source_placeholder"))
        self.src_text.textChanged.connect(self.on_source_text_changed)
        src_layout.addWidget(self.src_text, 1)

        self.splitter.addWidget(src_card)

        # --- Right: Target Area ---
        self.target_container = QWidget(self)
        self.target_layout = QVBoxLayout(self.target_container)
        self.target_layout.setContentsMargins(0, 0, 0, 0)

        # Single Mode Card
        self.single_card = QFrame(self)
        self.single_card.setObjectName("card")
        single_layout = QVBoxLayout(self.single_card)
        single_layout.setContentsMargins(12, 10, 12, 10)
        single_layout.setSpacing(8)

        single_header = QHBoxLayout()
        self.single_title_lbl = QLabel(f"{tr('mode_nllb')}:", self)
        self.single_title_lbl.setStyleSheet("font-weight: 600; font-size: 12px;")
        single_header.addWidget(self.single_title_lbl)
        single_header.addStretch()

        self.single_lat_lbl = QLabel("", self)
        self.single_lat_lbl.setStyleSheet("color: #10b981; font-weight: bold; font-size: 12px;")
        single_header.addWidget(self.single_lat_lbl)

        self.single_tts_btn = QPushButton("🔊", self)
        self.single_tts_btn.setObjectName("toolBtn")
        self.single_tts_btn.setFixedWidth(34)
        self.single_tts_btn.setToolTip(tr("tts_listen_tip"))
        self.single_tts_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.single_tts_btn.clicked.connect(
            lambda: tts_service.toggle_speak(
                self.single_text.toPlainText(),
                lang_hint=self.tgt_combo.currentData() or "auto",
                tag="single",
            )
        )
        single_header.addWidget(self.single_tts_btn)

        self.single_copy_btn = QPushButton(tr("copy_btn"), self)
        self.single_copy_btn.setObjectName("toolBtn")
        self.single_copy_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.single_copy_btn.clicked.connect(lambda: self.copy_text(self.single_text.toPlainText()))
        single_header.addWidget(self.single_copy_btn)
        single_layout.addLayout(single_header)

        self.single_text = QTextEdit(self)
        self.single_text.setReadOnly(True)
        self.single_text.setPlaceholderText(tr("single_placeholder"))
        single_layout.addWidget(self.single_text)
        self.target_layout.addWidget(self.single_card)

        # Compare Mode
        self.compare_widget = QWidget(self)
        compare_layout = QHBoxLayout(self.compare_widget)
        compare_layout.setContentsMargins(0, 0, 0, 0)
        compare_layout.setSpacing(10)

        nllb_card = QFrame(self)
        nllb_card.setObjectName("card")
        nllb_card_layout = QVBoxLayout(nllb_card)
        nllb_card_layout.setContentsMargins(10, 8, 10, 8)
        nllb_card_layout.setSpacing(6)

        nllb_h = QHBoxLayout()
        nllb_h.setSpacing(6)
        self.compare_nllb_title = QLabel("⚡ NLLB 1.3B", self)
        self.compare_nllb_title.setStyleSheet("font-weight: 600; font-size: 12px;")
        nllb_h.addWidget(self.compare_nllb_title)
        nllb_h.addStretch()
        self.compare_nllb_lat = QLabel("", self)
        self.compare_nllb_lat.setStyleSheet("color: #10b981; font-weight: bold; font-size: 11px;")
        nllb_h.addWidget(self.compare_nllb_lat)
        self.compare_nllb_tts_btn = QPushButton("🔊", self)
        self.compare_nllb_tts_btn.setObjectName("toolBtn")
        self.compare_nllb_tts_btn.setFixedWidth(32)
        self.compare_nllb_tts_btn.setToolTip(tr("tts_listen_tip"))
        self.compare_nllb_tts_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.compare_nllb_tts_btn.clicked.connect(
            lambda: tts_service.toggle_speak(
                self.compare_nllb_text.toPlainText(),
                lang_hint=self.tgt_combo.currentData() or "auto",
                tag="nllb",
            )
        )
        nllb_h.addWidget(self.compare_nllb_tts_btn)
        self.compare_nllb_copy_btn = QPushButton(tr("copy_btn"), self)
        self.compare_nllb_copy_btn.setObjectName("toolBtn")
        self.compare_nllb_copy_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.compare_nllb_copy_btn.clicked.connect(lambda: self.copy_text(self.compare_nllb_text.toPlainText()))
        nllb_h.addWidget(self.compare_nllb_copy_btn)
        nllb_card_layout.addLayout(nllb_h)

        self.compare_nllb_text = QTextEdit(self)
        self.compare_nllb_text.setReadOnly(True)
        self.compare_nllb_text.setPlaceholderText(tr("nllb_result_placeholder"))
        nllb_card_layout.addWidget(self.compare_nllb_text)
        compare_layout.addWidget(nllb_card, 1)

        lms_card = QFrame(self)
        lms_card.setObjectName("card")
        lms_card_layout = QVBoxLayout(lms_card)
        lms_card_layout.setContentsMargins(10, 8, 10, 8)
        lms_card_layout.setSpacing(6)

        lms_h = QHBoxLayout()
        lms_h.setSpacing(6)
        self.compare_lms_title = QLabel("🤖 Local LLM", self)
        self.compare_lms_title.setStyleSheet("font-weight: 600; font-size: 12px;")
        self.compare_lms_title.setMinimumWidth(60)
        lms_h.addWidget(self.compare_lms_title, 1)
        self.compare_lms_lat = QLabel("", self)
        self.compare_lms_lat.setStyleSheet("color: #0284c7; font-weight: bold; font-size: 11px;")
        lms_h.addWidget(self.compare_lms_lat)
        self.compare_lms_tts_btn = QPushButton("🔊", self)
        self.compare_lms_tts_btn.setObjectName("toolBtn")
        self.compare_lms_tts_btn.setFixedWidth(32)
        self.compare_lms_tts_btn.setToolTip(tr("tts_listen_tip"))
        self.compare_lms_tts_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.compare_lms_tts_btn.clicked.connect(
            lambda: tts_service.toggle_speak(
                self.compare_lms_text.toPlainText(),
                lang_hint=self.tgt_combo.currentData() or "auto",
                tag="lms",
            )
        )
        lms_h.addWidget(self.compare_lms_tts_btn)
        self.compare_lms_copy_btn = QPushButton(tr("copy_btn"), self)
        self.compare_lms_copy_btn.setObjectName("toolBtn")
        self.compare_lms_copy_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.compare_lms_copy_btn.clicked.connect(lambda: self.copy_text(self.compare_lms_text.toPlainText()))
        lms_h.addWidget(self.compare_lms_copy_btn)
        lms_card_layout.addLayout(lms_h)

        self.compare_lms_text = QTextEdit(self)
        self.compare_lms_text.setReadOnly(True)
        self.compare_lms_text.setPlaceholderText(tr("lms_result_placeholder"))
        lms_card_layout.addWidget(self.compare_lms_text)
        compare_layout.addWidget(lms_card, 1)

        self.target_layout.addWidget(self.compare_widget)
        self.splitter.addWidget(self.target_container)
        self.splitter.setSizes([480, 560])
        main_layout.addWidget(self.splitter, 1)

        # Status Bar
        self.statusBar = QStatusBar(self)
        self.setStatusBar(self.statusBar)
        self.status_nllb_lbl = QLabel(" NLLB: проверка... ", self)
        self.status_voice_lbl = QLabel(" 🎤 Whisper: проверка... ", self)
        self.status_lms_lbl = QLabel(" LLM: проверка... ", self)
        self.statusBar.addPermanentWidget(self.status_nllb_lbl)
        self.statusBar.addPermanentWidget(self.status_voice_lbl)
        self.statusBar.addPermanentWidget(self.status_lms_lbl)

        # Window Shortcuts
        QShortcut(QKeySequence("Ctrl+Return"), self, self.trigger_translation)
        QShortcut(QKeySequence("Ctrl+Enter"), self, self.trigger_translation)
        QShortcut(QKeySequence("Ctrl+R"), self, self.toggle_source_layout)
        QShortcut(QKeySequence("Pause"), self, self.toggle_source_layout)
        self.ocr_shortcut = QShortcut(QKeySequence(pynput_to_qt(config.get("hotkey_ocr", "<ctrl>+<shift>+s"))), self, self.start_screen_ocr)
        self.voice_shortcut = QShortcut(QKeySequence(pynput_to_qt(config.get("hotkey_voice", "<ctrl>+<shift>+m"))), self, self.toggle_voice_input)

        self.debounce_timer = QTimer(self)
        self.debounce_timer.setSingleShot(True)
        self.debounce_timer.setInterval(600)
        self.debounce_timer.timeout.connect(self.on_debounce_translate)

        init_mode = config.get("engine", "compare")
        avail_llm, _, _ = lmstudio_translator.get_offline_ready_summary()
        is_llm_online, _, _ = lmstudio_translator.check_connection()
        if init_mode == "compare" and not avail_llm and not is_llm_online:
            init_mode = "nllb"
        self.set_engine_mode(init_mode)

        self.src_combo.select_code(config.get("source_lang", "auto"), record=False)
        self.tgt_combo.select_code(config.get("target_lang", "auto"), record=False)

    def _set_lms_card_header(self, backend_name: str, model_name: str = ""):
        clean_base = model_name.replace("\\", "/").split("/")[-1].replace(".gguf", "") if model_name else ""
        full = f"🤖 {backend_name}" + (f" ({clean_base})" if clean_base else "")
        short_mod = clean_base[:18] + "…" if len(clean_base) > 19 else clean_base
        short = f"🤖 {backend_name}" + (f" ({short_mod})" if short_mod else "")
        self.compare_lms_title.setText(short)
        self.compare_lms_title.setToolTip(full)

    def maybe_show_first_run_wizard(self):
        nllb_ok = self.downloader_checker.is_model_complete()
        if not config.get("first_run_completed", False) and not nllb_ok:
            self.open_setup_wizard()

    def open_setup_wizard(self):
        dlg = SetupWizardDialog(self)
        dlg.exec()
        self.set_engine_mode(config.get("engine", "compare"))
        self.check_backends_status()

    def check_backends_status(self):
        dark = is_dark_mode()
        ok_col = "#10b981" if dark else "#059669"
        warn_col = "#f59e0b" if dark else "#d97706"
        info_col = "#38bdf8" if dark else "#0284c7"
        muted_col = get_palette(dark)["text_muted"]

        self.downloader_checker = ModelDownloader()
        if self.downloader_checker.is_model_complete():
            self.banner_frame.hide()
            dev_str = f"CUDA ({self._gpu_name})" if nllb_translator.check_cuda_available() else "CPU"
            self.status_nllb_lbl.setText(tr("status_nllb_ready").format(dev=dev_str))
            self.status_nllb_lbl.setStyleSheet(f"color: {ok_col}; font-weight: 600;")
        else:
            self.banner_frame.show()
            self.status_nllb_lbl.setText(tr("status_nllb_missing"))
            self.status_nllb_lbl.setStyleSheet(f"color: {warn_col}; font-weight: 600;")

        tier = config.get("stt_model_size", "turbo")
        if is_whisper_model_complete(tier):
            dev_badge, dev_reason = speech_engine.get_expected_device_badge()
            eng_lbl = "Parakeet 0.6B" if tier == "parakeet_v3" else f"Whisper ({tier})"
            self.status_voice_lbl.setText(f" 🎤 {eng_lbl}: готов [{dev_badge}] ")
            self.status_voice_lbl.setToolTip(dev_reason)
            self.status_voice_lbl.setStyleSheet(f"color: {ok_col}; font-weight: 600;")
        else:
            self.status_voice_lbl.setText(" 🎤 Голос: скачайте в 1 клик ")
            self.status_voice_lbl.setToolTip("")
            self.status_voice_lbl.setStyleSheet(f"color: {muted_col};")

        is_on, model, _ = lmstudio_translator.check_connection()
        if is_on:
            b_name = "Ollama" if ":11434" in lmstudio_translator.base_url else "LM Studio"
            clean_m = model.replace("\\", "/").split("/")[-1].replace(".gguf", "")
            self.status_lms_lbl.setText(f" ✓ {b_name}: {clean_m} ")
            self.status_lms_lbl.setStyleSheet(f"color: {ok_col}; font-weight: 600;")
            self._set_lms_card_header(b_name, model)
        else:
            avail, b_lbl, m_lbl = lmstudio_translator.get_offline_ready_summary()
            if avail and config.get("auto_start_local_server", True):
                self.status_lms_lbl.setText(f" 💤 {b_lbl}: авто ({m_lbl}) ")
                self.status_lms_lbl.setStyleSheet(f"color: {info_col}; font-weight: 600;")
                self._set_lms_card_header(b_lbl, m_lbl)
            else:
                self.status_lms_lbl.setText(f" {tr('status_lms_offline')} ")
                self.status_lms_lbl.setStyleSheet(f"color: {muted_col};")
                self._set_lms_card_header("LM Studio")

    def retranslate_ui(self):
        self.setWindowTitle(format_app_window_title())
        self.btn_mode_nllb.setText(tr("mode_nllb"))
        self.btn_mode_lms.setText(tr("mode_lms"))
        self.btn_mode_compare.setText(tr("mode_compare"))
        self.wizard_btn.setToolTip(tr("wizard_btn_tip"))
        self.settings_btn.setToolTip(tr("settings_btn_tip"))
        self.theme_btn.setToolTip(tr("theme_light_tip") if is_dark_mode() else tr("theme_dark_tip"))
        if hasattr(self, "top_vram_btn"):
            self.top_vram_btn.setToolTip(tr("top_global_vram_tip"))
        self.translate_btn.setText(tr("translate_btn"))

        self.banner_text.setText(tr("banner_missing"))
        self.banner_btn.setText(tr("banner_download"))

        self.src_btn_auto.setText(tr("btn_auto"))
        self.tgt_btn_auto.setText(tr("btn_auto"))
        self.swap_btn.setToolTip(tr("swap_tip"))
        self.auto_trans_cb.setText(tr("translate_on_type"))

        self.src_combo.retranslate()
        self.tgt_combo.retranslate()

        self.src_title_lbl.setText(tr("source_title"))
        self.mic_stop_btn.setText(f"⏹ {tr('mic_btn_stop')}")
        self.btn_rec_autostop.retranslate()
        self.btn_rec_manual.retranslate()
        if hasattr(self, "btn_doc_hud"):
            self.btn_doc_hud.setText(tr("voice_to_doc_btn"))
            hk_disp = pynput_to_qt(config.get("hotkey_global_dictate", "<ctrl>+<shift>+<space>"))
            self.btn_doc_hud.setToolTip(tr("voice_to_doc_tip").format(hk=hk_disp))
        self._style_voice_autotran_pill()
        self.voice_autotran_btn.setToolTip(tr("voice_autotran_tip"))
        self.paste_btn.setText(f"📋 {tr('paste_btn')}")
        self.ocr_btn.setText(f"📷 {tr('ocr_btn')}")
        self.ocr_btn.setToolTip(tr("ocr_btn_tip"))
        self.layout_btn.setText(f"🔄 {tr('layout_btn')}")
        self.layout_btn.setToolTip(tr("layout_btn_tip"))
        self.clear_btn.setText(f"✕ {tr('clear_btn')}")
        self.layout_undo_btn.setText(tr("layout_undo_btn"))
        self.src_text.setPlaceholderText(tr("source_placeholder"))

        mode = config.get("engine", "compare")
        self.single_title_lbl.setText(f"{tr('mode_lms')}:" if mode == "lmstudio" else f"{tr('mode_nllb')}:")
        self.single_copy_btn.setText(tr("copy_btn"))
        self.single_text.setPlaceholderText(tr("single_placeholder"))

        self.compare_nllb_title.setText("⚡ NLLB 1.3B")
        self.compare_nllb_copy_btn.setText(tr("copy_btn"))
        self.compare_nllb_text.setPlaceholderText(tr("nllb_result_placeholder"))
        self.compare_lms_copy_btn.setText(tr("copy_btn"))
        self.compare_lms_text.setPlaceholderText(tr("lms_result_placeholder"))

        self.update_char_count()
        self.check_backends_status()
        self.ui_language_changed.emit()

    def set_engine_mode(self, mode: str):
        config.set("engine", mode)
        self.btn_mode_nllb.setChecked(mode == "nllb")
        self.btn_mode_lms.setChecked(mode == "lmstudio")
        self.btn_mode_compare.setChecked(mode == "compare")

        if mode == "compare":
            self.single_card.hide()
            self.compare_widget.show()
        else:
            self.compare_widget.hide()
            self.single_card.show()
            self.single_title_lbl.setText(f"{tr('mode_nllb')}:" if mode == "nllb" else f"{tr('mode_lms')}:")

    def swap_languages(self):
        s_code = self.src_combo.currentData() or "auto"
        t_code = self.tgt_combo.currentData() or "auto"
        self.src_combo.select_code(t_code)
        self.tgt_combo.select_code(s_code)
        config.set("source_lang", t_code)
        config.set("target_lang", s_code)
        self.update_lang_buttons_ui()
        if self.src_text.toPlainText().strip():
            self.trigger_translation()

    def set_src_lang(self, code: str):
        self.src_combo.select_code(code)
        config.set("source_lang", code)
        self.update_lang_buttons_ui()
        if self.src_text.toPlainText().strip():
            self.trigger_translation()

    def set_tgt_lang(self, code: str):
        self.tgt_combo.select_code(code)
        config.set("target_lang", code)
        self.update_lang_buttons_ui()
        if self.src_text.toPlainText().strip():
            self.trigger_translation()

    def on_src_combo_changed(self):
        code = self.src_combo.currentData() or "auto"
        self.src_combo.record_recent(code)
        config.set("source_lang", code)
        self.update_lang_buttons_ui()
        if self.src_text.toPlainText().strip():
            self.trigger_translation()

    def on_tgt_combo_changed(self):
        code = self.tgt_combo.currentData() or "auto"
        self.tgt_combo.record_recent(code)
        config.set("target_lang", code)
        self.update_lang_buttons_ui()
        if self.src_text.toPlainText().strip():
            self.trigger_translation()

    def update_lang_buttons_ui(self):
        src = self.src_combo.currentData() or "auto"
        tgt = self.tgt_combo.currentData() or "auto"
        self._style_quick_btn(self.src_btn_auto, src == "auto")
        self._style_quick_btn(self.src_btn_ru, src == "ru")
        self._style_quick_btn(self.src_btn_en, src == "en")
        self._style_quick_btn(self.tgt_btn_ru, tgt == "ru")
        self._style_quick_btn(self.tgt_btn_en, tgt == "en")
        self._style_quick_btn(self.tgt_btn_auto, tgt == "auto")

    def _style_quick_btn(self, btn: QPushButton, is_active: bool):
        p = get_palette(is_dark_mode())
        if is_active:
            btn.setStyleSheet(f"""
                QPushButton#langQuickBtn {{
                    background-color: {p['quick_active_bg']};
                    color: {p['quick_active_text']};
                    border: 1px solid #3b82f6;
                    border-radius: 6px;
                    padding: 5px 12px;
                    font-size: 12px;
                    font-weight: bold;
                }}
            """)
        else:
            btn.setStyleSheet(f"""
                QPushButton#langQuickBtn {{
                    background-color: {p['quick_idle_bg']};
                    color: {p['quick_idle_text']};
                    border: 1px solid {p['quick_idle_border']};
                    border-radius: 6px;
                    padding: 5px 12px;
                    font-size: 12px;
                    font-weight: 600;
                }}
                QPushButton#langQuickBtn:hover {{
                    background-color: {p['tool_hover']};
                    color: {p['text_main']};
                    border-color: #3b82f6;
                }}
            """)

    # --- Microphone / Smartphone Voice Input ---

    def _prompt_download_voice_model(self, current_tier: str) -> Optional[str]:
        dark = is_dark_mode()
        p = get_palette(dark)
        dlg = QDialog(self)
        dlg.setWindowTitle("Голосовой ввод с микрофона")
        dlg.setFixedSize(490, 250)
        dlg.setStyleSheet(get_dialog_qss(dark))
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        hdr = QLabel("🎤 Установка локальной модели распознавания речи", dlg)
        hdr.setStyleSheet(f"font-size: 14px; font-weight: bold; color: {p['text_main']};")
        lay.addWidget(hdr)

        desc = QLabel(
            "Для голосового ввода требуется один раз скачать офлайн ИИ-модель Whisper.\n"
            "Модель работает локально на вашей видеокарте/процессоре без отправки звука в облако:",
            dlg,
        )
        desc.setWordWrap(True)
        lay.addWidget(desc)

        combo = make_compact_combo(QComboBox(dlg))
        combo.setMinimumHeight(34)
        combo.addItem("⭐ Whisper Large-v3 Turbo (~809 МБ • Максимальная точность и скорость)", "turbo")
        combo.addItem("🚀 NVIDIA Parakeet TDT 0.6B (~630 МБ • Быстрый резервный ONNX для CPU)", "parakeet_v3")
        combo.addItem("⚡ Whisper Small (~465 МБ • Оптимальный баланс)", "small")
        combo.addItem("🪶 Whisper Base (~145 МБ • Лёгкая модель для слабых ПК)", "base")
        idx = combo.findData(current_tier)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        lay.addWidget(combo)

        lay.addStretch()

        btns = QHBoxLayout()
        btns.addStretch()
        no_btn = QPushButton("Отмена", dlg)
        no_btn.setObjectName("secBtn")
        no_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        no_btn.clicked.connect(dlg.reject)
        btns.addWidget(no_btn)

        yes_btn = QPushButton("⬇ Скачать сейчас", dlg)
        yes_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        yes_btn.setDefault(True)
        yes_btn.clicked.connect(dlg.accept)
        btns.addWidget(yes_btn)
        lay.addLayout(btns)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            chosen = combo.currentData() or "turbo"
            config.set("stt_model_size", chosen)
            return chosen
        return None

    def _on_toggle_voice_autotran(self, checked: bool):
        config.set("stt_auto_translate", bool(checked))
        self._style_voice_autotran_pill()

    def _style_voice_autotran_pill(self):
        if not hasattr(self, "voice_autotran_btn"):
            return
        dark = is_dark_mode()
        p = get_palette(dark)
        on = bool(config.get("stt_auto_translate", True))
        self.voice_autotran_btn.blockSignals(True)
        self.voice_autotran_btn.setChecked(on)
        self.voice_autotran_btn.blockSignals(False)

        state_word = ("ВКЛ" if on else "ВЫКЛ") if config.get("ui_language", "ru") == "ru" else ("ON" if on else "OFF")
        prefix = "✓ " if on else ""
        self.voice_autotran_btn.setText(f"{prefix}{tr('voice_autotran_pill')}: {state_word}")

        if on:
            bg = "#064e3b" if dark else "#dcfce7"
            fg = "#6ee7b7" if dark else "#166534"
            bdr = "#10b981" if dark else "#22c55e"
        else:
            bg = p["tool_bg"]
            fg = p["text_muted"]
            bdr = p["tool_border"]

        self.voice_autotran_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {bg}; color: {fg}; border: 1px solid {bdr};
                border-radius: 6px; padding: 2px 9px; font-size: 11px; font-weight: 700;
            }}
            QPushButton:hover {{ border-color: #3b82f6; }}
        """)

    def _on_tts_state_changed(self, is_playing: bool, active_tag: str):
        mapping = (
            ("src", getattr(self, "src_tts_btn", None)),
            ("single", getattr(self, "single_tts_btn", None)),
            ("nllb", getattr(self, "compare_nllb_tts_btn", None)),
            ("lms", getattr(self, "compare_lms_tts_btn", None)),
        )
        for tag, btn in mapping:
            if btn is not None:
                active = is_playing and active_tag == tag
                btn.setText("⏹" if active else "🔊")
                btn.setToolTip(tr("tts_stop_tip") if active else tr("tts_listen_tip"))

    def eventFilter(self, obj, event):
        if hasattr(self, "voice_gain_btn") and obj == self.voice_gain_btn and event.type() == QEvent.Type.Wheel:
            delta = event.angleDelta().y()
            cur_pct = int(round(float(config.get("stt_mic_gain", 1.0) or 1.0) * 100))
            step = 10 if delta > 0 else -10
            new_pct = max(50, min(300, cur_pct + step))
            config.set("stt_mic_gain", round(new_pct / 100.0, 2))
            self.voice_gain_btn.setText(f"🔊 {new_pct}%")
            return True
        return super().eventFilter(obj, event)

    def _show_quick_gain_popup(self):
        dark = is_dark_mode()
        p = get_palette(dark)
        pop = QDialog(self, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        pop.setStyleSheet(get_dialog_qss(dark) + f"""
            QDialog {{
                background-color: {p['card_bg']};
                border: 1px solid #3b82f6;
                border-radius: 8px;
            }}
        """)
        lay = QVBoxLayout(pop)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        cur_pct = int(round(float(config.get("stt_mic_gain", 1.0) or 1.0) * 100))
        lbl = QLabel(f"🔊 {tr('settings_voice_gain')} {cur_pct}%", pop)
        lbl.setStyleSheet(f"font-weight: bold; color: {p['text_main']};")
        lay.addWidget(lbl)

        sld = QSlider(Qt.Orientation.Horizontal, pop)
        sld.setRange(50, 300)
        sld.setSingleStep(10)
        sld.setMinimumWidth(200)
        sld.setValue(max(50, min(300, cur_pct)))

        def _upd(val: int):
            lbl.setText(f"🔊 {tr('settings_voice_gain')} {val}%")
            config.set("stt_mic_gain", round(val / 100.0, 2))
            self.voice_gain_btn.setText(f"🔊 {val}%")

        sld.valueChanged.connect(_upd)
        lay.addWidget(sld)

        agc_cb = QCheckBox(tr("settings_voice_agc"), pop)
        agc_cb.setChecked(bool(config.get("stt_agc", True)))
        agc_cb.toggled.connect(lambda v: config.set("stt_agc", bool(v)))
        lay.addWidget(agc_cb)

        pop.adjustSize()
        pos = self.voice_gain_btn.mapToGlobal(self.voice_gain_btn.rect().bottomRight())
        pop.move(pos.x() - pop.width(), pos.y() + 4)
        pop.exec()

    def toggle_voice_input(self):
        """Toggle voice recording using user's default mode preference (for Ctrl+Shift+M hotkey)."""
        default_auto = bool(config.get("stt_auto_stop_silence", True))
        self.start_or_stop_voice_mode(auto_stop=default_auto)

    def start_or_stop_voice_mode(self, auto_stop: bool = True):
        if self.voice_controller.is_recording:
            self.voice_controller.stop_recording(cancel=False)
            return

        tts_service.stop()
        tier = config.get("stt_model_size", "turbo")
        if not is_whisper_model_complete(tier):
            chosen_tier = self._prompt_download_voice_model(tier)
            if not chosen_tier:
                return
            tier = chosen_tier
            if not is_whisper_model_complete(tier):
                dlg = DownloadDialog(self, kind="whisper", whisper_size=tier)
                if not dlg.start():
                    return
            self.check_backends_status()

        # Preserve exact cursor position, empty lines (\n\n), and surrounding formatting without .strip()!
        full_doc = self.src_text.toPlainText()
        cur = self.src_text.textCursor()
        sel_start = min(cur.position(), cur.anchor())
        sel_end = max(cur.position(), cur.anchor())
        self._voice_before_cursor = full_doc[:sel_start]
        self._voice_after_cursor = full_doc[sel_end:]
        self._voice_orig_cursor_pos = sel_start
        self.layout_undo_frame.hide()

        src_lang = self.src_combo.currentData() or "auto"
        self.voice_controller.start_recording(src_lang=src_lang, auto_stop=auto_stop)

    def _compose_voice_at_cursor(self, dictated: str, apply_commands: bool = False) -> tuple:
        """
        Insert dictated speech strictly at the user's cursor position without stripping
        any manual newlines (\n\n) or altering document formatting.
        Returns (new_full_text, new_cursor_position).
        """
        raw = (dictated or "").strip()
        before = self._voice_before_cursor
        after = self._voice_after_cursor
        if not raw:
            return (before + after, self._voice_orig_cursor_pos)

        if apply_commands and config.get("voice_commands_enabled", True):
            tokens = parse_voice_commands(raw, enabled=True)
            clean = render_tokens_for_plain_editor(tokens)
        else:
            clean = raw

        if not clean:
            return (before + after, self._voice_orig_cursor_pos)

        if clean.startswith("\n") or not before or before[-1].isspace() or before[-1] in "([«\"'“„":
            left_sep = ""
        else:
            left_sep = " "

        if clean.endswith(("\n", " ")) or not after or after[0].isspace() or after[0] in ".,!?;:)]»\"'”":
            right_sep = ""
        else:
            right_sep = " "

        head = before + left_sep + clean
        return (head + right_sep + after, len(head))

    def _apply_src_text_and_cursor(self, full_text: str, cursor_pos: int):
        self.src_text.blockSignals(True)
        self.src_text.setPlainText(full_text)
        c = self.src_text.textCursor()
        c.setPosition(max(0, min(len(full_text), cursor_pos)))
        self.src_text.setTextCursor(c)
        self.src_text.ensureCursorVisible()
        self.src_text.blockSignals(False)
        self.update_char_count()

    def _on_voice_started(self, is_auto_stop: bool = True):
        self.mic_stop_btn.show()
        self.btn_rec_autostop.set_recording_active(is_auto_stop)
        self.btn_rec_manual.set_recording_active(not is_auto_stop)
        self.voice_waveform.reset()
        self.voice_vu_meter.reset()
        gain_pct = int(round(float(config.get("stt_mic_gain", 1.0) or 1.0) * 100))
        self.voice_gain_btn.setText(f"🔊 {gain_pct}%")
        self.voice_timer_lbl.setText("🔴 0:00,0")
        self.voice_sub_lbl.setText(tr("voice_recording_now") if is_auto_stop else tr("voice_recording_manual"))
        self.voice_sub_lbl.setStyleSheet(
            f"color: {'#dc2626' if is_auto_stop else '#7c3aed'}; font-size: 10px; font-weight: 600; border: none; background: transparent;"
        )
        self.voice_bar_frame.show()

    def _on_voice_level(self, level: float, elapsed: float, speech_detected: bool):
        mins = int(elapsed) // 60
        secs = int(elapsed) % 60
        tenths = int((elapsed - int(elapsed)) * 10)
        self.voice_timer_lbl.setText(f"🔴 {mins}:{secs:02d},{tenths}")
        self.voice_vu_meter.set_level(level)

    def _on_voice_waveform(self, peaks: list, speech_detected: bool):
        self.voice_waveform.push_samples(peaks, speech_detected)

    def _on_voice_partial(self, partial_text: str):
        if not self.voice_controller.is_recording:
            return
        full_text, cur_pos = self._compose_voice_at_cursor(partial_text)
        self._apply_src_text_and_cursor(full_text, cur_pos)

    def _on_voice_transcribing_final(self):
        self._reset_mic_button_style()
        self.voice_sub_lbl.setText("⏳ Распознаю...")
        self.voice_sub_lbl.setStyleSheet("color: #0284c7; font-size: 10px; font-weight: 700; border: none; background: transparent;")

    def _on_voice_final(self, final_text: str, latency_ms: float, detected_lang: str):
        self.voice_bar_frame.hide()
        self._reset_mic_button_style()
        self.check_backends_status()

        if not final_text.strip():
            self._apply_src_text_and_cursor(
                self._voice_before_cursor + self._voice_after_cursor,
                self._voice_orig_cursor_pos,
            )
            self.statusBar.showMessage(f"🎤 {tr('mic_no_speech')}", 3000)
            return

        full_text, cur_pos = self._compose_voice_at_cursor(final_text, apply_commands=True)
        self._apply_src_text_and_cursor(full_text, cur_pos)

        lang_tag = f" [{detected_lang.upper()}]" if detected_lang else ""
        self.statusBar.showMessage(f"🎤 Распознано{lang_tag} за {latency_ms:.0f} ms ({speech_engine.device.upper()})", 4500)

        if config.get("stt_auto_translate", True):
            self._suppress_layout_autofix_once = True
            self.trigger_translation()

    def _on_voice_error(self, err_msg: str):
        self.voice_bar_frame.hide()
        self._reset_mic_button_style()
        QMessageBox.warning(self, "Голосовой ввод", err_msg)

    def _on_voice_cancelled(self):
        self.voice_bar_frame.hide()
        self._reset_mic_button_style()
        self._apply_src_text_and_cursor(
            self._voice_before_cursor + self._voice_after_cursor,
            self._voice_orig_cursor_pos,
        )

    def _reset_mic_button_style(self):
        self.mic_stop_btn.hide()
        self.btn_rec_autostop.set_recording_active(False)
        self.btn_rec_manual.set_recording_active(False)

    # --- Source Text & Layout Actions ---

    def paste_source(self):
        cb = QApplication.clipboard()
        mime = cb.mimeData()
        if mime and mime.hasImage():
            pix = cb.pixmap()
            if not pix.isNull():
                self.on_snippet_captured(pix)
                return
        text = get_clipboard_text()
        if text:
            self.layout_undo_frame.hide()
            self._last_pre_layout_text = None
            self.src_text.setPlainText(text)

    def undo_layout_autofix(self):
        if self._last_pre_layout_text is not None:
            orig = self._last_pre_layout_text
            self._last_pre_layout_text = None
            self.layout_undo_frame.hide()
            self._suppress_layout_autofix_once = True
            self.src_text.blockSignals(True)
            self.src_text.setPlainText(orig)
            self.src_text.blockSignals(False)
            self.update_char_count()
            self.trigger_translation()

    def toggle_source_layout(self):
        from app.layout_converter import toggle_layout
        self.layout_undo_frame.hide()
        cursor = self.src_text.textCursor()
        if cursor.hasSelection():
            cursor.insertText(toggle_layout(cursor.selectedText()))
        else:
            text = self.src_text.toPlainText()
            if text:
                self.src_text.setPlainText(toggle_layout(text))
                c = self.src_text.textCursor()
                c.movePosition(c.MoveOperation.End)
                self.src_text.setTextCursor(c)
        if self.auto_trans_cb.isChecked() and self.src_text.toPlainText().strip():
            self._suppress_layout_autofix_once = True
            self.trigger_translation()

    def clear_source(self):
        if self.voice_controller.is_recording:
            self.voice_controller.stop_recording(cancel=True)
        self.layout_undo_frame.hide()
        self._last_pre_layout_text = None
        self.src_text.clear()
        self.single_text.clear()
        self.compare_nllb_text.clear()
        self.compare_lms_text.clear()
        self.single_lat_lbl.setText("")
        self.compare_nllb_lat.setText("")
        self.compare_lms_lat.setText("")
        self.current_req_id += 1

    def copy_text(self, text: str):
        if text:
            set_clipboard_text(text)
            self.statusBar.showMessage(tr("copied_tip"), 2500)

    def update_char_count(self):
        text = self.src_text.toPlainText()
        self.char_count_lbl.setText(tr("chars_words").format(chars=len(text), words=len(text.split())))

    def on_source_text_changed(self):
        self.update_char_count()
        self.layout_undo_frame.hide()
        if self.auto_trans_cb.isChecked() and len(self.src_text.toPlainText()) > 1:
            self.debounce_timer.start()

    def on_debounce_translate(self):
        if self.src_text.toPlainText().strip():
            self.trigger_translation()

    def trigger_translation(self):
        if not self.translate_btn.isEnabled():
            return
        text = self.src_text.toPlainText().strip()
        if not text:
            return

        src = self.src_combo.currentData() or "auto"
        tgt = self.tgt_combo.currentData() or "auto"

        suppress_layout = self._suppress_layout_autofix_once
        self._suppress_layout_autofix_once = False

        if not suppress_layout and config.get("fix_layout_on_translate", True):
            from app.layout_converter import is_probably_wrong_layout
            is_wrong, fixed, _ = is_probably_wrong_layout(text, src, tgt)
            if is_wrong and fixed and fixed != text:
                self._last_pre_layout_text = text
                short_orig = text[:38] + ("…" if len(text) > 38 else "")
                self.layout_undo_lbl.setText(f"🔄 {tr('layout_fixed_notice').format(orig=short_orig)}")
                self.layout_undo_frame.show()
                self.src_text.blockSignals(True)
                self.src_text.setPlainText(fixed)
                self.src_text.blockSignals(False)
                self.update_char_count()
                text = fixed

        mode = config.get("engine", "compare")
        self.current_req_id += 1
        req_id = self.current_req_id
        self.translate_btn.setEnabled(False)

        if mode == "compare":
            self.compare_nllb_text.setPlainText(tr("translating_nllb"))
            self.compare_lms_text.setPlainText(tr("translating_lms"))
            self.compare_nllb_lat.setText("")
            self.compare_lms_lat.setText("")
            self.active_workers_count = 2

            self.nllb_worker = NllbWorker(req_id, text, src, tgt)
            self.nllb_worker.finished.connect(self.on_nllb_finished)
            self.nllb_worker.start()

            self.lms_worker = LmsWorker(req_id, text, src, tgt)
            self.lms_worker.finished.connect(self.on_lms_finished)
            self.lms_worker.start()

        elif mode == "nllb":
            self.single_text.setPlainText(tr("translating_nllb"))
            self.single_lat_lbl.setText("")
            self.active_workers_count = 1

            self.nllb_worker = NllbWorker(req_id, text, src, tgt)
            self.nllb_worker.finished.connect(self.on_single_nllb_finished)
            self.nllb_worker.start()

        elif mode == "lmstudio":
            self.single_text.setPlainText(tr("translating_lms"))
            self.single_lat_lbl.setText("")
            self.active_workers_count = 1

            self.lms_worker = LmsWorker(req_id, text, src, tgt)
            self.lms_worker.finished.connect(self.on_single_lms_finished)
            self.lms_worker.start()

    def _poll_vram_async(self, force_fresh: bool = False):
        if self._vram_poll_busy:
            return
        if not force_fresh and (not self.isVisible() or self.isMinimized()):
            return
        self._vram_poll_busy = True

        import threading
        def _worker():
            try:
                from app.local_models import get_gpu_vram_stats_mb
                st = get_gpu_vram_stats_mb(max_age_sec=0.0 if force_fresh else 2.5)
                if st and st[2] > 0:
                    self._vram_stats_ready.emit(st[0], st[1], st[2])
            finally:
                self._vram_poll_busy = False

        threading.Thread(target=_worker, daemon=True, name="VramBadgePoll").start()

    def _on_vram_stats_updated(self, used_mb: int, free_mb: int, total_mb: int):
        self._vram_stats = (used_mb, free_mb, total_mb)
        self._style_top_vram_btn()

    def _style_top_vram_btn(self):
        if not hasattr(self, "top_vram_btn"):
            return
        dark = is_dark_mode()
        p = get_palette(dark)
        if not self._vram_stats or self._vram_stats[2] <= 0:
            self.top_vram_btn.setText("🔥 VRAM 🧹")
            bg = p["tool_bg"]
            fg = p["text_sub"]
            bdr = p["card_border"]
        else:
            used_mb, free_mb, total_mb = self._vram_stats
            pct = int(round((used_mb / max(total_mb, 1)) * 100))
            u_gb = used_mb / 1024.0
            t_gb = total_mb / 1024.0
            if pct >= 85:
                self.top_vram_btn.setText(f"🔥 VRAM {u_gb:.1f}/{t_gb:.0f} ГБ 🧹")
                bg = "#450a0a" if dark else "#fef2f2"
                fg = "#fca5a5" if dark else "#b91c1c"
                bdr = "#ef4444"
            elif pct >= 70:
                self.top_vram_btn.setText(f"⚠️ VRAM {u_gb:.1f}/{t_gb:.0f} ГБ 🧹")
                bg = "#451a03" if dark else "#fffbeb"
                fg = "#fcd34d" if dark else "#b45309"
                bdr = "#d97706"
            else:
                self.top_vram_btn.setText(f"📊 VRAM {u_gb:.1f}/{t_gb:.0f} ГБ 🧹")
                bg = p["tool_bg"]
                fg = "#6ee7b7" if dark else "#047857"
                bdr = "#10b981" if dark else "#34d399"
            self.top_vram_btn.setToolTip(
                f"Видеопамять GPU: занято {u_gb:.2f} из {t_gb:.1f} ГБ ({pct}%, свободно {free_mb / 1024.0:.2f} ГБ)\n"
                f"{tr('top_global_vram_tip')}"
            )

        self.top_vram_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {bg}; color: {fg}; border: 1px solid {bdr};
                border-radius: 6px; padding: 4px 9px; font-size: 11px; font-weight: 700;
            }}
            QPushButton:hover {{
                background-color: #dc2626; color: #ffffff; border: 1px solid #ef4444;
            }}
        """)

    def on_vram_cleaned_feedback(self, msg: str):
        self._last_vram_clean_msg = msg
        self.statusBar.showMessage(msg, 7000)
        self._poll_vram_async(force_fresh=True)

    def _decrement_active_workers(self):
        self.active_workers_count -= 1
        if self.active_workers_count <= 0:
            self.translate_btn.setEnabled(True)
            self.check_backends_status()
            self._poll_vram_async(force_fresh=True)

    def on_nllb_finished(self, req_id: int, res: str, lat: float, err: str):
        if req_id != self.current_req_id:
            return
        if err:
            if "model.bin" in err:
                self.compare_nllb_text.setPlainText(
                    f"❌ Ошибка NLLB: файлы модели не найдены.\n\n"
                    f"💡 Нажмите кнопку «🪄» вверху или кнопку «{tr('banner_download')}», "
                    f"чтобы скачать офлайн-переводчик в 1 клик или указать папку на другом диске."
                )
            else:
                self.compare_nllb_text.setPlainText(f"❌ Ошибка NLLB:\n{err}")
            self.compare_nllb_lat.setText("")
        else:
            self.compare_nllb_text.setPlainText(res)
            self.compare_nllb_lat.setText(f"⚡ {lat:.0f} ms" if lat > 0 else "⚡ Кэш")
        self._decrement_active_workers()

    def on_lms_finished(self, req_id: int, res: str, lat: float, model: str, err: str):
        if req_id != self.current_req_id:
            return
        if err:
            self.compare_lms_text.setPlainText(f"❌ Ошибка локальной LLM:\n{err}")
            self.compare_lms_lat.setText("")
        else:
            self.compare_lms_text.setPlainText(res)
            self.compare_lms_lat.setText(f"⚡ {lat:.0f} ms" if lat > 0 else "⚡ Кэш")
            b_name = "Ollama" if ":11434" in lmstudio_translator.base_url else "LM Studio"
            self._set_lms_card_header(b_name, model)
        self._decrement_active_workers()

    def on_single_nllb_finished(self, req_id: int, res: str, lat: float, err: str):
        if req_id != self.current_req_id:
            return
        if err:
            self.single_text.setPlainText(f"❌ Ошибка NLLB:\n{err}")
            self.single_lat_lbl.setText("")
        else:
            self.single_text.setPlainText(res)
            self.single_lat_lbl.setText(f"⚡ {lat:.0f} ms" if lat > 0 else "⚡ Кэш")
        self._decrement_active_workers()

    def on_single_lms_finished(self, req_id: int, res: str, lat: float, model: str, err: str):
        if req_id != self.current_req_id:
            return
        if err:
            self.single_text.setPlainText(f"❌ Ошибка локальной LLM:\n{err}")
            self.single_lat_lbl.setText("")
        else:
            self.single_text.setPlainText(res)
            self.single_lat_lbl.setText(f"⚡ {lat:.0f} ms" if lat > 0 else "⚡ Кэш")
        self._decrement_active_workers()

    def set_source_text(self, text: str):
        self.layout_undo_frame.hide()
        self.src_text.setPlainText(text)
        self.trigger_translation()

    def open_downloader(self):
        dlg = DownloadDialog(self, kind="nllb")
        dlg.start()
        self.check_backends_status()

    def open_settings(self, scroll_to_voice: bool = False, initial_tab: Optional[str] = None):
        dlg = SettingsDialog(self, scroll_to_voice=bool(scroll_to_voice), initial_tab=initial_tab)
        dlg.free_vram_clicked.connect(self.free_vram_requested.emit)
        dlg.global_free_vram_clicked.connect(self.global_free_vram_requested.emit)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._style_voice_autotran_pill()
            self.btn_rec_autostop.retranslate()
            self.btn_rec_manual.retranslate()
            if hasattr(self, "btn_doc_hud"):
                hk_disp = pynput_to_qt(config.get("hotkey_global_dictate", "<ctrl>+<shift>+<space>"))
                self.btn_doc_hud.setToolTip(tr("voice_to_doc_tip").format(hk=hk_disp))
            self.check_backends_status()
            self.hotkeys_changed.emit()
            if hasattr(self, "ocr_shortcut") and self.ocr_shortcut:
                self.ocr_shortcut.setKey(QKeySequence(pynput_to_qt(config.get("hotkey_ocr", "<ctrl>+<shift>+s"))))
            if hasattr(self, "voice_shortcut") and self.voice_shortcut:
                self.voice_shortcut.setKey(QKeySequence(pynput_to_qt(config.get("hotkey_voice", "<ctrl>+<shift>+m"))))

    # --- OCR / Snippet Capture ---

    def start_screen_ocr(self):
        if self.snipper is not None:
            try:
                self.snipper.close()
            except Exception:
                pass
            self.snipper = None

        if self.isVisible():
            self.hide()
            QTimer.singleShot(160, self._launch_snipper)
        else:
            self._launch_snipper()

    def _launch_snipper(self):
        self.snipper = ScreenSnipper()
        self.snipper.snippet_captured.connect(self.on_snippet_captured)
        self.snipper.cancelled.connect(self.on_snipper_cancelled)
        self.snipper.show()
        self.snipper.activateWindow()

    def on_snipper_cancelled(self):
        self.snipper = None
        self.show()
        self.activateWindow()
        self.raise_()

    def on_snippet_captured(self, pixmap):
        self.snipper = None
        self.show()
        self.activateWindow()
        self.raise_()

        b64 = pixmap_to_base64(pixmap)
        if not b64:
            return

        self.current_req_id += 1
        req_id = self.current_req_id
        self.layout_undo_frame.hide()
        self.src_text.setPlainText(f"⏳ {tr('ocr_recognizing')}")
        self.translate_btn.setEnabled(False)

        self.ocr_worker = OcrWorker(req_id, b64)
        self.ocr_worker.finished.connect(self.on_ocr_finished)
        self.ocr_worker.start()

    def on_ocr_finished(self, req_id: int, res: str, lat: float, model: str, err: str):
        if req_id != self.current_req_id:
            return
        self.translate_btn.setEnabled(True)

        if err:
            self.src_text.setPlainText(f"❌ OCR: {err}\n\n💡 {tr('ocr_vision_hint')}")
            self.statusBar.showMessage(f"OCR: {err[:60]}", 4000)
            return

        clean_text = res.strip()
        if not clean_text:
            self.src_text.setPlainText("")
            self.statusBar.showMessage("OCR: текст не обнаружен", 3000)
            return

        self._suppress_layout_autofix_once = True
        self.src_text.setPlainText(clean_text)
        lat_str = f"⚡ {lat:.0f} ms" if lat > 0 else ""
        model_str = f" ({model})" if model else ""
        self.statusBar.showMessage(f"📷 OCR{model_str}: {len(clean_text)} символов {lat_str}".strip(), 4000)
        self.trigger_translation()
