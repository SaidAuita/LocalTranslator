import sys
import os
import time
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QIcon
from PyQt6.QtCore import QTimer

from app.config import config, APP_DIR, APP_VERSION
from app.i18n import tr
from app.ui_main import MainWindow
from app.ui_popup import FloatingPopup
from app.ui_voice_hud import GlobalVoiceHud
from app.ui_tray import SystemTrayService, create_tray_pixmap
from app.hotkey_service import HotkeyService
from app.translator_nllb import nllb_translator
from app.translator_lmstudio import lmstudio_translator
from app.speech_recognizer import speech_engine
from app.voice_commands import execute_tokens_in_external_app
from app.tts_service import tts_service
from app.local_models import free_all_vram, cleanup_orphan_llama_servers_on_startup
from app.theme import apply_global_app_theme, is_dark_mode


class ApplicationManager:
    def __init__(self, app: QApplication):
        self.app = app
        self.app.setQuitOnLastWindowClosed(False)

        # 1. Main Window
        self.main_window = MainWindow()

        # 2. Floating Popup & Global Voice Dictation HUD
        self.popup = FloatingPopup()
        self.voice_hud = GlobalVoiceHud()

        # 3. Tray Service
        self.tray = SystemTrayService()
        self.tray.show()

        # 4. Global Hotkey Service
        self.hotkey_service = HotkeyService()

        # 5. Periodic VRAM inactivity watchdog (checks every 60 seconds)
        self.vram_timer = QTimer()
        self.vram_timer.setInterval(60_000)
        self.vram_timer.timeout.connect(self.check_vram_idle_timeout)
        self.vram_timer.start()

        # Startup sweep for stacked/orphaned llama-server processes on port 1234
        import threading
        def _startup_vram_guard():
            cleaned = cleanup_orphan_llama_servers_on_startup()
            if cleaned > 0:
                QTimer.singleShot(200, self.main_window.check_backends_status)
            elif config.get("vram_timeout_minutes", 15):
                from app.config import is_port_listening
                if is_port_listening("127.0.0.1", 1234, 0.1) and lmstudio_translator.last_activity_time == 0.0:
                    lmstudio_translator.last_activity_time = time.time()
        threading.Thread(target=_startup_vram_guard, daemon=True, name="StartupVramGuard").start()

        self.connect_signals()

        if config.get("hotkeys_enabled", True):
            self.on_hotkeys_changed()
        else:
            print("[Hotkey] Глобальные горячие клавиши отключены в настройках.")

        start_minimized = "--minimized" in sys.argv or "--tray" in sys.argv or config.get("start_minimized", False)
        if not start_minimized:
            self.main_window.show()
            QTimer.singleShot(450, self.main_window.maybe_show_first_run_wizard)

    def connect_signals(self):
        # Hotkey -> Popup, OCR, Layout, Voice
        self.hotkey_service.translate_requested.connect(self.on_hotkey_translate)
        self.hotkey_service.replace_requested.connect(self.on_hotkey_replace)
        self.hotkey_service.ocr_requested.connect(self.main_window.start_screen_ocr)
        self.hotkey_service.layout_switch_requested.connect(self.on_hotkey_layout_switch)
        self.hotkey_service.layout_translate_requested.connect(self.on_hotkey_layout_translate)
        self.hotkey_service.voice_requested.connect(self.on_voice_hotkey)
        self.hotkey_service.global_dictate_requested.connect(self.on_global_dictate_hotkey)

        # Global Voice Dictation HUD -> Execute text & voice formatting commands directly in MS Word / active app
        self.voice_hud.tokens_ready.connect(self.on_hud_tokens_ready)
        self.voice_hud.paste_ready.connect(self.hotkey_service.insert_dictated_text)
        self.voice_hud.need_whisper_download.connect(self.on_voice_hotkey)
        self.voice_hud.open_commands_settings_requested.connect(self.on_open_commands_settings)

        # Popup -> Main Window
        self.popup.open_main_requested.connect(self.on_popup_open_main)
        self.popup.replace_requested.connect(self.hotkey_service.paste_text)

        # Main Window -> Tray, Popup, Voice HUD & Settings
        self.main_window.ui_language_changed.connect(self.tray.retranslate)
        self.main_window.theme_changed.connect(self.on_theme_changed)
        self.main_window.hotkeys_changed.connect(self.on_hotkeys_changed)
        self.main_window.free_vram_requested.connect(lambda: self.on_free_vram(notify=True, global_force=False))
        self.main_window.global_free_vram_requested.connect(lambda: self.on_free_vram(notify=True, global_force=True))
        self.main_window.global_dictate_hud_requested.connect(self.on_open_global_dictate_toolbar)
        self.main_window.exit_app_requested.connect(self.exit_app)

        # Tray -> Actions
        self.tray.show_main_requested.connect(self.show_main)
        self.tray.voice_requested.connect(self.on_voice_hotkey)
        self.tray.global_dictate_requested.connect(self.on_open_global_dictate_toolbar)
        self.tray.ocr_requested.connect(self.main_window.start_screen_ocr)
        self.tray.open_settings_requested.connect(self.main_window.open_settings)
        self.tray.free_vram_requested.connect(lambda: self.on_free_vram(notify=True, global_force=False))
        self.tray.global_free_vram_requested.connect(lambda: self.on_free_vram(notify=True, global_force=True))
        self.tray.clear_cache_requested.connect(self.on_clear_cache)
        self.tray.exit_requested.connect(self.exit_app)

    def check_vram_idle_timeout(self):
        timeout_min = int(config.get("vram_timeout_minutes", 15) or 0)
        if timeout_min <= 0:
            return
        if (
            self.main_window.voice_controller.is_recording
            or self.voice_hud.voice_controller.is_recording
            or self.main_window.active_workers_count > 0
        ):
            return

        now = time.time()
        limit_sec = timeout_min * 60
        last_times = [
            t for t in (
                nllb_translator.last_activity_time,
                lmstudio_translator.last_activity_time,
                speech_engine.last_activity_time,
            ) if t > 0
        ]
        if not last_times:
            return
        most_recent = max(last_times)
        if (now - most_recent) >= limit_sec:
            print(f"[VRAM] Неактивность {timeout_min} мин — автовыгрузка моделей из памяти...")
            self.on_free_vram(notify=False)
            nllb_translator.last_activity_time = 0.0
            lmstudio_translator.last_activity_time = 0.0
            speech_engine.last_activity_time = 0.0

    def on_free_vram(self, notify: bool = True, global_force: bool = False) -> str:
        nllb_translator.unload_model()
        speech_engine.unload_model()
        _, msg = free_all_vram(global_force=global_force)
        self.main_window.on_vram_cleaned_feedback(msg)
        self.main_window.check_backends_status()
        if notify:
            self.tray.notify("Local Translator", msg)
        return msg

    def on_theme_changed(self):
        apply_global_app_theme(is_dark_mode())
        self.popup.apply_theme()
        self.voice_hud.apply_theme()
        self.tray.apply_theme()

    def on_clear_cache(self):
        lmstudio_translator.clear_cache()
        nllb_translator.clear_cache()
        self.tray.notify("Local Translator", tr("tray_cache_cleared"))

    def on_hotkeys_changed(self):
        enabled = config.get("hotkeys_enabled", True)
        hk_trans = config.get("hotkey_translate", "<ctrl>+q")
        hk_repl = config.get("hotkey_replace", "<ctrl>+<shift>+q")
        hk_ocr = config.get("hotkey_ocr", "<ctrl>+<shift>+s")
        hk_layout = config.get("hotkey_layout", "<pause>")
        hk_layout_trans = config.get("hotkey_layout_translate", "<ctrl>+<shift>+r")
        hk_voice = config.get("hotkey_voice", "<ctrl>+<shift>+m")
        hk_gdict = config.get("hotkey_global_dictate", "<ctrl>+<shift>+<space>")
        self.hotkey_service.update_hotkeys(
            enabled, hk_trans, hk_repl, hk_ocr, hk_layout, hk_layout_trans, hk_voice, hk_gdict
        )
        self.tray.retranslate()
        self.voice_hud.apply_theme()

    def on_open_global_dictate_toolbar(self):
        """Open the floating non-activating dictation bar ready for MS Word / document work."""
        if self.voice_hud.isVisible() and not self.voice_hud.voice_controller.is_recording:
            self.voice_hud.close_hud()
            return
        self.voice_hud.show_toolbar_idle()

    def on_open_commands_settings(self):
        self.main_window.open_settings(initial_tab="commands")
        self.voice_hud.apply_theme()

    def on_hud_tokens_ready(self, tokens: list, target_hwnd: int):
        execute_tokens_in_external_app(tokens, int(target_hwnd or 0), self.hotkey_service)

    def on_global_dictate_hotkey(self, target_hwnd=0):
        if self.main_window.voice_controller.is_recording:
            self.main_window.voice_controller.stop_recording(cancel=False)
            return
        self.voice_hud.toggle_session(int(target_hwnd or 0))

    def on_voice_hotkey(self):
        if not self.main_window.isVisible() or self.main_window.isMinimized():
            self.main_window.showNormal()
        self.main_window.activateWindow()
        self.main_window.raise_()
        self.main_window.toggle_voice_input()

    def on_hotkey_translate(self, text: str):
        if config.get("fix_layout_on_translate", True):
            from app.layout_converter import is_probably_wrong_layout
            is_wrong, fixed, _ = is_probably_wrong_layout(text)
            if is_wrong and fixed != text:
                self.popup.show_at_cursor(fixed, original_mistyped=text)
                return
        self.popup.show_at_cursor(text)

    def on_hotkey_replace(self, text: str):
        if config.get("fix_layout_on_translate", True):
            from app.layout_converter import is_probably_wrong_layout
            is_wrong, fixed, _ = is_probably_wrong_layout(text)
            if is_wrong and fixed != text:
                text = fixed

        engine = config.get("engine", "nllb")
        try:
            if engine == "lmstudio":
                res, _, _ = lmstudio_translator.translate(text)
            else:
                res, _ = nllb_translator.translate(text)
            if res:
                self.hotkey_service.paste_text(res)
        except Exception as e:
            print(f"[Replace Error] {e}")

    def on_hotkey_layout_switch(self, text: str):
        """Punto Switcher behavior: convert selected text layout in-place (Pause)."""
        from app.layout_converter import toggle_layout
        converted = toggle_layout(text)
        if converted != text:
            self.hotkey_service.paste_text(converted)

    def on_hotkey_layout_translate(self, text: str):
        """Convert layout and open translation popup (Ctrl+Shift+R)."""
        from app.layout_converter import toggle_layout
        converted = toggle_layout(text)
        self.popup.show_at_cursor(converted, original_mistyped=text if converted != text else None)

    def on_popup_open_main(self):
        text = self.popup.original_text
        self.main_window.showNormal()
        self.main_window.activateWindow()
        if text:
            self.main_window.set_source_text(text)

    def show_main(self):
        if self.main_window.isVisible() and not self.main_window.isMinimized():
            self.main_window.hide()
        else:
            self.main_window.showNormal()
            self.main_window.activateWindow()

    def exit_app(self):
        from app.audio_devices import recording_output_muter
        recording_output_muter.restore()
        tts_service.stop()
        if self.main_window.voice_controller.is_recording:
            self.main_window.voice_controller.stop_recording(cancel=True)
        if self.voice_hud.voice_controller.is_recording:
            self.voice_hud.cancel_session()
        self.voice_hud._phrase_worker.stop_worker()
        self.vram_timer.stop()
        self.hotkey_service.stop()
        self.tray.hide()
        # Cleanly stop any managed background llama-server process
        from app.local_models import _stop_managed_llama_server
        _stop_managed_llama_server()
        self.app.quit()


