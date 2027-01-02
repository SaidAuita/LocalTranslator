"""
Global Voice Dictation Floating HUD — Direct Live Streaming & Customizable Voice Formatting!
Features:
- Top Cheat-Sheet Bar dynamically showing user's configured trigger word & voice commands + quick ⚙ button
- Cross-pause VoiceCommandSessionState: handles pauses right after trigger word or heading command,
  and automatically inserts a new line (Enter) after dictating a Heading!
- Win32 WS_EX_NOACTIVATE: clicking HUD buttons NEVER steals focus from MS Word / Browser / Editor!
- Live Target Document Tracker: automatically tracks the active external window (e.g. "Документ1 - Word").
"""
import queue
from typing import Optional, List, Tuple
from PyQt6.QtCore import Qt, QPoint, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGraphicsDropShadowEffect, QApplication, QStackedWidget, QFrame
)
from PyQt6.QtGui import QColor, QCursor

from app.config import config
from app.speech_recognizer import VoiceInputController, speech_engine
from app.model_downloader import is_whisper_model_complete
from app.translator_nllb import nllb_translator
from app.translator_lmstudio import lmstudio_translator
from app.voice_commands import (
    parse_voice_commands,
    VoiceCommandSessionState,
    build_hud_cheat_sheet_summary,
    build_hud_commands_tooltip,
)
from app.hotkey_service import apply_win32_noactivate, get_external_foreground_window, pynput_to_qt
from app.theme import is_dark_mode, get_palette, AudioWaveformWidget, VuLevelMeterWidget


class _HudPhraseQueueWorker(QThread):
    """
    Parses voice formatting commands (with cross-pause session carryover & auto-newline after heading),
    optionally translates text tokens, and emits structured token lists in strict FIFO order.
    """

    tokens_ready = pyqtSignal(object, int)  # List[Tuple[str, str]], target_hwnd

    def __init__(self):
        super().__init__()
        self._q: "queue.Queue[Optional[tuple]]" = queue.Queue()
        self._running = True
        self.session_state = VoiceCommandSessionState()

    def reset_session(self):
        self.session_state.reset()

    def enqueue(
        self,
        text: str,
        cmds_enabled: bool,
        do_translate: bool,
        src_lang: str,
        tgt_lang: str,
        engine: str,
        hwnd: int,
    ):
        self._q.put((text, cmds_enabled, do_translate, src_lang, tgt_lang, engine, hwnd))

    def stop_worker(self):
        self._running = False
        self._q.put(None)

    def run(self):
        while self._running:
            item = self._q.get()
            if item is None or not self._running:
                break
            text, cmds_enabled, do_translate, src_lang, tgt_lang, engine, hwnd = item
            tokens = parse_voice_commands(
                text,
                enabled=cmds_enabled,
                session_state=self.session_state,
            )
            if not tokens:
                continue

            if do_translate:
                out_tokens: List[Tuple[str, str]] = []
                for kind, val in tokens:
                    if kind == "text" and val.strip():
                        tr_val = val.strip()
                        try:
                            if engine == "lmstudio":
                                res, _, _ = lmstudio_translator.translate(tr_val, src_lang, tgt_lang)
                            else:
                                res, _ = nllb_translator.translate(tr_val, src_lang, tgt_lang)
                            if res and res.strip():
                                tr_val = res.strip()
                        except Exception as e:
                            print(f"[HUD Translate] Fallback to raw text: {e}")
                        out_tokens.append(("text", tr_val))
                    else:
                        out_tokens.append((kind, val))
                tokens = out_tokens

            self.tokens_ready.emit(tokens, hwnd)


