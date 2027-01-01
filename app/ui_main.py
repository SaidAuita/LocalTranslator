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
    QFileDialog, QApplication
)
from PyQt6.QtGui import QKeySequence, QShortcut

from app.config import (
    config, LANGUAGES, APP_DIR, get_windows_drives,
    get_effective_models_root, resolve_nllb_model_dir
)
from app.languages_data import (
    get_language_info, get_display_name, get_sorted_languages
)
from app.i18n import tr, UI_LANGUAGES
from app.translator_nllb import nllb_translator
from app.translator_lmstudio import lmstudio_translator
from app.model_downloader import (
    ModelDownloader, WHISPER_CATALOG, is_whisper_model_complete
)
from app.speech_recognizer import (
    VoiceInputController, speech_engine, list_audio_input_devices
)
from app.hotkey_service import (
    set_clipboard_text, get_clipboard_text,
    pynput_to_qt, qt_to_pynput
)
from app.ui_snippet import ScreenSnipper, pixmap_to_base64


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

        if kind == "whisper":
            spec = WHISPER_CATALOG.get(self.whisper_size, WHISPER_CATALOG["turbo"])
            title = f"Загрузка модели речи • {spec['title']}"
            header = f"Загрузка модели распознавания речи {spec['title']}..."
            self.downloader = ModelDownloader.for_whisper(self.whisper_size, proxy=config.get("proxy", ""))
        else:
            title = "Загрузка офлайн-переводчика NLLB-200 1.3B"
            header = "Загрузка модели Meta NLLB-200 1.3B (~1.38 ГБ)..."
            self.downloader = ModelDownloader(proxy=config.get("proxy", ""))

        self.setWindowTitle(title)
        self.setFixedSize(520, 240)
        self.setStyleSheet("""
            QDialog { background-color: #16181f; color: #e2e8f0; }
            QLabel { color: #cbd5e1; font-size: 12px; }
            QProgressBar {
                background-color: #212530; border: 1px solid #334155;
                border-radius: 6px; text-align: center; color: white; height: 22px;
            }
            QProgressBar::chunk { background-color: #2563eb; border-radius: 5px; }
            QPushButton {
                background-color: #334155; color: white; border: none;
                border-radius: 6px; padding: 6px 16px; font-weight: 600;
            }
            QPushButton:hover { background-color: #475569; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        self.title_lbl = QLabel(header, self)
        self.title_lbl.setStyleSheet("font-weight: bold; font-size: 13px; color: #f8fafc;")
        layout.addWidget(self.title_lbl)

        self.path_lbl = QLabel(f"📁 Папка сохранения: {self.downloader.target_dir}", self)
        self.path_lbl.setStyleSheet("color: #64748b; font-size: 11px;")
        self.path_lbl.setWordWrap(True)
        layout.addWidget(self.path_lbl)

        self.status_lbl = QLabel("Подготовка к загрузке (поддерживается докачка при обрыве)...", self)
        layout.addWidget(self.status_lbl)

        self.pbar = QProgressBar(self)
        self.pbar.setRange(0, 100)
        self.pbar.setValue(0)
        layout.addWidget(self.pbar)

        self.info_lbl = QLabel("", self)
        self.info_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
        layout.addWidget(self.info_lbl)

        layout.addStretch()

        h_btn = QHBoxLayout()
        h_btn.addStretch()
        self.cancel_btn = QPushButton("Отмена", self)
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
    """
    One-screen friendly onboarding & AI model manager for unprepared users.
    Lets users pick any drive for heavy AI models, auto-detects moved models,
    and downloads Offline Translator (NLLB) & Voice Dictation (Whisper) in 1 click.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("wizard_title"))
        self.resize(620, 560)
        self.setMinimumSize(560, 500)
        self.setStyleSheet("""
            QDialog { background-color: #13151c; color: #e2e8f0; }
            QFrame#wizCard {
                background-color: #1b1e28; border: 1px solid #2d3345; border-radius: 10px;
            }
            QLabel { color: #cbd5e1; font-size: 12px; }
            QComboBox, QLineEdit {
                background-color: #232735; color: #f8fafc; border: 1px solid #384152;
                border-radius: 6px; padding: 6px 10px; font-size: 12px;
            }
            QPushButton#primaryBtn {
                background-color: #2563eb; color: white; border: none;
                border-radius: 6px; padding: 7px 16px; font-weight: 600; font-size: 12px;
            }
            QPushButton#primaryBtn:hover { background-color: #1d4ed8; }
            QPushButton#secBtn {
                background-color: #252a38; color: #cbd5e1; border: 1px solid #384152;
                border-radius: 6px; padding: 6px 14px; font-weight: 600; font-size: 12px;
            }
            QPushButton#secBtn:hover { background-color: #32394d; color: white; }
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        hdr = QLabel("🪄 Быстрая настройка Local Translator", self)
        hdr.setStyleSheet("font-size: 17px; font-weight: bold; color: #f8fafc;")
        root.addWidget(hdr)

        sub = QLabel(
            "Программа работает полностью локально и бесплатно на вашем ПК. "
            "Выберите диск для хранения моделей и при необходимости скачайте офлайн-переводчик и голосовой ввод.",
            self,
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #94a3b8; font-size: 12px;")
        root.addWidget(sub)

        # Card 1: Storage Drive Selector
        c1 = QFrame(self)
        c1.setObjectName("wizCard")
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(14, 12, 14, 12)
        l1.setSpacing(8)
        t1 = QLabel("1. Диск и папка хранения моделей (чтобы не занимать системный диск C:)", self)
        t1.setStyleSheet("font-weight: bold; color: #f1f5f9; font-size: 13px;")
        l1.addWidget(t1)

        h_dir = QHBoxLayout()
        self.drive_combo = QComboBox(self)
        self.drive_combo.setMinimumHeight(34)
        cur_root = get_effective_models_root()
        added_paths = set()

        # Populate current effective folder first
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
        browse_btn.clicked.connect(self._browse_folder)
        h_dir.addWidget(browse_btn)
        l1.addLayout(h_dir)
        root.addWidget(c1)

        # Card 2: Offline NLLB 1.3B Translator
        c2 = QFrame(self)
        c2.setObjectName("wizCard")
        l2 = QHBoxLayout(c2)
        l2.setContentsMargins(14, 12, 14, 12)
        v2 = QVBoxLayout()
        t2 = QLabel("2. Офлайн-переводчик Meta NLLB 1.3B (200+ языков, без интернета)", self)
        t2.setStyleSheet("font-weight: bold; color: #f1f5f9; font-size: 13px;")
        v2.addWidget(t2)
        self.nllb_status_lbl = QLabel("", self)
        self.nllb_status_lbl.setWordWrap(True)
        v2.addWidget(self.nllb_status_lbl)
        l2.addLayout(v2, 1)
        self.nllb_dl_btn = QPushButton("⬇ Скачать (~1.38 ГБ)", self)
        self.nllb_dl_btn.setObjectName("primaryBtn")
        self.nllb_dl_btn.setMinimumHeight(36)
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
        t3.setStyleSheet("font-weight: bold; color: #f1f5f9; font-size: 13px;")
        l3.addWidget(t3)

        h3 = QHBoxLayout()
        self.whisper_combo = QComboBox(self)
        self.whisper_combo.setMinimumHeight(34)
        self.whisper_combo.addItem("⭐ Large-v3 Turbo (~809 МБ) — максимальная точность и скорость (Рекомендуется)", "turbo")
        self.whisper_combo.addItem("⚡ Whisper Small (~465 МБ) — оптимальный баланс для любых ПК", "small")
        self.whisper_combo.addItem("🪶 Whisper Base (~145 МБ) — лёгкая модель для слабых ноутбуков", "base")
        cur_w = config.get("stt_model_size", "turbo")
        w_idx = self.whisper_combo.findData(cur_w)
        if w_idx >= 0:
            self.whisper_combo.setCurrentIndex(w_idx)
        self.whisper_combo.currentIndexChanged.connect(self._on_whisper_tier_changed)
        h3.addWidget(self.whisper_combo, 1)

        self.whisper_dl_btn = QPushButton("⬇ Скачать", self)
        self.whisper_dl_btn.setObjectName("primaryBtn")
        self.whisper_dl_btn.setMinimumHeight(34)
        self.whisper_dl_btn.clicked.connect(self._download_whisper)
        h3.addWidget(self.whisper_dl_btn)
        l3.addLayout(h3)

        self.whisper_status_lbl = QLabel("", self)
        l3.addWidget(self.whisper_status_lbl)
        root.addWidget(c3)

        # Card 4: Auto-discovered Local LLMs (Ollama / LM Studio)
        c4 = QFrame(self)
        c4.setObjectName("wizCard")
        l4 = QVBoxLayout(c4)
        l4.setContentsMargins(14, 10, 14, 10)
        t4 = QLabel("4. Дополнительные локальные нейросети (LM Studio / Ollama / Скриншот OCR)", self)
        t4.setStyleSheet("font-weight: bold; color: #f1f5f9; font-size: 13px;")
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
        self.autostart_cb.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        footer.addWidget(self.autostart_cb)
        footer.addStretch()

        done_btn = QPushButton("Готово — Начать работу ✓", self)
        done_btn.setObjectName("primaryBtn")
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
        # NLLB
        dl = ModelDownloader()
        if dl.is_model_complete():
            self.nllb_status_lbl.setText(f"✓ Готова к работе ({resolve_nllb_model_dir()})")
            self.nllb_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            self.nllb_dl_btn.setText("✓ Установлена")
            self.nllb_dl_btn.setEnabled(False)
        else:
            self.nllb_status_lbl.setText("Не установлена • Скачивается один раз и работает полностью без интернета.")
            self.nllb_status_lbl.setStyleSheet("color: #f59e0b;")
            self.nllb_dl_btn.setText("⬇ Скачать (~1.38 ГБ)")
            self.nllb_dl_btn.setEnabled(True)

        # Whisper
        tier = self.whisper_combo.currentData() or "turbo"
        if is_whisper_model_complete(tier):
            self.whisper_status_lbl.setText("✓ Модель распознавания речи установлена и готова к диктовке с микрофона!")
            self.whisper_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            self.whisper_dl_btn.setText("✓ Установлена")
            self.whisper_dl_btn.setEnabled(False)
        else:
            self.whisper_status_lbl.setText("Нажмите «Скачать», чтобы включить быстрый голосовой ввод с микрофона (Ctrl+Shift+M).")
            self.whisper_status_lbl.setStyleSheet("color: #94a3b8;")
            self.whisper_dl_btn.setText("⬇ Скачать")
            self.whisper_dl_btn.setEnabled(True)

        # Local LLMs
        from app.local_models import get_all_local_models, pick_best_local_model
        models = get_all_local_models()
        best = pick_best_local_model(config.get("lm_studio_model", ""), config.get("local_model_backend", "auto"))
        if models and best:
            b_name = "Ollama" if best.get("backend") == "ollama" else "LM Studio / GGUF"
            self.llm_status_lbl.setText(
                f"✓ Автоматически обнаружено локальных LLM на дисках: {len(models)} шт. "
                f"Активная: [{b_name}] {best['name']}"
            )
            self.llm_status_lbl.setStyleSheet("color: #10b981;")
        else:
            self.llm_status_lbl.setText(
                "ℹ️ LM Studio / Ollama не обнаружены (не обязательны — встроенный переводчик NLLB и голос Whisper работают самостоятельно)."
            )
            self.llm_status_lbl.setStyleSheet("color: #94a3b8;")

    def _finish(self):
        set_windows_autostart(self.autostart_cb.isChecked())
        config.set("first_run_completed", True)
        # If user has no local LLM installed at all, switch default mode to NLLB so there's no error panel
        from app.local_models import pick_best_local_model
        if not pick_best_local_model() and config.get("engine") == "compare":
            config.set("engine", "nllb")
        self.accept()


# --- Settings Dialog ---

class SettingsDialog(QDialog):
    free_vram_clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("settings_title"))
        self.resize(600, 740)
        self.setMinimumSize(520, 540)
        self.setStyleSheet("""
            QDialog { background-color: #16181f; color: #e2e8f0; }
            QLabel { color: #cbd5e1; font-size: 12px; }
            QLineEdit, QComboBox, QKeySequenceEdit {
                background-color: #212530; color: #f8fafc;
                border: 1px solid #334155; border-radius: 6px;
                padding: 6px 10px; font-size: 12px;
            }
            QLineEdit:focus, QComboBox:focus, QKeySequenceEdit:focus { border-color: #3b82f6; }
            QGroupBox {
                border: 1px solid #2d3748; border-radius: 8px;
                margin-top: 14px; font-weight: bold; color: #94a3b8;
                padding-top: 12px; padding-bottom: 8px;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; }
            QPushButton {
                background-color: #2563eb; color: white; border: none;
                border-radius: 6px; padding: 8px 16px; font-weight: 600;
            }
            QPushButton:hover { background-color: #1d4ed8; }
        """)

        dialog_layout = QVBoxLayout(self)
        dialog_layout.setContentsMargins(16, 16, 16, 16)
        dialog_layout.setSpacing(12)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("""
            QScrollArea { background-color: transparent; border: none; }
            QScrollBar:vertical { border: none; background: #11131a; width: 8px; border-radius: 4px; }
            QScrollBar::handle:vertical { background: #334155; min-height: 24px; border-radius: 4px; }
            QScrollBar::handle:vertical:hover { background: #475569; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
        """)

        scroll_widget = QWidget()
        scroll_widget.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(scroll_widget)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)

        # 1. UI Language
        self.lang_group = QGroupBox(tr("settings_ui_lang"), self)
        lang_layout = QHBoxLayout(self.lang_group)
        lang_layout.setContentsMargins(12, 10, 12, 10)
        self.ui_lang_combo = QComboBox(self)
        self.ui_lang_combo.setMinimumHeight(34)
        for code, name in UI_LANGUAGES:
            self.ui_lang_combo.addItem(name, code)
        idx = self.ui_lang_combo.findData(config.get("ui_language", "ru"))
        if idx >= 0:
            self.ui_lang_combo.setCurrentIndex(idx)
        self.ui_lang_combo.currentIndexChanged.connect(self.on_ui_lang_changed)
        lang_layout.addWidget(self.ui_lang_combo)
        layout.addWidget(self.lang_group)

        # 2. Storage Folder & VRAM Group
        self.storage_group = QGroupBox(tr("settings_storage_group"), self)
        st_layout = QVBoxLayout(self.storage_group)
        st_layout.setContentsMargins(12, 10, 12, 10)
        st_layout.setSpacing(8)

        self.models_dir_lbl = QLabel(tr("settings_models_dir"), self)
        st_layout.addWidget(self.models_dir_lbl)

        h_mdir = QHBoxLayout()
        self.models_dir_edit = QLineEdit(config.get("models_root_dir", "") or get_effective_models_root(), self)
        self.models_dir_edit.setMinimumHeight(34)
        h_mdir.addWidget(self.models_dir_edit, 1)

        self.browse_dir_btn = QPushButton(tr("settings_browse_btn"), self)
        self.browse_dir_btn.setMinimumHeight(34)
        self.browse_dir_btn.setStyleSheet("background-color: #1e293b; color: #cbd5e1; border: 1px solid #334155;")
        self.browse_dir_btn.clicked.connect(self._browse_models_dir)
        h_mdir.addWidget(self.browse_dir_btn)
        st_layout.addLayout(h_mdir)

        h_vram = QHBoxLayout()
        self.vram_lbl = QLabel(tr("settings_vram_timeout"), self)
        h_vram.addWidget(self.vram_lbl)
        self.vram_combo = QComboBox(self)
        self.vram_combo.setMinimumHeight(34)
        self.vram_combo.addItem(tr("settings_vram_off"), 0)
        self.vram_combo.addItem(tr("settings_vram_5m"), 5)
        self.vram_combo.addItem(tr("settings_vram_15m"), 15)
        self.vram_combo.addItem(tr("settings_vram_30m"), 30)
        v_idx = self.vram_combo.findData(int(config.get("vram_timeout_minutes", 15) or 0))
        self.vram_combo.setCurrentIndex(v_idx if v_idx >= 0 else 2)
        h_vram.addWidget(self.vram_combo, 1)
        st_layout.addLayout(h_vram)

        self.free_vram_btn = QPushButton(tr("settings_free_vram_btn"), self)
        self.free_vram_btn.setMinimumHeight(32)
        self.free_vram_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.free_vram_btn.setStyleSheet("""
            QPushButton {
                background-color: #1e293b; color: #f59e0b; border: 1px solid #d97706;
                border-radius: 6px; padding: 5px 14px; font-size: 12px; font-weight: 600;
            }
            QPushButton:hover { background-color: #78350f; color: white; }
        """)
        self.free_vram_btn.clicked.connect(self._on_free_vram)
        st_layout.addWidget(self.free_vram_btn)
        layout.addWidget(self.storage_group)

        # 3. Voice Input (Faster-Whisper) Group
        self.voice_group = QGroupBox(tr("settings_voice_group"), self)
        v_layout = QVBoxLayout(self.voice_group)
        v_layout.setContentsMargins(12, 10, 12, 10)
        v_layout.setSpacing(8)

        self.voice_mic_lbl = QLabel(tr("settings_voice_mic"), self)
        v_layout.addWidget(self.voice_mic_lbl)
        self.mic_combo = QComboBox(self)
        self.mic_combo.setMinimumHeight(34)
        self.mic_combo.addItem(f"🎙 {tr('settings_voice_mic_default')}", "")
        saved_mic = config.get("stt_mic_device", "")
        sel_mic_idx = 0
        for i, dev in enumerate(list_audio_input_devices(), start=1):
            self.mic_combo.addItem(f"🎙 {dev['name']}", dev["id"])
            if saved_mic and dev["id"] == saved_mic:
                sel_mic_idx = i
        self.mic_combo.setCurrentIndex(sel_mic_idx)
        v_layout.addWidget(self.mic_combo)

        self.voice_model_lbl = QLabel(tr("settings_voice_model"), self)
        v_layout.addWidget(self.voice_model_lbl)
        h_vm = QHBoxLayout()
        self.voice_model_combo = QComboBox(self)
        self.voice_model_combo.setMinimumHeight(34)
        self.voice_model_combo.addItem("⭐ Whisper Large-v3 Turbo (~809 MB • Точность и скорость)", "turbo")
        self.voice_model_combo.addItem("⚡ Whisper Small (~465 MB • Оптимальный баланс)", "small")
        self.voice_model_combo.addItem("🪶 Whisper Base (~145 MB • Компактная для CPU)", "base")
        vm_idx = self.voice_model_combo.findData(config.get("stt_model_size", "turbo"))
        if vm_idx >= 0:
            self.voice_model_combo.setCurrentIndex(vm_idx)
        self.voice_model_combo.currentIndexChanged.connect(self._update_voice_model_status)
        h_vm.addWidget(self.voice_model_combo, 1)

        self.voice_dl_btn = QPushButton(tr("settings_voice_download"), self)
        self.voice_dl_btn.setMinimumHeight(34)
        self.voice_dl_btn.clicked.connect(self._download_selected_voice_model)
        h_vm.addWidget(self.voice_dl_btn)
        v_layout.addLayout(h_vm)

        self.voice_status_lbl = QLabel("", self)
        v_layout.addWidget(self.voice_status_lbl)

        h_vdev = QHBoxLayout()
        self.voice_dev_lbl = QLabel(tr("settings_voice_device"), self)
        h_vdev.addWidget(self.voice_dev_lbl)
        self.voice_dev_combo = QComboBox(self)
        self.voice_dev_combo.setMinimumHeight(34)
        self.voice_dev_combo.addItem(tr("settings_voice_dev_auto"), "auto")
        self.voice_dev_combo.addItem(tr("settings_voice_dev_cpu"), "cpu")
        self.voice_dev_combo.addItem(tr("settings_voice_dev_cuda"), "cuda")
        vd_idx = self.voice_dev_combo.findData(config.get("stt_device", "auto"))
        if vd_idx >= 0:
            self.voice_dev_combo.setCurrentIndex(vd_idx)
        h_vdev.addWidget(self.voice_dev_combo, 1)
        v_layout.addLayout(h_vdev)

        h_vvram = QHBoxLayout()
        self.voice_vram_lbl = QLabel(tr("settings_voice_vram_min"), self)
        h_vvram.addWidget(self.voice_vram_lbl)
        self.voice_vram_combo = QComboBox(self)
        self.voice_vram_combo.setMinimumHeight(34)
        self.voice_vram_combo.addItem("≥ 1.5 ГБ (1536 МБ)", 1536)
        self.voice_vram_combo.addItem("≥ 2.5 ГБ (Рекомендуется)", 2500)
        self.voice_vram_combo.addItem("≥ 4.0 ГБ (4096 МБ)", 4096)
        self.voice_vram_combo.addItem("≥ 6.0 ГБ (6144 МБ)", 6144)
        vv_idx = self.voice_vram_combo.findData(int(config.get("stt_min_free_vram_mb", 2500) or 2500))
        self.voice_vram_combo.setCurrentIndex(vv_idx if vv_idx >= 0 else 1)
        h_vvram.addWidget(self.voice_vram_combo, 1)
        v_layout.addLayout(h_vvram)

        self.voice_vram_combo.setEnabled(self.voice_dev_combo.currentData() == "auto")
        self.voice_dev_combo.currentIndexChanged.connect(
            lambda: self.voice_vram_combo.setEnabled(self.voice_dev_combo.currentData() == "auto")
        )

        self.voice_autostop_cb = QCheckBox(tr("settings_voice_autostop"), self)
        self.voice_autostop_cb.setChecked(config.get("stt_auto_stop_silence", True))
        v_layout.addWidget(self.voice_autostop_cb)

        self.voice_live_cb = QCheckBox(tr("settings_voice_live"), self)
        self.voice_live_cb.setChecked(config.get("stt_live_preview", True))
        v_layout.addWidget(self.voice_live_cb)

        self.voice_autotran_cb = QCheckBox(tr("settings_voice_autotran"), self)
        self.voice_autotran_cb.setChecked(config.get("stt_auto_translate", True))
        v_layout.addWidget(self.voice_autotran_cb)

        self._update_voice_model_status()
        layout.addWidget(self.voice_group)

        # 4. LM Studio / Ollama Group
        self.lms_group = QGroupBox(tr("settings_lms_group"), self)
        lms_layout = QVBoxLayout(self.lms_group)
        lms_layout.setContentsMargins(12, 10, 12, 10)
        lms_layout.setSpacing(8)

        self.lms_model_lbl = QLabel(tr("settings_lms_model_select"), self)
        lms_layout.addWidget(self.lms_model_lbl)
        self.lms_model_combo = QComboBox(self)
        self.lms_model_combo.setMinimumHeight(34)
        self.lms_model_combo.currentIndexChanged.connect(self.on_lms_model_changed)
        lms_layout.addWidget(self.lms_model_combo)

        h_model_btns = QHBoxLayout()
        h_model_btns.setSpacing(10)
        self.refresh_models_btn = QPushButton(tr("settings_lms_refresh_btn"), self)
        self.refresh_models_btn.setMinimumHeight(30)
        self.refresh_models_btn.setStyleSheet("background-color: #1e293b; color: #94a3b8; border: 1px solid #334155; font-size: 11px;")
        self.refresh_models_btn.clicked.connect(self.refresh_local_models)
        h_model_btns.addWidget(self.refresh_models_btn)

        self.load_model_btn = QPushButton(tr("settings_lms_load_btn"), self)
        self.load_model_btn.setMinimumHeight(30)
        self.load_model_btn.setStyleSheet("background-color: #1e293b; color: #c084fc; border: 1px solid #9333ea; font-size: 11px;")
        self.load_model_btn.clicked.connect(self.load_selected_model)
        h_model_btns.addWidget(self.load_model_btn)
        lms_layout.addLayout(h_model_btns)

        self.lms_url_lbl = QLabel(tr("settings_lms_url"), self)
        lms_layout.addWidget(self.lms_url_lbl)
        self.lms_url = QLineEdit(config.get("lm_studio_url", "http://127.0.0.1:1234/v1"))
        self.lms_url.setMinimumHeight(34)
        lms_layout.addWidget(self.lms_url)

        h_lms = QHBoxLayout()
        h_lms.setSpacing(10)
        self.test_lms_btn = QPushButton(f"🔍 {tr('settings_test_btn')}", self)
        self.test_lms_btn.setMinimumHeight(34)
        self.test_lms_btn.setStyleSheet("background-color: #1e293b; color: #38bdf8; border: 1px solid #0284c7;")
        self.test_lms_btn.clicked.connect(self.test_lms)
        h_lms.addWidget(self.test_lms_btn)

        self.start_lms_btn = QPushButton(tr("settings_start_lms_btn"), self)
        self.start_lms_btn.setMinimumHeight(34)
        self.start_lms_btn.setStyleSheet("background-color: #1e293b; color: #10b981; border: 1px solid #059669;")
        self.start_lms_btn.clicked.connect(self.start_lms)
        h_lms.addWidget(self.start_lms_btn)
        lms_layout.addLayout(h_lms)

        self.auto_start_lms_cb = QCheckBox(tr("settings_auto_start_lms"), self)
        self.auto_start_lms_cb.setChecked(config.get("auto_start_local_server", True))
        lms_layout.addWidget(self.auto_start_lms_cb)

        self.lms_status_lbl = QLabel("", self)
        self.lms_status_lbl.setWordWrap(True)
        lms_layout.addWidget(self.lms_status_lbl)
        layout.addWidget(self.lms_group)

        self.populate_local_models()

        # 5. Local Engine NLLB & Proxy Group
        self.nllb_group = QGroupBox(tr("settings_nllb_group"), self)
        nllb_layout = QVBoxLayout(self.nllb_group)
        nllb_layout.setContentsMargins(12, 10, 12, 10)
        nllb_layout.setSpacing(8)

        h_dev = QHBoxLayout()
        self.dev_lbl = QLabel(tr("settings_device"), self)
        h_dev.addWidget(self.dev_lbl)
        self.device_combo = QComboBox(self)
        self.device_combo.setMinimumHeight(34)
        gpu_name = get_gpu_display_name()
        self.device_combo.addItem(tr("settings_dev_auto"), "auto")
        self.device_combo.addItem(f"NVIDIA CUDA ({gpu_name})", "cuda")
        self.device_combo.addItem(tr("settings_dev_cpu"), "cpu")
        idx = self.device_combo.findData(config.get("device", "auto"))
        if idx >= 0:
            self.device_combo.setCurrentIndex(idx)
        h_dev.addWidget(self.device_combo, 1)
        nllb_layout.addLayout(h_dev)

        h_proxy = QHBoxLayout()
        self.proxy_lbl = QLabel(tr("settings_proxy"), self)
        h_proxy.addWidget(self.proxy_lbl)
        self.proxy_edit = QLineEdit(config.get("proxy", ""))
        self.proxy_edit.setPlaceholderText("Необязательно (например http://127.0.0.1:10808)")
        self.proxy_edit.setMinimumHeight(34)
        h_proxy.addWidget(self.proxy_edit, 1)
        nllb_layout.addLayout(h_proxy)
        layout.addWidget(self.nllb_group)

        # 6. Hotkeys Group
        self.hk_group = QGroupBox(tr("settings_hk_group"), self)
        hk_layout = QVBoxLayout(self.hk_group)
        hk_layout.setContentsMargins(12, 10, 12, 10)
        hk_layout.setSpacing(10)

        self.hk_enabled_cb = QCheckBox(tr("settings_hk_enable"), self)
        self.hk_enabled_cb.setChecked(config.get("hotkeys_enabled", True))
        self.hk_enabled_cb.setStyleSheet("color: #f1f5f9; font-weight: 600;")
        hk_layout.addWidget(self.hk_enabled_cb)

        self.fix_layout_cb = QCheckBox(tr("settings_fix_layout"), self)
        self.fix_layout_cb.setChecked(config.get("fix_layout_on_translate", True))
        self.fix_layout_cb.setStyleSheet("color: #38bdf8; font-weight: 500;")
        hk_layout.addWidget(self.fix_layout_cb)

        self.hk_container = QWidget(self)
        hk_grid = QGridLayout(self.hk_container)
        hk_grid.setContentsMargins(0, 4, 0, 4)
        hk_grid.setHorizontalSpacing(12)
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

        h_reset = QHBoxLayout()
        self.reset_hk_btn = QPushButton(f"↺ {tr('settings_hk_reset')}", self)
        self.reset_hk_btn.setMinimumHeight(28)
        self.reset_hk_btn.setStyleSheet("background-color: #1e293b; color: #94a3b8; border: 1px solid #334155; font-size: 11px;")
        self.reset_hk_btn.clicked.connect(self.reset_hotkeys_to_default)
        h_reset.addWidget(self.reset_hk_btn)
        h_reset.addStretch()
        hk_grid.addLayout(h_reset, 6, 0, 1, 2)

        hk_layout.addWidget(self.hk_container)
        self.hk_container.setEnabled(self.hk_enabled_cb.isChecked())
        self.hk_enabled_cb.toggled.connect(self.hk_container.setEnabled)

        self.hk_info = QLabel(tr("settings_hk_info"), self)
        self.hk_info.setStyleSheet("color: #64748b; font-size: 11px;")
        hk_layout.addWidget(self.hk_info)
        layout.addWidget(self.hk_group)

        # 7. Tray & Startup Group
        self.tray_group = QGroupBox(tr("settings_tray_group"), self)
        tray_layout = QVBoxLayout(self.tray_group)
        tray_layout.setContentsMargins(12, 10, 12, 10)
        tray_layout.setSpacing(6)
        self.min_to_tray_cb = QCheckBox(tr("settings_min_to_tray"), self)
        self.min_to_tray_cb.setChecked(config.get("minimize_to_tray", True))
        tray_layout.addWidget(self.min_to_tray_cb)

        self.start_min_cb = QCheckBox(tr("settings_start_min"), self)
        self.start_min_cb.setChecked(config.get("start_minimized", False))
        tray_layout.addWidget(self.start_min_cb)

        self.win_autostart_cb = QCheckBox("Запускать автоматически при входе в Windows (в системном трее)", self)
        self.win_autostart_cb.setChecked(is_windows_autostart_enabled())
        tray_layout.addWidget(self.win_autostart_cb)
        layout.addWidget(self.tray_group)

        layout.addStretch()
        scroll.setWidget(scroll_widget)
        dialog_layout.addWidget(scroll, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        self.cancel_btn = QPushButton(tr("settings_cancel"), self)
        self.cancel_btn.setMinimumHeight(36)
        self.cancel_btn.setStyleSheet("background-color: #334155; color: #cbd5e1;")
        self.cancel_btn.clicked.connect(self.reject)
        btns.addWidget(self.cancel_btn)

        self.save_btn = QPushButton(tr("settings_save"), self)
        self.save_btn.setMinimumHeight(36)
        self.save_btn.clicked.connect(self.save_settings)
        btns.addWidget(self.save_btn)
        dialog_layout.addLayout(btns)

    def _browse_models_dir(self):
        cur = self.models_dir_edit.text().strip() or get_effective_models_root()
        chosen = QFileDialog.getExistingDirectory(self, "Папка хранения моделей NLLB и Whisper", cur)
        if chosen:
            self.models_dir_edit.setText(chosen)
            config.set("models_root_dir", chosen)
            self._update_voice_model_status()

    def _on_free_vram(self):
        self.free_vram_clicked.emit()
        self.lms_status_lbl.setText("✓ Видеопамять (VRAM) успешно освобождена.")
        self.lms_status_lbl.setStyleSheet("color: #10b981; font-weight: bold;")

    def _update_voice_model_status(self):
        tier = self.voice_model_combo.currentData() or "turbo"
        if is_whisper_model_complete(tier):
            self.voice_status_lbl.setText(tr("settings_voice_ready"))
            self.voice_status_lbl.setStyleSheet("color: #10b981; font-weight: 600;")
            self.voice_dl_btn.setEnabled(False)
            self.voice_dl_btn.setText("✓ Скачана")
        else:
            self.voice_status_lbl.setText("Модель ещё не скачана на диск.")
            self.voice_status_lbl.setStyleSheet("color: #f59e0b;")
            self.voice_dl_btn.setEnabled(True)
            self.voice_dl_btn.setText(tr("settings_voice_download"))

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
        self.fix_layout_cb.setChecked(True)

    def populate_local_models(self):
        self.lms_model_combo.blockSignals(True)
        self.lms_model_combo.clear()

        from app.local_models import get_all_local_models, get_active_lms_model, is_model_match
        models = get_all_local_models()
        active_model = get_active_lms_model()
        configured_model = config.get("lm_studio_model", "")

        selected_idx = 0
        matched_cfg = False
        for idx, m in enumerate(models):
            badge = "[LM Studio]" if m.get("backend") == "lmstudio" else "[Ollama]"
            vis_tag = " 📷" if m.get("is_vision") else ""
            sz_part = f" ({m['size_str']})" if m.get("size_str") else ""
            item_text = f"{badge} {m['name']}{sz_part}{vis_tag}"
            if active_model and is_model_match(active_model, m["id"]):
                item_text += " [В памяти]"
            self.lms_model_combo.addItem(item_text, m)
            if configured_model and not matched_cfg and is_model_match(m["id"], configured_model):
                selected_idx = idx
                matched_cfg = True

        self.lms_model_combo.addItem(tr("settings_lms_model_manual"), {
            "id": "",
            "backend": "auto",
            "url": self.lms_url.text().strip() or "http://127.0.0.1:1234/v1",
        })
        if not models:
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
        self.lms_status_lbl.setStyleSheet("color: #38bdf8;")
        QApplication.processEvents()
        self.populate_local_models()
        count = max(0, self.lms_model_combo.count() - 1)
        self.lms_status_lbl.setText(f"✓ Найдено локальных моделей: {count}")
        self.lms_status_lbl.setStyleSheet("color: #10b981;")

    def load_selected_model(self):
        data = self.lms_model_combo.currentData()
        if not data:
            return
        model_id = data.get("id", "")
        backend = data.get("backend", "auto")
        self.lms_status_lbl.setText(f"Запуск сервера и загрузка '{model_id or 'авто'}' в память...")
        self.lms_status_lbl.setStyleSheet("color: #38bdf8;")
        QApplication.processEvents()

        from app.local_models import ensure_model_ready
        ok, msg, eff_url, eff_mod = ensure_model_ready(model_id, backend=backend)
        if ok:
            if eff_url:
                self.lms_url.setText(eff_url)
            self.lms_status_lbl.setText(f"✓ {msg} ({eff_mod})")
            self.lms_status_lbl.setStyleSheet("color: #10b981; font-weight: bold;")
        else:
            self.lms_status_lbl.setText(f"✕ {msg}")
            self.lms_status_lbl.setStyleSheet("color: #ef4444; font-weight: bold;")

    def test_lms(self):
        url = self.lms_url.text().strip()
        lmstudio_translator.base_url = url
        is_on, model, _ = lmstudio_translator.check_connection()
        if is_on:
            loaded_info = f", активна: {model}" if model else ""
            self.lms_status_lbl.setText(f"✓ Подключено к {lmstudio_translator.base_url}{loaded_info}")
            self.lms_status_lbl.setStyleSheet("color: #10b981; font-weight: bold;")
        else:
            avail, b_lbl, m_lbl = lmstudio_translator.get_offline_ready_summary()
            if avail and self.auto_start_lms_cb.isChecked():
                self.lms_status_lbl.setText(f"💤 Сервер спит, но модель [{b_lbl}] {m_lbl} найдена на диске и запустится автоматически при переводе!")
                self.lms_status_lbl.setStyleSheet("color: #38bdf8; font-weight: 600;")
            else:
                self.lms_status_lbl.setText(f"✕ Сервер пока не запущен ({url}). Нажмите «Запустить сервер».")
                self.lms_status_lbl.setStyleSheet("color: #f59e0b; font-weight: bold;")

    def start_lms(self):
        self.load_selected_model()

    def save_settings(self):
        data = self.lms_model_combo.currentData() or {}
        config.set("lm_studio_model", data.get("id", ""))
        config.set("local_model_backend", data.get("backend", "auto"))
        config.set("auto_start_local_server", self.auto_start_lms_cb.isChecked())
        config.set("lm_studio_url", self.lms_url.text().strip())

        # Storage & VRAM
        mdir = self.models_dir_edit.text().strip()
        old_mdir = config.get("models_root_dir", "")
        config.set("models_root_dir", mdir)
        config.set("vram_timeout_minutes", int(self.vram_combo.currentData() or 0))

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
        config.set("stt_auto_stop_silence", self.voice_autostop_cb.isChecked())
        config.set("stt_live_preview", self.voice_live_cb.isChecked())
        config.set("stt_auto_translate", self.voice_autotran_cb.isChecked())
        if old_stt != new_stt or old_stt_dev != new_stt_dev or old_stt_vram != new_stt_vram or old_mdir != mdir:
            speech_engine.unload_model()

        # NLLB & Proxy
        old_dev = config.get("device", "auto")
        new_dev = self.device_combo.currentData()
        config.set("device", new_dev)
        config.set("proxy", self.proxy_edit.text().strip())
        config.set("minimize_to_tray", self.min_to_tray_cb.isChecked())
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
        self.setMinimumWidth(160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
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
        self.setCompleter(self.completer)
        self.completer.activated.connect(self._on_completer_activated)

        self.completer.popup().setStyleSheet("""
            QListView {
                background-color: #161922; color: #e2e8f0; border: 1px solid #3b82f6;
                border-radius: 6px; padding: 4px; outline: none; font-size: 12px;
            }
            QListView::item { min-height: 24px; padding: 3px 8px; border-radius: 4px; }
            QListView::item:hover { background-color: #212636; }
            QListView::item:selected { background-color: #2563eb; color: #ffffff; }
        """)
        self.populate_items()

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
    hotkeys_changed = pyqtSignal()
    free_vram_requested = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle(tr("app_title"))
        self.resize(1040, 700)
        self.setMinimumSize(760, 500)

        self.current_req_id = 0
        self.nllb_worker: Optional[NllbWorker] = None
        self.lms_worker: Optional[LmsWorker] = None
        self.ocr_worker: Optional[OcrWorker] = None
        self.snipper: Optional[ScreenSnipper] = None
        self.active_workers_count = 0
        self.downloader_checker = ModelDownloader()
        self._gpu_name = get_gpu_display_name()

        # Undo state for keyboard layout auto-fix
        self._last_pre_layout_text: Optional[str] = None
        self._suppress_layout_autofix_once: bool = False

        # Voice dictation controller & prefix preservation
        self.voice_controller = VoiceInputController(self)
        self._voice_prefix_text: str = ""
        self._connect_voice_signals()

        self.apply_theme()
        self.init_ui()
        self.update_lang_buttons_ui()
        self.check_backends_status()

    def _connect_voice_signals(self):
        vc = self.voice_controller
        vc.recording_started.connect(self._on_voice_started)
        vc.level_updated.connect(self._on_voice_level)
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

    def apply_theme(self):
        self.setStyleSheet("""
            QMainWindow { background-color: #0f1117; }
            QWidget {
                color: #e2e8f0;
                font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
            }
            QFrame#card {
                background-color: #171923;
                border: 1px solid #262a36;
                border-radius: 10px;
            }
            QTextEdit {
                background-color: #10121a;
                color: #f1f5f9;
                border: 1px solid #262a36;
                border-radius: 8px;
                padding: 10px;
                font-size: 14px;
                line-height: 1.5;
            }
            QTextEdit:focus { border: 1px solid #3b82f6; }
            QComboBox {
                background-color: #1a1d27;
                color: #f1f5f9;
                border: 1px solid #33394b;
                border-radius: 6px;
                padding: 4px 6px;
                font-size: 12px;
                font-weight: 500;
            }
            QComboBox:hover { border-color: #475569; }
            QComboBox:focus, QComboBox:focus-within { border: 1px solid #3b82f6; }
            QComboBox QLineEdit {
                background: transparent; color: #f1f5f9; border: none;
                font-size: 12px; font-weight: 500; padding: 2px 4px;
            }
            QComboBox::drop-down {
                subcontrol-origin: padding; subcontrol-position: top right;
                width: 22px; border-left: none;
            }
            QComboBox::down-arrow {
                border-left: 4px solid transparent; border-right: 4px solid transparent;
                border-top: 5px solid #94a3b8; margin-right: 6px;
            }
            QComboBox QAbstractItemView {
                background-color: #161922; color: #e2e8f0;
                selection-background-color: #2563eb; selection-color: #ffffff;
                border: 1px solid #3b82f6; padding: 4px; outline: none; font-size: 12px;
            }
            QPushButton#actionBtn {
                background-color: #2563eb; color: white; border: none;
                border-radius: 6px; padding: 7px 16px; font-weight: 600; font-size: 13px;
            }
            QPushButton#actionBtn:hover { background-color: #1d4ed8; }
            QPushButton#toolBtn {
                background-color: #1f2330; color: #cbd5e1;
                border: 1px solid #33394b; border-radius: 6px;
                padding: 5px 10px; font-size: 12px; font-weight: 500;
            }
            QPushButton#toolBtn:hover { background-color: #2d3345; color: #ffffff; }
            QPushButton#micBtnIdle {
                background-color: #1b2838; color: #38bdf8;
                border: 1px solid #0284c7; border-radius: 6px;
                padding: 5px 11px; font-size: 12px; font-weight: 600;
            }
            QPushButton#micBtnIdle:hover { background-color: #0c4a6e; color: #ffffff; }
            QPushButton#micBtnRec {
                background-color: #991b1b; color: #ffffff;
                border: 1px solid #ef4444; border-radius: 6px;
                padding: 5px 11px; font-size: 12px; font-weight: bold;
            }
            QPushButton#micBtnRec:hover { background-color: #b91c1c; }
            QStatusBar {
                background-color: #12141c; color: #94a3b8; border-top: 1px solid #202431;
            }
            QMessageBox {
                background-color: #16181f; color: #f1f5f9;
            }
            QMessageBox QLabel {
                color: #f1f5f9; font-size: 13px; background: transparent;
            }
            QMessageBox QPushButton {
                background-color: #2563eb; color: #ffffff; border: 1px solid #3b82f6;
                border-radius: 6px; padding: 6px 18px; min-width: 80px; font-weight: 600;
            }
            QMessageBox QPushButton:hover { background-color: #1d4ed8; }
            QToolTip {
                background-color: #1e293b; color: #f8fafc; border: 1px solid #3b82f6;
                border-radius: 5px; padding: 5px 8px; font-size: 12px;
            }
        """)

    def init_ui(self):
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(16, 12, 16, 12)
        main_layout.setSpacing(10)

        # 1. Top Bar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        title_lbl = QLabel("🌐 Local Translator", self)
        title_lbl.setStyleSheet("font-size: 16px; font-weight: bold; color: #f8fafc;")
        top_bar.addWidget(title_lbl)
        top_bar.addSpacing(8)

        self.btn_mode_nllb = QPushButton(tr("mode_nllb"), self)
        self.btn_mode_lms = QPushButton(tr("mode_lms"), self)
        self.btn_mode_compare = QPushButton(tr("mode_compare"), self)

        for btn in (self.btn_mode_nllb, self.btn_mode_lms, self.btn_mode_compare):
            btn.setCheckable(True)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: #1a1d27; color: #94a3b8; border: 1px solid #2b3142;
                    border-radius: 7px; padding: 6px 14px; font-size: 12px; font-weight: 600;
                }
                QPushButton:checked {
                    background-color: #2563eb; color: white; border: 1px solid #3b82f6;
                }
                QPushButton:hover:!checked { background-color: #242938; color: #cbd5e1; }
            """)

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

        main_layout.addLayout(top_bar)

        # 2. Missing NLLB Banner
        self.banner_frame = QFrame(self)
        self.banner_frame.setStyleSheet("""
            QFrame {
                background-color: #1e1b4b; border: 1px solid #4338ca;
                border-radius: 8px; padding: 5px 12px;
            }
        """)
        banner_layout = QHBoxLayout(self.banner_frame)
        banner_layout.setContentsMargins(8, 3, 8, 3)
        banner_layout.addWidget(QLabel("⚠️", self))
        self.banner_text = QLabel(tr("banner_missing"), self)
        self.banner_text.setStyleSheet("color: #c7d2fe; font-size: 12px; font-weight: 500;")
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
        self.auto_trans_cb.setStyleSheet("color: #94a3b8; font-size: 12px;")
        lang_bar.addWidget(self.auto_trans_cb)
        main_layout.addLayout(lang_bar)

        # 4. Central Splitter
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setStyleSheet("QSplitter::handle { background-color: #262a36; width: 5px; border-radius: 2px; }")

        # --- Left: Source Card (2-row clean header so buttons NEVER clip!) ---
        src_card = QFrame(self)
        src_card.setObjectName("card")
        src_layout = QVBoxLayout(src_card)
        src_layout.setContentsMargins(12, 10, 12, 10)
        src_layout.setSpacing(6)

        # Header Row 1: Title & Char/Word Counter
        src_title_row = QHBoxLayout()
        self.src_title_lbl = QLabel(tr("source_title"), self)
        self.src_title_lbl.setStyleSheet("font-weight: 600; color: #e2e8f0; font-size: 12px;")
        src_title_row.addWidget(self.src_title_lbl)
        src_title_row.addStretch()
        self.char_count_lbl = QLabel(tr("chars_words").format(chars=0, words=0), self)
        self.char_count_lbl.setStyleSheet("color: #64748b; font-size: 11px;")
        src_title_row.addWidget(self.char_count_lbl)
        src_layout.addLayout(src_title_row)

        # Header Row 2: Spacious Action Toolbar (Voice, Paste, Screen OCR, Layout, Clear)
        src_tools_row = QHBoxLayout()
        src_tools_row.setSpacing(5)

        self.mic_btn = QPushButton(f"🎤 {tr('mic_btn')}", self)
        self.mic_btn.setObjectName("micBtnIdle")
        self.mic_btn.setToolTip(tr("mic_btn_tip"))
        self.mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mic_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.mic_btn.clicked.connect(self.toggle_voice_input)
        src_tools_row.addWidget(self.mic_btn)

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

        src_tools_row.addStretch()

        self.clear_btn = QPushButton(f"✕ {tr('clear_btn')}", self)
        self.clear_btn.setObjectName("toolBtn")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.clear_btn.clicked.connect(self.clear_source)
        src_tools_row.addWidget(self.clear_btn)
        src_layout.addLayout(src_tools_row)

        # Live Voice Dictation Status & Level Meter Bar (Smartphone style, shown while recording)
        self.voice_bar_frame = QFrame(self)
        self.voice_bar_frame.setStyleSheet("""
            QFrame {
                background-color: #1e1624; border: 1px solid #be123c;
                border-radius: 7px; padding: 4px 8px;
            }
        """)
        vb_layout = QHBoxLayout(self.voice_bar_frame)
        vb_layout.setContentsMargins(6, 3, 6, 3)
        vb_layout.setSpacing(8)
        self.voice_status_lbl = QLabel("🔴 0:00 • Слушаю...", self)
        self.voice_status_lbl.setStyleSheet("color: #fda4af; font-size: 12px; font-weight: 600; border: none;")
        vb_layout.addWidget(self.voice_status_lbl)

        self.voice_level_bar = QProgressBar(self)
        self.voice_level_bar.setRange(0, 100)
        self.voice_level_bar.setValue(0)
        self.voice_level_bar.setTextVisible(False)
        self.voice_level_bar.setFixedHeight(8)
        self.voice_level_bar.setMaximumWidth(110)
        self.voice_level_bar.setStyleSheet("""
            QProgressBar { background-color: #2d1f36; border: none; border-radius: 4px; }
            QProgressBar::chunk { background-color: #10b981; border-radius: 4px; }
        """)
        vb_layout.addWidget(self.voice_level_bar)
        vb_layout.addStretch()

        self.voice_cancel_btn = QPushButton("✕", self)
        self.voice_cancel_btn.setFixedSize(22, 22)
        self.voice_cancel_btn.setToolTip("Отменить запись")
        self.voice_cancel_btn.setStyleSheet("""
            QPushButton { background: transparent; color: #fda4af; border: none; font-weight: bold; }
            QPushButton:hover { color: white; }
        """)
        self.voice_cancel_btn.clicked.connect(lambda: self.voice_controller.stop_recording(cancel=True))
        vb_layout.addWidget(self.voice_cancel_btn)
        self.voice_bar_frame.hide()
        src_layout.addWidget(self.voice_bar_frame)

        # Layout Auto-Fix Undo Banner (never lose original text!)
        self.layout_undo_frame = QFrame(self)
        self.layout_undo_frame.setStyleSheet("""
            QFrame {
                background-color: #132337; border: 1px solid #0284c7;
                border-radius: 7px; padding: 3px 8px;
            }
        """)
        lu_layout = QHBoxLayout(self.layout_undo_frame)
        lu_layout.setContentsMargins(6, 2, 6, 2)
        self.layout_undo_lbl = QLabel("", self)
        self.layout_undo_lbl.setStyleSheet("color: #7dd3fc; font-size: 11px; border: none;")
        lu_layout.addWidget(self.layout_undo_lbl, 1)
        self.layout_undo_btn = QPushButton(tr("layout_undo_btn"), self)
        self.layout_undo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.layout_undo_btn.setStyleSheet("""
            QPushButton {
                background-color: #0369a1; color: white; border: none;
                border-radius: 4px; padding: 3px 10px; font-size: 11px; font-weight: 600;
            }
            QPushButton:hover { background-color: #0284c7; }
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

        # Compare Mode (NLLB vs Local LLM)
        self.compare_widget = QWidget(self)
        compare_layout = QHBoxLayout(self.compare_widget)
        compare_layout.setContentsMargins(0, 0, 0, 0)
        compare_layout.setSpacing(10)

        # Compare Card 1: NLLB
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

        # Compare Card 2: Local LLM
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
        self.compare_lms_lat.setStyleSheet("color: #38bdf8; font-weight: bold; font-size: 11px;")
        lms_h.addWidget(self.compare_lms_lat)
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
        self.splitter.setSizes([470, 550])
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

        # Debounce timer
        self.debounce_timer = QTimer(self)
        self.debounce_timer.setSingleShot(True)
        self.debounce_timer.setInterval(600)
        self.debounce_timer.timeout.connect(self.on_debounce_translate)

        # Restore engine mode (smart fallback to NLLB if user has zero local LLMs installed)
        init_mode = config.get("engine", "compare")
        avail_llm, _, _ = lmstudio_translator.get_offline_ready_summary()
        is_llm_online, _, _ = lmstudio_translator.check_connection()
        if init_mode == "compare" and not avail_llm and not is_llm_online:
            init_mode = "nllb"
        self.set_engine_mode(init_mode)

        self.src_combo.select_code(config.get("source_lang", "auto"), record=False)
        self.tgt_combo.select_code(config.get("target_lang", "auto"), record=False)
        self.update_lang_buttons_ui()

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
        # 1. NLLB status
        self.downloader_checker = ModelDownloader()
        if self.downloader_checker.is_model_complete():
            self.banner_frame.hide()
            dev_str = f"CUDA ({self._gpu_name})" if nllb_translator.check_cuda_available() else "CPU"
            self.status_nllb_lbl.setText(tr("status_nllb_ready").format(dev=dev_str))
            self.status_nllb_lbl.setStyleSheet("color: #10b981; font-weight: 500;")
        else:
            self.banner_frame.show()
            self.status_nllb_lbl.setText(tr("status_nllb_missing"))
            self.status_nllb_lbl.setStyleSheet("color: #f59e0b; font-weight: 500;")

        # 2. Whisper voice status
        tier = config.get("stt_model_size", "turbo")
        if is_whisper_model_complete(tier):
            self.status_voice_lbl.setText(f" 🎤 Whisper ({tier}): готов ")
            self.status_voice_lbl.setStyleSheet("color: #10b981; font-weight: 500;")
        else:
            self.status_voice_lbl.setText(" 🎤 Голос: скачайте в 1 клик ")
            self.status_voice_lbl.setStyleSheet("color: #94a3b8;")

        # 3. Local LLM (LM Studio / llama-server / Ollama)
        is_on, model, _ = lmstudio_translator.check_connection()
        if is_on:
            b_name = "Ollama" if ":11434" in lmstudio_translator.base_url else "LM Studio"
            clean_m = model.replace("\\", "/").split("/")[-1].replace(".gguf", "")
            self.status_lms_lbl.setText(f" ✓ {b_name}: {clean_m} ")
            self.status_lms_lbl.setStyleSheet("color: #10b981; font-weight: 500;")
            self._set_lms_card_header(b_name, model)
        else:
            avail, b_lbl, m_lbl = lmstudio_translator.get_offline_ready_summary()
            if avail and config.get("auto_start_local_server", True):
                self.status_lms_lbl.setText(f" 💤 {b_lbl}: авто ({m_lbl}) ")
                self.status_lms_lbl.setStyleSheet("color: #38bdf8; font-weight: 500;")
                self._set_lms_card_header(b_lbl, m_lbl)
            else:
                self.status_lms_lbl.setText(f" {tr('status_lms_offline')} ")
                self.status_lms_lbl.setStyleSheet("color: #94a3b8;")
                self._set_lms_card_header("LM Studio")

    def retranslate_ui(self):
        self.setWindowTitle(tr("app_title"))
        self.btn_mode_nllb.setText(tr("mode_nllb"))
        self.btn_mode_lms.setText(tr("mode_lms"))
        self.btn_mode_compare.setText(tr("mode_compare"))
        self.wizard_btn.setToolTip(tr("wizard_btn_tip"))
        self.settings_btn.setToolTip(tr("settings_btn_tip"))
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
        if not self.voice_controller.is_recording:
            self.mic_btn.setText(f"🎤 {tr('mic_btn')}")
        self.mic_btn.setToolTip(tr("mic_btn_tip"))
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
        if is_active:
            btn.setStyleSheet("""
                QPushButton#langQuickBtn {
                    background-color: #1e3a8a; color: #93c5fd; border: 1px solid #3b82f6;
                    border-radius: 6px; padding: 5px 12px; font-size: 12px; font-weight: bold;
                }
            """)
        else:
            btn.setStyleSheet("""
                QPushButton#langQuickBtn {
                    background-color: #171a23; color: #94a3b8; border: 1px solid #2d3345;
                    border-radius: 6px; padding: 5px 12px; font-size: 12px; font-weight: 600;
                }
                QPushButton#langQuickBtn:hover {
                    background-color: #212636; color: #f1f5f9; border-color: #3e475f;
                }
            """)

    # --- Microphone / Smartphone Voice Input ---

    def _prompt_download_voice_model(self, current_tier: str) -> Optional[str]:
        """Show a crisp dark-mode dialog letting user pick Whisper model size and confirm download."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Голосовой ввод с микрофона")
        dlg.setFixedSize(480, 250)
        dlg.setStyleSheet("""
            QDialog { background-color: #16181f; color: #f1f5f9; }
            QLabel { color: #e2e8f0; font-size: 13px; background: transparent; }
            QComboBox {
                background-color: #212530; color: #f8fafc; border: 1px solid #3b82f6;
                border-radius: 6px; padding: 6px 10px; font-size: 12px;
            }
            QComboBox QAbstractItemView {
                background-color: #161922; color: #f8fafc; selection-background-color: #2563eb;
            }
        """)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        hdr = QLabel("🎤 Установка локальной модели распознавания речи", dlg)
        hdr.setStyleSheet("font-size: 14px; font-weight: bold; color: #f8fafc;")
        lay.addWidget(hdr)

        desc = QLabel(
            "Для голосового ввода требуется один раз скачать офлайн ИИ-модель Whisper.\n"
            "Модель работает локально на вашей видеокарте/процессоре без отправки звука в облако:",
            dlg,
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        lay.addWidget(desc)

        combo = QComboBox(dlg)
        combo.setMinimumHeight(34)
        combo.addItem("⭐ Whisper Large-v3 Turbo (~809 МБ • Максимальная точность и скорость)", "turbo")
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
        no_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        no_btn.setStyleSheet("""
            QPushButton {
                background-color: #334155; color: #e2e8f0; border: none;
                border-radius: 6px; padding: 7px 18px; font-weight: 600; font-size: 12px;
            }
            QPushButton:hover { background-color: #475569; color: #ffffff; }
        """)
        no_btn.clicked.connect(dlg.reject)
        btns.addWidget(no_btn)

        yes_btn = QPushButton("⬇ Скачать сейчас", dlg)
        yes_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        yes_btn.setDefault(True)
        yes_btn.setStyleSheet("""
            QPushButton {
                background-color: #2563eb; color: #ffffff; border: none;
                border-radius: 6px; padding: 7px 20px; font-weight: 600; font-size: 12px;
            }
            QPushButton:hover { background-color: #1d4ed8; }
        """)
        yes_btn.clicked.connect(dlg.accept)
        btns.addWidget(yes_btn)
        lay.addLayout(btns)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            chosen = combo.currentData() or "turbo"
            config.set("stt_model_size", chosen)
            return chosen
        return None

    def toggle_voice_input(self):
        if self.voice_controller.is_recording:
            self.voice_controller.stop_recording(cancel=False)
            return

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

        # Preserve any existing text before starting voice dictation
        existing = self.src_text.toPlainText().strip()
        self._voice_prefix_text = (existing + " ") if existing else ""
        self.layout_undo_frame.hide()

        src_lang = self.src_combo.currentData() or "auto"
        self.voice_controller.start_recording(src_lang=src_lang)

    def _on_voice_started(self):
        self.mic_btn.setObjectName("micBtnRec")
        self.mic_btn.setText(f"⏹ {tr('mic_btn_stop')}")
        self.mic_btn.style().unpolish(self.mic_btn)
        self.mic_btn.style().polish(self.mic_btn)
        self.voice_level_bar.setValue(0)
        self.voice_status_lbl.setText(f"🔴 0:00 • {tr('mic_listening')}")
        self.voice_bar_frame.show()

    def _on_voice_level(self, level: float, elapsed: float, speech_detected: bool):
        mins = int(elapsed) // 60
        secs = int(elapsed) % 60
        hint = tr("mic_speaking") if speech_detected else tr("mic_listening")
        self.voice_status_lbl.setText(f"🔴 {mins}:{secs:02d} • {hint}")
        self.voice_level_bar.setValue(int(min(100, max(4, level * 100))))

    def _on_voice_partial(self, partial_text: str):
        if not self.voice_controller.is_recording:
            return
        combined = f"{self._voice_prefix_text}{partial_text}"
        self.src_text.blockSignals(True)
        self.src_text.setPlainText(combined)
        c = self.src_text.textCursor()
        c.movePosition(c.MoveOperation.End)
        self.src_text.setTextCursor(c)
        self.src_text.blockSignals(False)
        self.update_char_count()

    def _on_voice_transcribing_final(self):
        self._reset_mic_button_style()
        self.voice_status_lbl.setText(f"⏳ {tr('mic_transcribing')}")
        self.voice_level_bar.setValue(100)

    def _on_voice_final(self, final_text: str, latency_ms: float, detected_lang: str):
        self.voice_bar_frame.hide()
        self._reset_mic_button_style()

        if not final_text.strip():
            # Restore prefix without partial artifacts if speech was empty
            self.src_text.blockSignals(True)
            self.src_text.setPlainText(self._voice_prefix_text.strip())
            self.src_text.blockSignals(False)
            self.update_char_count()
            self.statusBar.showMessage(f"🎤 {tr('mic_no_speech')}", 3000)
            return

        combined = f"{self._voice_prefix_text}{final_text.strip()}"
        self.src_text.blockSignals(True)
        self.src_text.setPlainText(combined)
        c = self.src_text.textCursor()
        c.movePosition(c.MoveOperation.End)
        self.src_text.setTextCursor(c)
        self.src_text.blockSignals(False)
        self.update_char_count()

        lang_tag = f" [{detected_lang.upper()}]" if detected_lang else ""
        self.statusBar.showMessage(f"🎤 Распознано{lang_tag} за {latency_ms:.0f} ms ({speech_engine.device.upper()})", 4000)

        if config.get("stt_auto_translate", True):
            # Spoken text never has mistyped keyboard layout!
            self._suppress_layout_autofix_once = True
            self.trigger_translation()

    def _on_voice_error(self, err_msg: str):
        self.voice_bar_frame.hide()
        self._reset_mic_button_style()
        QMessageBox.warning(self, "Голосовой ввод", err_msg)

    def _on_voice_cancelled(self):
        self.voice_bar_frame.hide()
        self._reset_mic_button_style()

    def _reset_mic_button_style(self):
        self.mic_btn.setObjectName("micBtnIdle")
        self.mic_btn.setText(f"🎤 {tr('mic_btn')}")
        self.mic_btn.style().unpolish(self.mic_btn)
        self.mic_btn.style().polish(self.mic_btn)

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
        """Restore original text before auto-layout correction and translate it as-is."""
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
        """Explicit Punto Switcher toggle via button / Ctrl+R / Pause."""
        from app.layout_converter import toggle_layout
        self.layout_undo_frame.hide()
        cursor = self.src_text.textCursor()
        if cursor.hasSelection():
            selected = cursor.selectedText()
            cursor.insertText(toggle_layout(selected))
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

    def _decrement_active_workers(self):
        self.active_workers_count -= 1
        if self.active_workers_count <= 0:
            self.translate_btn.setEnabled(True)
            self.check_backends_status()

    def on_nllb_finished(self, req_id: int, res: str, lat: float, err: str):
        if req_id != self.current_req_id:
            return
        if err:
            if "model.bin" in err:
                self.compare_nllb_text.setPlainText(
                    f"❌ Ошибка NLLB: файлы модели не найдены.\n\n"
                    f"💡 Нажмите кнопку «🪄» вверху или фиолетовую кнопку «{tr('banner_download')}», "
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

    def open_settings(self):
        dlg = SettingsDialog(self)
        dlg.free_vram_clicked.connect(self.free_vram_requested.emit)
        if dlg.exec() == QDialog.DialogCode.Accepted:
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