_instance_mutex = None


def check_single_instance() -> bool:
    """Ensure only one instance of Local Translator runs at a time."""
    global _instance_mutex
    import ctypes
    mutex_name = "LocalTranslator_Global_Mutex_Instance_Unique"
    _instance_mutex = ctypes.windll.kernel32.CreateMutexW(None, False, mutex_name)
    last_error = ctypes.windll.kernel32.GetLastError()
    if last_error == 183:  # ERROR_ALREADY_EXISTS
        return False
    return True


def install_crash_logger():
    """
    Prevent PyQt6 from calling qFatal()/abort() on unhandled Python exceptions in Qt slots,
    and record full tracebacks to app.log for easy diagnostics.
    """
    import traceback
    import threading
    from app.config import get_appdata_dir, APP_DIR, is_dir_writable

    log_dir = APP_DIR if is_dir_writable(APP_DIR) else get_appdata_dir()
    log_path = os.path.join(log_dir, "local_translator.log")

    def _write_err(prefix: str, exc_type, exc_value, exc_tb):
        try:
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            tb_txt = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
            msg = f"[{ts}] {prefix}\n{tb_txt}\n"
            print(msg, file=sys.stderr)
            with open(log_path, "a", encoding="utf-8") as fp:
                fp.write(msg)
        except Exception:
            pass

    sys.excepthook = lambda et, ev, tb: _write_err("UNHANDLED EXCEPTION", et, ev, tb)
    threading.excepthook = lambda args: _write_err(
        f"THREAD EXCEPTION ({getattr(args.thread, 'name', 'worker')})",
        args.exc_type,
        args.exc_value,
        args.exc_traceback,
    )


def main():
    install_crash_logger()
    if not check_single_instance():
        print("[Local Translator] Приложение уже запущено. Вторая копия не будет открыта.")
        sys.exit(0)

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LocalTranslator.Translator.App.1")
        except Exception:
            pass

    os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "1"
    app = QApplication(sys.argv)
    app.setApplicationName(f"Local Translator v{APP_VERSION}")
    apply_global_app_theme(is_dark_mode())

    icon_candidates = [
        os.path.join(APP_DIR, "images", "icon.ico"),
        os.path.join(getattr(sys, "_MEIPASS", APP_DIR), "images", "icon.ico"),
    ]
    app_icon = None
    for cand in icon_candidates:
        if os.path.exists(cand):
            app_icon = QIcon(cand)
            break
    if not app_icon or app_icon.isNull():
        app_icon = QIcon(create_tray_pixmap())

    app.setWindowIcon(app_icon)

    manager = ApplicationManager(app)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