class GlobalVoiceHud(QWidget):
    """
    Non-activating always-on-top floating dictation toolbar for live dictation & formatting in MS Word & any app.
    """

    tokens_ready = pyqtSignal(object, int)               # List[Tuple[str, str]], target_hwnd
    paste_ready = pyqtSignal(str, int)                   # plain string signal
    need_whisper_download = pyqtSignal()                 # emitted if speech model isn't downloaded yet
    open_commands_settings_requested = pyqtSignal()      # open Settings -> Dictation & Commands tab

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._target_hwnd: int = 0
        self._target_title: str = ""
        self._drag_pos = QPoint()
        self._positioned_once = False
        self._phrases_typed_in_session = 0

        self._phrase_worker = _HudPhraseQueueWorker()
        self._phrase_worker.tokens_ready.connect(self._on_tokens_ready_to_execute)
        self._phrase_worker.start()

        self.voice_controller = VoiceInputController(self)
        self.voice_controller.recording_started.connect(self._on_started)
        self.voice_controller.level_updated.connect(self._on_level)
        self.voice_controller.waveform_updated.connect(self._on_waveform)
        self.voice_controller.partial_transcript.connect(self._on_partial)
        self.voice_controller.segment_committed.connect(self._on_segment_committed)
        self.voice_controller.transcribing_final.connect(self._on_transcribing)
        self.voice_controller.final_transcript.connect(self._on_final)
        self.voice_controller.error_occurred.connect(self._on_error)
        self.voice_controller.recording_cancelled.connect(self._on_cancelled)

        self._fg_timer = QTimer(self)
        self._fg_timer.setInterval(250)
        self._fg_timer.timeout.connect(self._poll_foreground_target)

        self._init_ui()
        self.apply_theme()

    def showEvent(self, event):
        super().showEvent(event)
        apply_win32_noactivate(int(self.winId()))
        if not self._fg_timer.isActive():
            self._fg_timer.start()
        self._poll_foreground_target()

    def hideEvent(self, event):
        self._fg_timer.stop()
        super().hideEvent(event)

    def _poll_foreground_target(self):
        hwnd, title = get_external_foreground_window()
        if hwnd and hwnd != int(self.winId()):
            self._target_hwnd = hwnd
            if title:
                self._target_title = title
                short_t = title[:34] + "…" if len(title) > 35 else title
                self.target_lbl.setText(f"📄 Куда: {short_t}")

    def _init_ui(self):
        self.setFixedSize(710, 166)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 10)

        self.card = QWidget(self)
        self.card.setObjectName("hudCard")

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(22)
        shadow.setColor(QColor(0, 0, 0, 145))
        shadow.setOffset(0, 5)
        self.card.setGraphicsEffect(shadow)

        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(12, 6, 12, 7)
        lay.setSpacing(5)

        # --- Row 0: Dynamic 2-Line Voice Formatting Commands Cheat-Sheet Bar ---
        self.cmd_bar = QFrame(self)
        self.cmd_bar.setObjectName("cmdHintBar")
        cmd_lay = QHBoxLayout(self.cmd_bar)
        cmd_lay.setContentsMargins(8, 4, 6, 4)
        cmd_lay.setSpacing(6)

        self.cmd_hint_lbl = QLabel("", self)
        self.cmd_hint_lbl.setWordWrap(True)
        cmd_lay.addWidget(self.cmd_hint_lbl, 1)

        self.cmd_cfg_btn = QPushButton("⚙", self)
        self.cmd_cfg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cmd_cfg_btn.setFixedSize(22, 21)
        self.cmd_cfg_btn.setToolTip("Настроить ключевое слово и фразы голосовых команд")
        self.cmd_cfg_btn.clicked.connect(self.open_commands_settings_requested.emit)
        cmd_lay.addWidget(self.cmd_cfg_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.cmd_toggle_btn = QPushButton("", self)
        self.cmd_toggle_btn.setCheckable(True)
        self.cmd_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cmd_toggle_btn.setFixedHeight(21)
        self.cmd_toggle_btn.setChecked(bool(config.get("voice_commands_enabled", True)))
        self.cmd_toggle_btn.clicked.connect(self._on_toggle_commands)
        cmd_lay.addWidget(self.cmd_toggle_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        lay.addWidget(self.cmd_bar)

        # --- Row 1: Stacked Area (Page 0 = Idle Ready Toolbar, Page 1 = Active Recording Audition Waveform) ---
        self.stack = QStackedWidget(self)
        self.stack.setFixedHeight(44)

        p_idle = QWidget(self)
        idle_lay = QHBoxLayout(p_idle)
        idle_lay.setContentsMargins(0, 2, 0, 2)
        idle_lay.setSpacing(7)

        self.btn_start_stream = QPushButton("🎙 Диктовать в документ (поток)", self)
        self.btn_start_stream.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_stream.setFixedHeight(36)
        self.btn_start_stream.setToolTip(
            "Живая диктовка прямо в открытый документ (MS Word и др.):\n"
            "фразы и команды форматирования выполняются на лету до нажатия «Стоп»"
        )
        self.btn_start_stream.clicked.connect(lambda: self.start_mode(auto_stop=False))
        idle_lay.addWidget(self.btn_start_stream, 3)

        self.btn_start_phrase = QPushButton("🎤 1 фраза (автостоп)", self)
        self.btn_start_phrase.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_phrase.setFixedHeight(36)
        self.btn_start_phrase.setToolTip("Сказать одну фразу или команду — запись сама остановится на паузе")
        self.btn_start_phrase.clicked.connect(lambda: self.start_mode(auto_stop=True))
        idle_lay.addWidget(self.btn_start_phrase, 2)

        self.idle_close_btn = QPushButton("✕", self)
        self.idle_close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.idle_close_btn.setFixedSize(28, 28)
        self.idle_close_btn.setToolTip("Скрыть панель диктовки")
        self.idle_close_btn.clicked.connect(self.close_hud)
        idle_lay.addWidget(self.idle_close_btn)

        self.stack.addWidget(p_idle)

        p_rec = QWidget(self)
        rec_lay = QHBoxLayout(p_rec)
        rec_lay.setContentsMargins(0, 0, 0, 0)
        rec_lay.setSpacing(8)

        t_col = QVBoxLayout()
        t_col.setContentsMargins(0, 0, 0, 0)
        t_col.setSpacing(1)
        self.timer_lbl = QLabel("🔴 0:00,0", self)
        self.state_lbl = QLabel("В документ...", self)
        t_col.addWidget(self.timer_lbl)
        t_col.addWidget(self.state_lbl)
        rec_lay.addLayout(t_col)

        self.waveform = AudioWaveformWidget(bar_count=122, height=40, parent=self)
        rec_lay.addWidget(self.waveform, 1)

        self.vu_meter = VuLevelMeterWidget(segments=7, parent=self)
        rec_lay.addWidget(self.vu_meter)

        self.stop_btn = QPushButton("⏹ Стоп", self)
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.setFixedHeight(32)
        self.stop_btn.clicked.connect(lambda: self.voice_controller.stop_recording(cancel=False))
        rec_lay.addWidget(self.stop_btn)

        self.cancel_btn = QPushButton("✕", self)
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.setFixedSize(26, 26)
        self.cancel_btn.setToolTip("Отменить текущую запись")
        self.cancel_btn.clicked.connect(self.cancel_recording_only)
        rec_lay.addWidget(self.cancel_btn)

        self.stack.addWidget(p_rec)
        lay.addWidget(self.stack)

        # --- Row 2: Target Window + Preview + [⚡ Перевод] + [📌 Не закрывать] ---
        bot = QHBoxLayout()
        bot.setContentsMargins(0, 0, 0, 0)
        bot.setSpacing(6)

        self.target_lbl = QLabel("📄 Кликните в документ (Word и др.)", self)
        bot.addWidget(self.target_lbl)

        self.preview_lbl = QLabel("", self)
        bot.addWidget(self.preview_lbl, 1)

        self.trans_pill = QPushButton("", self)
        self.trans_pill.setCheckable(True)
        self.trans_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.trans_pill.setFixedHeight(22)
        self.trans_pill.setChecked(bool(config.get("global_dictate_translate", False)))
        self.trans_pill.clicked.connect(self._on_toggle_translate)
        bot.addWidget(self.trans_pill)

        self.pin_pill = QPushButton("", self)
        self.pin_pill.setCheckable(True)
        self.pin_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pin_pill.setFixedHeight(22)
        self.pin_pill.setChecked(bool(config.get("global_dictate_keep_open", True)))
        self.pin_pill.clicked.connect(self._on_toggle_keep_open)
        bot.addWidget(self.pin_pill)

        lay.addLayout(bot)
        outer.addWidget(self.card)
        self._refresh_pills()

    def apply_theme(self):
        dark = is_dark_mode()
        p = get_palette(dark)
        self.card.setStyleSheet(f"""
            #hudCard {{
                background-color: {p['popup_bg']};
                border: 1.5px solid #3b82f6;
                border-radius: 12px;
            }}
        """)
        cmd_bg = "#131c2e" if dark else "#eff6ff"
        cmd_bdr = "#273859" if dark else "#bfdbfe"
        self.cmd_bar.setStyleSheet(f"""
            QFrame#cmdHintBar {{
                background-color: {cmd_bg};
                border: 1px solid {cmd_bdr};
                border-radius: 6px;
            }}
        """)
        self.cmd_cfg_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {p['tool_bg']}; color: {p['text_sub']};
                border: 1px solid {p['tool_border']}; border-radius: 4px; font-size: 11px;
            }}
            QPushButton:hover {{ background-color: #2563eb; color: #ffffff; }}
        """)
        self.timer_lbl.setStyleSheet(f"color: {p['text_main']}; font-size: 13px; font-weight: 800;")
        self.state_lbl.setStyleSheet("color: #7c3aed; font-size: 10px; font-weight: 700;")
        self.target_lbl.setStyleSheet(f"color: {'#38bdf8' if dark else '#0369a1'}; font-size: 11px; font-weight: 600;")
        self.preview_lbl.setStyleSheet(f"color: {p['text_muted']}; font-size: 11px;")

        stream_bg = "#5b21b6" if dark else "#7c3aed"
        self.btn_start_stream.setStyleSheet(f"""
            QPushButton {{
                background-color: {stream_bg}; color: #ffffff; border: none;
                border-radius: 7px; padding: 4px 12px; font-size: 12px; font-weight: 700;
            }}
            QPushButton:hover {{ background-color: #6d28d9; }}
        """)
        phrase_bg = "#1e3a8a" if dark else "#eff6ff"
        phrase_fg = "#bfdbfe" if dark else "#1d4ed8"
        self.btn_start_phrase.setStyleSheet(f"""
            QPushButton {{
                background-color: {phrase_bg}; color: {phrase_fg}; border: 1px solid #3b82f6;
                border-radius: 7px; padding: 4px 10px; font-size: 11px; font-weight: 700;
            }}
            QPushButton:hover {{ background-color: #2563eb; color: #ffffff; }}
        """)

        self.stop_btn.setStyleSheet("""
            QPushButton {
                background-color: #dc2626; color: #ffffff; border: none;
                border-radius: 6px; padding: 4px 12px; font-size: 12px; font-weight: bold;
            }
            QPushButton:hover { background-color: #b91c1c; }
        """)
        close_qss = f"""
            QPushButton {{
                background: transparent; color: {p['text_muted']}; border: none;
                border-radius: 5px; font-size: 13px; font-weight: bold;
            }}
            QPushButton:hover {{ background-color: #fee2e2; color: #dc2626; }}
        """
        self.cancel_btn.setStyleSheet(close_qss)
        self.idle_close_btn.setStyleSheet(close_qss)
        self._refresh_pills()
        self.waveform.update()
        self.vu_meter.update()

    def _refresh_pills(self):
        dark = is_dark_mode()
        p = get_palette(dark)

        cmds_on = bool(config.get("voice_commands_enabled", True))
        tip = build_hud_commands_tooltip()
        self.cmd_bar.setToolTip(tip)
        self.cmd_hint_lbl.setText(build_hud_cheat_sheet_summary())
        self.cmd_hint_lbl.setToolTip(tip)
        self.cmd_toggle_btn.setToolTip(tip)

        self.cmd_toggle_btn.blockSignals(True)
        self.cmd_toggle_btn.setChecked(cmds_on)
        self.cmd_toggle_btn.blockSignals(False)
        self.cmd_toggle_btn.setText("✓ ВКЛ" if cmds_on else "ВЫКЛ")
        hint_fg = ("#93c5fd" if dark else "#1e40af") if cmds_on else p["text_dim"]
        self.cmd_hint_lbl.setStyleSheet(f"color: {hint_fg}; font-size: 10px; font-weight: 600; border: none; background: transparent;")
        self.cmd_toggle_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {'#2563eb' if cmds_on else p['tool_bg']};
                color: {'#ffffff' if cmds_on else p['text_muted']};
                border: none; border-radius: 4px; padding: 1px 6px; font-size: 9px; font-weight: 700;
            }}
        """)

        is_tr = bool(config.get("global_dictate_translate", False))
        self.trans_pill.blockSignals(True)
        self.trans_pill.setChecked(is_tr)
        self.trans_pill.blockSignals(False)
        self.trans_pill.setText("⚡ С переводом" if is_tr else "📝 Без перевода")
        self.trans_pill.setToolTip("Вкл: переводить каждую фразу перед вводом в документ • Выкл: печатать речь как есть")
        self.trans_pill.setStyleSheet(f"""
            QPushButton {{
                background-color: {'#064e3b' if (is_tr and dark) else ('#dcfce7' if is_tr else p['tool_bg'])};
                color: {'#6ee7b7' if (is_tr and dark) else ('#166534' if is_tr else p['text_muted'])};
                border: 1px solid {'#10b981' if is_tr else p['tool_border']};
                border-radius: 5px; padding: 1px 8px; font-size: 10px; font-weight: 600;
            }}
        """)

        keep = bool(config.get("global_dictate_keep_open", True))
        self.pin_pill.blockSignals(True)
        self.pin_pill.setChecked(keep)
        self.pin_pill.blockSignals(False)
        self.pin_pill.setText("📌 Не закрывать" if keep else "Автозакрытие")
        self.pin_pill.setToolTip("Если включено (📌) — панель остаётся на экране после диктовки, чтобы продолжать ввод в документ")
        self.pin_pill.setStyleSheet(f"""
            QPushButton {{
                background-color: {'#1e3a8a' if (keep and dark) else ('#dbeafe' if keep else p['tool_bg'])};
                color: {'#93c5fd' if (keep and dark) else ('#1d4ed8' if keep else p['text_muted'])};
                border: 1px solid {'#3b82f6' if keep else p['tool_border']};
                border-radius: 5px; padding: 1px 8px; font-size: 10px; font-weight: 600;
            }}
        """)

    def _on_toggle_commands(self, checked: bool):
        config.set("voice_commands_enabled", bool(checked))
        self._refresh_pills()

    def _on_toggle_translate(self, checked: bool):
        config.set("global_dictate_translate", bool(checked))
        self._refresh_pills()

    def _on_toggle_keep_open(self, checked: bool):
        config.set("global_dictate_keep_open", bool(checked))
        self._refresh_pills()

    def _ensure_positioned_and_visible(self):
        self.apply_theme()
        if not self._positioned_once:
            screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
            geom = screen.availableGeometry()
            x = geom.x() + (geom.width() - self.width()) // 2
            y = geom.y() + geom.height() - self.height() - 36
            self.move(x, y)
            self._positioned_once = True
        self.show()
        self.raise_()
        apply_win32_noactivate(int(self.winId()))

    def show_toolbar_idle(self, target_hwnd: int = 0):
        if target_hwnd:
            self._target_hwnd = int(target_hwnd)
        self._poll_foreground_target()
        if not self.voice_controller.is_recording:
            self.stack.setCurrentIndex(0)
            hk_disp = pynput_to_qt(config.get("hotkey_global_dictate", "<ctrl>+<shift>+<space>"))
            self.preview_lbl.setText(f"Готов ({hk_disp})")
        self._ensure_positioned_and_visible()

    def toggle_session(self, target_hwnd: int = 0):
        if self.voice_controller.is_recording:
            self.voice_controller.stop_recording(cancel=False)
            return

        if target_hwnd:
            self._target_hwnd = int(target_hwnd)
        self._poll_foreground_target()

        auto_stop = bool(config.get("global_dictate_autostop", False))
        self.start_mode(auto_stop=auto_stop)

    def start_mode(self, auto_stop: bool = False):
        if self.voice_controller.is_recording:
            self.voice_controller.stop_recording(cancel=False)
            return

        tier = config.get("stt_model_size", "turbo")
        if not is_whisper_model_complete(tier):
            self.need_whisper_download.emit()
            return

        # Clear any stale dangling trigger word, while preserving active short_list_active mode across pinned HUD phrases
        self._phrase_worker.session_state.pending_trigger_until = 0.0
        self._poll_foreground_target()
        self._phrases_typed_in_session = 0
        self.waveform.reset()
        self.vu_meter.reset()
        self.timer_lbl.setText("🔴 0:00,0")
        self.stop_btn.setEnabled(True)
        self.stack.setCurrentIndex(1)
        self._ensure_positioned_and_visible()

        src_lang = config.get("source_lang", "auto")
        stream_live = not auto_stop
        if not self.voice_controller.start_recording(
            src_lang=src_lang,
            auto_stop=auto_stop,
            stream_segments=stream_live,
        ):
            self._return_to_idle_or_hide()

    def cancel_recording_only(self):
        self._phrase_worker.reset_session()
        if self.voice_controller.is_recording:
            self.voice_controller.stop_recording(cancel=True)
        self._return_to_idle_or_hide()

    def cancel_session(self):
        self._phrase_worker.reset_session()
        if self.voice_controller.is_recording:
            self.voice_controller.stop_recording(cancel=True)
        self.hide()

    def close_hud(self):
        self.cancel_session()

    def _return_to_idle_or_hide(self):
        if config.get("global_dictate_keep_open", True):
            self.stack.setCurrentIndex(0)
            self._refresh_pills()
            hk_disp = pynput_to_qt(config.get("hotkey_global_dictate", "<ctrl>+<shift>+<space>"))
            if self._phrase_worker.session_state.short_list_active:
                self.preview_lbl.setText(f"⚡ Короткий список активен • {hk_disp}")
            else:
                self.preview_lbl.setText(f"Готов • {hk_disp}")
        else:
            self._phrase_worker.reset_session()
            self.hide()

    def _enqueue_phrase_for_document(self, clean_text: str):
        if not clean_text:
            return
        self._phrases_typed_in_session += 1
        short = clean_text[-38:] if len(clean_text) > 38 else clean_text
        self.preview_lbl.setText(f"✓ «{short}»")

        cmds_on = bool(config.get("voice_commands_enabled", True))
        do_tr = bool(config.get("global_dictate_translate", False))
        eng = config.get("engine", "nllb")
        if eng == "compare":
            eng = "nllb"
        src = config.get("source_lang", "auto")
        tgt = config.get("target_lang", "auto")
        self._phrase_worker.enqueue(clean_text, cmds_on, do_tr, src, tgt, eng, self._target_hwnd)

    def _on_tokens_ready_to_execute(self, tokens: object, hwnd: int):
        if self.voice_controller.is_recording and not self.voice_controller.auto_stop_mode:
            if self._phrase_worker.session_state.short_list_active:
                self.state_lbl.setText("⚡ Короткий список")
                self.state_lbl.setStyleSheet("color: #10b981; font-size: 10px; font-weight: 700;")
            else:
                self.state_lbl.setText("Живой поток")
                self.state_lbl.setStyleSheet("color: #7c3aed; font-size: 10px; font-weight: 700;")
        self.tokens_ready.emit(tokens, hwnd)

    def _on_started(self, is_auto: bool):
        in_short = self._phrase_worker.session_state.short_list_active
        if in_short:
            self.state_lbl.setText("⚡ Короткий список")
            self.state_lbl.setStyleSheet("color: #10b981; font-size: 10px; font-weight: 700;")
            self.preview_lbl.setText("Короткий список: каждая фраза ➔ новый пункт (↵)")
        elif is_auto:
            self.state_lbl.setText("1 фраза (авто)")
            self.state_lbl.setStyleSheet("color: #dc2626; font-size: 10px; font-weight: 700;")
            self.preview_lbl.setText("Говорите фразу или команду...")
        else:
            self.state_lbl.setText("Живой поток")
            self.state_lbl.setStyleSheet("color: #7c3aed; font-size: 10px; font-weight: 700;")
            self.preview_lbl.setText("Говорите — текст и команды идут в документ")

    def _on_level(self, level: float, elapsed: float, speech_detected: bool):
        mins = int(elapsed) // 60
        secs = int(elapsed) % 60
        tenths = int((elapsed - int(elapsed)) * 10)
        self.timer_lbl.setText(f"🔴 {mins}:{secs:02d},{tenths}")
        self.vu_meter.set_level(level)

    def _on_waveform(self, bins: list, speech_detected: bool):
        self.waveform.push_samples(bins, speech_detected)

    def _on_partial(self, text: str):
        short = text[-42:] if len(text) > 42 else text
        if len(text) > 42:
            short = "…" + short
        self.preview_lbl.setText(short)

    def _on_segment_committed(self, seg_text: str, latency_ms: float, detected_lang: str):
        clean = (seg_text or "").strip()
        if clean:
            self._enqueue_phrase_for_document(clean)

    def _on_transcribing(self):
        self.stop_btn.setEnabled(False)
        dev_tag = speech_engine.device.upper() if speech_engine.is_loaded else "GPU"
        self.state_lbl.setText(f"⏳ {dev_tag}...")

    def _on_final(self, final_text: str, latency_ms: float, detected_lang: str):
        clean = (final_text or "").strip()
        if clean:
            self._enqueue_phrase_for_document(clean)
        self._return_to_idle_or_hide()

    def _on_error(self, err_msg: str):
        self.preview_lbl.setText(f"❌ {err_msg[:45]}")
        self._return_to_idle_or_hide()

    def _on_cancelled(self):
        self._return_to_idle_or_hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.MouseButton.LeftButton and not self._drag_pos.isNull():
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
