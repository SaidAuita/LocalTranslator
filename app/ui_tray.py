from PyQt6.QtWidgets import QSystemTrayIcon, QMenu
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont
from PyQt6.QtCore import pyqtSignal
from app.config import config, APP_VERSION
from app.i18n import tr
from app.hotkey_service import pynput_to_qt
from app.theme import get_tray_menu_qss, is_dark_mode


def create_tray_pixmap() -> QPixmap:
    """Generate a clean dark-mode tray icon with 'T' symbol."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor(0, 0, 0, 0))

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    painter.setBrush(QColor(37, 99, 235))
    painter.setPen(QColor(59, 130, 246))
    painter.drawRoundedRect(4, 4, 56, 56, 14, 14)

    painter.setPen(QColor(255, 255, 255))
    font = QFont("Segoe UI", 32, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), 0x0084, "T")
    painter.end()

    return pixmap


class SystemTrayService(QSystemTrayIcon):
    show_main_requested = pyqtSignal()
    open_settings_requested = pyqtSignal()
    ocr_requested = pyqtSignal()
    voice_requested = pyqtSignal()
    global_dictate_requested = pyqtSignal()
    free_vram_requested = pyqtSignal()
    global_free_vram_requested = pyqtSignal()
    clear_cache_requested = pyqtSignal()
    exit_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setIcon(QIcon(create_tray_pixmap()))
        self.setToolTip(f"Local Translator v{APP_VERSION} • Offline AI, Voice & OCR")

        self.menu = QMenu()
        self.apply_theme()

        self.open_action = self.menu.addAction("")
        self.open_action.triggered.connect(self.show_main_requested.emit)

        self.voice_action = self.menu.addAction("")
        self.voice_action.triggered.connect(self.voice_requested.emit)

        self.global_dictate_action = self.menu.addAction("")
        self.global_dictate_action.triggered.connect(self.global_dictate_requested.emit)

        self.ocr_action = self.menu.addAction("")
        self.ocr_action.triggered.connect(self.ocr_requested.emit)

        self.menu.addSeparator()

        self.settings_action = self.menu.addAction("")
        self.settings_action.triggered.connect(self.open_settings_requested.emit)

        self.free_vram_action = self.menu.addAction("")
        self.free_vram_action.triggered.connect(self.free_vram_requested.emit)

        self.global_vram_action = self.menu.addAction("")
        self.global_vram_action.triggered.connect(self.global_free_vram_requested.emit)

        self.clear_action = self.menu.addAction("")
        self.clear_action.triggered.connect(self.clear_cache_requested.emit)

        self.menu.addSeparator()

        self.exit_action = self.menu.addAction("")
        self.exit_action.triggered.connect(self.exit_requested.emit)

        self.setContextMenu(self.menu)
        self.activated.connect(self.on_activated)
        self.retranslate()

    def apply_theme(self):
        self.menu.setStyleSheet(get_tray_menu_qss(is_dark_mode()))

    def retranslate(self):
        hk_on = bool(config.get("hotkeys_enabled", True))
        hk_voice = f"\t{pynput_to_qt(config.get('hotkey_voice', '<ctrl>+<shift>+m'))}" if hk_on else ""
        hk_gdict = f"\t{pynput_to_qt(config.get('hotkey_global_dictate', '<ctrl>+<shift>+<space>'))}" if hk_on else ""
        hk_ocr = f"\t{pynput_to_qt(config.get('hotkey_ocr', '<ctrl>+<shift>+s'))}" if hk_on else ""

        self.open_action.setText(f"🌐 {tr('tray_open')} (v{APP_VERSION})")
        self.voice_action.setText(f"🎤 {tr('tray_voice')}{hk_voice}")
        self.global_dictate_action.setText(f"🎙 {tr('tray_global_dictate')}{hk_gdict}")
        self.ocr_action.setText(f"📷 {tr('tray_ocr')}{hk_ocr}")
        self.settings_action.setText(f"⚙ {tr('tray_settings')}")
        self.free_vram_action.setText(f"🧹 {tr('tray_free_vram')}")
        self.global_vram_action.setText(f"🔥 {tr('tray_global_free_vram')}")
        self.clear_action.setText(f"🗂 {tr('tray_clear_cache')}")
        self.exit_action.setText(f"❌ {tr('tray_exit')}")

    def on_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_main_requested.emit()

    def notify(self, title: str, message: str, msec: int = 2500):
        self.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, msec)
