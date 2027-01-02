"""
Centralized Theme Engine (Dark & Light Mode) + Live Audio Waveform Widget.
Provides instant on-the-fly theme switching, high-contrast checkboxes,
and smooth real-time sound wave visualization.
"""
import os
from typing import Dict, List
from PyQt6.QtCore import Qt, QRectF, QSize
from PyQt6.QtWidgets import (
    QWidget, QApplication, QStyleFactory, QComboBox, QListView,
    QStyledItemDelegate, QStyle
)
from PyQt6.QtGui import QPainter, QColor, QBrush, QPaintEvent, QPalette, QFont

from app.config import config, get_appdata_dir, APP_DIR, is_dir_writable


def _ensure_checkbox_tick_svg() -> str:
    """Create a crisp white checkmark SVG icon once and return forward-slash path for Qt QSS."""
    base_dir = get_appdata_dir() if not is_dir_writable(APP_DIR) else get_appdata_dir()
    svg_path = os.path.join(base_dir, "checkbox_tick_v15.svg")
    if not os.path.isfile(svg_path):
        svg_xml = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
            '<path fill="none" stroke="#ffffff" stroke-width="2.4" '
            'stroke-linecap="round" stroke-linejoin="round" d="M3.2 8.4L6.6 11.8L12.8 4.5"/>'
            "</svg>"
        )
        try:
            with open(svg_path, "w", encoding="utf-8") as fp:
                fp.write(svg_xml)
        except Exception:
            return ""
    return svg_path.replace("\\", "/")


def is_dark_mode() -> bool:
    return bool(config.get("dark_mode", True))


def get_palette(dark: bool = True) -> Dict[str, str]:
    if dark:
        return {
            "win_bg": "#0f1117",
            "dlg_bg": "#151821",
            "card_bg": "#171a24",
            "card_border": "#282e3d",
            "input_bg": "#10121a",
            "input_dlg_bg": "#202534",
            "input_border": "#363e52",
            "text_main": "#f1f5f9",
            "text_sub": "#cbd5e1",
            "text_muted": "#94a3b8",
            "text_dim": "#64748b",
            "tool_bg": "#1f2433",
            "tool_hover": "#2d3448",
            "tool_border": "#363e52",
            "tool_text": "#e2e8f0",
            "tab_bg": "#1a1e2a",
            "tab_hover": "#252b3b",
            "tab_text": "#94a3b8",
            "cb_bg": "#1c2230",
            "cb_border": "#7c8ba1",
            "scroll_track": "#11131a",
            "scroll_thumb": "#334155",
            "status_bg": "#12141c",
            "status_border": "#202431",
            "popup_bg": "#191c26",
            "popup_border": "#2f3647",
            "voice_bg": "#1a1826",
            "voice_border": "#e11d48",
            "voice_text": "#fda4af",
            "undo_bg": "#132337",
            "undo_border": "#0284c7",
            "undo_text": "#7dd3fc",
            "banner_bg": "#1e1b4b",
            "banner_border": "#4338ca",
            "banner_text": "#c7d2fe",
            "quick_active_bg": "#1e3a8a",
            "quick_active_text": "#93c5fd",
            "quick_idle_bg": "#171a23",
            "quick_idle_text": "#94a3b8",
            "quick_idle_border": "#2d3345",
        }
    else:
        return {
            "win_bg": "#f1f5f9",
            "dlg_bg": "#f8fafc",
            "card_bg": "#ffffff",
            "card_border": "#cbd5e1",
            "input_bg": "#ffffff",
            "input_dlg_bg": "#ffffff",
            "input_border": "#94a3b8",
            "text_main": "#0f172a",
            "text_sub": "#1e293b",
            "text_muted": "#475569",
            "text_dim": "#64748b",
            "tool_bg": "#f1f5f9",
            "tool_hover": "#e2e8f0",
            "tool_border": "#cbd5e1",
            "tool_text": "#1e293b",
            "tab_bg": "#e2e8f0",
            "tab_hover": "#cbd5e1",
            "tab_text": "#334155",
            "cb_bg": "#ffffff",
            "cb_border": "#64748b",
            "scroll_track": "#e2e8f0",
            "scroll_thumb": "#94a3b8",
            "status_bg": "#e2e8f0",
            "status_border": "#cbd5e1",
            "popup_bg": "#ffffff",
            "popup_border": "#94a3b8",
            "voice_bg": "#fff1f2",
            "voice_border": "#e11d48",
            "voice_text": "#be123c",
            "undo_bg": "#e0f2fe",
            "undo_border": "#0284c7",
            "undo_text": "#0369a1",
            "banner_bg": "#eef2ff",
            "banner_border": "#6366f1",
            "banner_text": "#312e81",
            "quick_active_bg": "#2563eb",
            "quick_active_text": "#ffffff",
            "quick_idle_bg": "#ffffff",
            "quick_idle_text": "#334155",
            "quick_idle_border": "#cbd5e1",
        }


def get_checkbox_qss(p: Dict[str, str]) -> str:
    tick_url = _ensure_checkbox_tick_svg()
    img_rule = f'image: url("{tick_url}");' if tick_url else ""
    return f"""
        QCheckBox {{
            color: {p['text_sub']};
            font-size: 12px;
            spacing: 8px;
        }}
        QCheckBox:disabled {{
            color: {p['text_dim']};
        }}
        QCheckBox::indicator {{
            width: 17px;
            height: 17px;
            border-radius: 4px;
            border: 2px solid {p['cb_border']};
            background-color: {p['cb_bg']};
        }}
        QCheckBox::indicator:hover {{
            border-color: #3b82f6;
        }}
        QCheckBox::indicator:checked {{
            background-color: #2563eb;
            border: 2px solid #2563eb;
            {img_rule}
        }}
        QCheckBox::indicator:checked:hover {{
            background-color: #1d4ed8;
            border-color: #1d4ed8;
        }}
    """


def get_global_app_qss(dark: bool = True) -> str:
    p = get_palette(dark)
    return f"""
        {get_checkbox_qss(p)}
        QMessageBox {{
            background-color: {p['dlg_bg']};
            color: {p['text_main']};
        }}
        QMessageBox QLabel {{
            color: {p['text_main']};
            font-size: 13px;
            background: transparent;
        }}
        QMessageBox QPushButton {{
            background-color: #2563eb;
            color: #ffffff;
            border: 1px solid #3b82f6;
            border-radius: 6px;
            padding: 6px 18px;
            min-width: 80px;
            font-size: 12px;
            font-weight: 600;
        }}
        QMessageBox QPushButton:hover {{
            background-color: #1d4ed8;
        }}
        QToolTip {{
            background-color: {p['card_bg']};
            color: {p['text_main']};
            border: 1px solid #3b82f6;
            border-radius: 5px;
            padding: 5px 8px;
            font-size: 12px;
        }}
    """


def apply_global_app_theme(dark: bool = True):
    """
    Apply Fusion style + synchronized QPalette + global QSS so Windows 11 native dark/light OS theme
    never paints black popup containers behind Light-mode QComboBox dropdown lists!
    """
    app = QApplication.instance()
    if not app:
        return

    if getattr(app, "_lt_fusion_applied", False) is False:
        fusion = QStyleFactory.create("Fusion")
        if fusion is not None:
            app.setStyle(fusion)
        app._lt_fusion_applied = True

    p = get_palette(dark)
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(p["dlg_bg"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(p["text_main"]))
    pal.setColor(QPalette.ColorRole.Base, QColor(p["card_bg"]))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(p["tool_bg"]))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(p["card_bg"]))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(p["text_main"]))
    pal.setColor(QPalette.ColorRole.Text, QColor(p["text_main"]))
    pal.setColor(QPalette.ColorRole.Button, QColor(p["tool_bg"]))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(p["text_main"]))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#2563eb"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(p["text_dim"]))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(p["text_dim"]))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(p["text_dim"]))
    app.setPalette(pal)
    app.setStyleSheet(get_global_app_qss(dark))


class HoverListView(QListView):
    """QListView with deterministic cursor hover row tracking immune to Qt QSS quirks."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hovered_row: int = -1
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setUniformItemSizes(False)

    def mouseMoveEvent(self, event):
        idx = self.indexAt(event.pos())
        new_row = idx.row() if idx.isValid() else -1
        if new_row != self.hovered_row:
            self.hovered_row = new_row
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self.hovered_row != -1:
            self.hovered_row = -1
            self.viewport().update()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self.hovered_row = -1
        super().hideEvent(event)


class ComboHoverDelegate(QStyledItemDelegate):
    """
    Custom high-contrast item delegate for QComboBox & QCompleter popups.
    Uses HoverListView.hovered_row so mouse hover highlights rows reliably in every theme.
    """

    def __init__(self, view: HoverListView, combo: QComboBox = None):
        super().__init__(view)
        self._view = view
        self._combo = combo

    def sizeHint(self, option, index) -> QSize:
        sh = super().sizeHint(option, index)
        kind = index.data(Qt.ItemDataRole.AccessibleDescriptionRole)
        if kind == "separator":
            return QSize(sh.width(), 7)
        return QSize(sh.width(), max(28, sh.height() + 6))

    def paint(self, painter: QPainter, option, index):
        kind = index.data(Qt.ItemDataRole.AccessibleDescriptionRole)
        dark = is_dark_mode()
        p = get_palette(dark)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(option.rect)

        painter.fillRect(rect, QColor(p["card_bg"]))

        if kind == "separator":
            painter.setPen(QColor(p["card_border"]))
            y = int(rect.center().y())
            painter.drawLine(int(rect.left() + 8), y, int(rect.right() - 8), y)
            painter.restore()
            return

        row = index.row()
        is_hov = (row == getattr(self._view, "hovered_row", -1)) or bool(option.state & QStyle.StateFlag.State_MouseOver)
        if self._combo is not None:
            is_active_choice = (row == self._combo.currentIndex())
        else:
            is_active_choice = bool(option.state & QStyle.StateFlag.State_Selected)

        inner = rect.adjusted(3.0, 1.5, -3.0, -1.5)
        if is_hov and is_active_choice:
            bg_col = QColor("#1d4ed8")
            fg_col = QColor("#ffffff")
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(bg_col))
            painter.drawRoundedRect(inner, 5.0, 5.0)
        elif is_hov:
            bg_col = QColor("#1e3a8a") if dark else QColor("#dbeafe")
            fg_col = QColor("#ffffff") if dark else QColor("#1e3a8a")
            painter.setPen(QColor("#3b82f6"))
            painter.setBrush(QBrush(bg_col))
            painter.drawRoundedRect(inner, 5.0, 5.0)
        elif is_active_choice:
            bg_col = QColor("#2563eb")
            fg_col = QColor("#ffffff")
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(bg_col))
            painter.drawRoundedRect(inner, 5.0, 5.0)
        else:
            fg_col = QColor(p["text_main"])

        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        font = QFont(option.font)
        if is_active_choice:
            font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(fg_col)

        text_rect = inner.adjusted(8.0, 0.0, -8.0, 0.0)
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            text,
        )
        painter.restore()


def install_combo_hover_view(combo: QComboBox) -> QComboBox:
    """Attach HoverListView + ComboHoverDelegate so cursor movement highlights rows smoothly."""
    lv = HoverListView(combo)
    combo.setView(lv)
    lv.setItemDelegate(ComboHoverDelegate(lv, combo=combo))
    return combo


def get_main_window_qss(dark: bool = True) -> str:
    p = get_palette(dark)
    mic_idle_bg = "#1b2838" if dark else "#e0f2fe"
    mic_idle_fg = "#38bdf8" if dark else "#0369a1"
    mic_idle_hover_bg = "#0c4a6e" if dark else "#0284c7"
    return f"""
        QMainWindow {{
            background-color: {p['win_bg']};
        }}
        QWidget {{
            color: {p['text_main']};
            font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
        }}
        {get_checkbox_qss(p)}
        QFrame#card {{
            background-color: {p['card_bg']};
            border: 1px solid {p['card_border']};
            border-radius: 10px;
        }}
        QTextEdit {{
            background-color: {p['input_bg']};
            color: {p['text_main']};
            border: 1px solid {p['card_border']};
            border-radius: 8px;
            padding: 10px;
            font-size: 14px;
            line-height: 1.5;
        }}
        QTextEdit:focus {{
            border: 1px solid #3b82f6;
        }}
        QComboBox {{
            background-color: {p['input_dlg_bg']};
            color: {p['text_main']};
            border: 1px solid {p['input_border']};
            border-radius: 6px;
            padding: 4px 6px;
            font-size: 12px;
            font-weight: 500;
        }}
        QComboBox:hover {{
            border-color: #3b82f6;
        }}
        QComboBox:focus, QComboBox:focus-within {{
            border: 1px solid #2563eb;
        }}
        QComboBox QLineEdit {{
            background: transparent;
            color: {p['text_main']};
            border: none;
            font-size: 12px;
            font-weight: 500;
            padding: 2px 4px;
        }}
        QComboBox::drop-down {{
            subcontrol-origin: padding;
            subcontrol-position: top right;
            width: 22px;
            border-left: none;
        }}
        QComboBox::down-arrow {{
            border-left: 4px solid transparent;
            border-right: 4px solid transparent;
            border-top: 5px solid {p['text_muted']};
            margin-right: 6px;
        }}
        QComboBox QAbstractItemView, QComboBox QListView {{
            background-color: {p['card_bg']};
            color: {p['text_main']};
            selection-background-color: #2563eb;
            selection-color: #ffffff;
            border: 1px solid #3b82f6;
            padding: 3px;
            outline: none;
            font-size: 12px;
        }}
        QPushButton#actionBtn {{
            background-color: #2563eb;
            color: #ffffff;
            border: none;
            border-radius: 6px;
            padding: 7px 16px;
            font-weight: 600;
            font-size: 13px;
        }}
        QPushButton#actionBtn:hover {{
            background-color: #1d4ed8;
        }}
        QPushButton#actionBtn:disabled {{
            background-color: #64748b;
            color: #cbd5e1;
        }}
        QPushButton#toolBtn {{
            background-color: {p['tool_bg']};
            color: {p['tool_text']};
            border: 1px solid {p['tool_border']};
            border-radius: 6px;
            padding: 5px 10px;
            font-size: 12px;
            font-weight: 500;
        }}
        QPushButton#toolBtn:hover {{
            background-color: {p['tool_hover']};
            color: {p['text_main']};
        }}
        QPushButton#micBtnIdle {{
            background-color: {mic_idle_bg};
            color: {mic_idle_fg};
            border: 1px solid #0284c7;
            border-radius: 6px;
            padding: 5px 11px;
            font-size: 12px;
            font-weight: 600;
        }}
        QPushButton#micBtnIdle:hover {{
            background-color: {mic_idle_hover_bg};
            color: #ffffff;
        }}
        QPushButton#micBtnRec {{
            background-color: #dc2626;
            color: #ffffff;
            border: 1px solid #ef4444;
            border-radius: 6px;
            padding: 5px 11px;
            font-size: 12px;
            font-weight: bold;
        }}
        QPushButton#micBtnRec:hover {{
            background-color: #b91c1c;
        }}
        QStatusBar {{
            background-color: {p['status_bg']};
            color: {p['text_muted']};
            border-top: 1px solid {p['status_border']};
        }}
    """


def get_dialog_qss(dark: bool = True) -> str:
    p = get_palette(dark)
    return f"""
        QDialog {{
            background-color: {p['dlg_bg']};
            color: {p['text_main']};
        }}
        QLabel {{
            color: {p['text_sub']};
            font-size: 12px;
            background: transparent;
        }}
        {get_checkbox_qss(p)}
        QLineEdit, QComboBox, QKeySequenceEdit {{
            background-color: {p['input_dlg_bg']};
            color: {p['text_main']};
            border: 1px solid {p['input_border']};
            border-radius: 6px;
            padding: 6px 10px;
            font-size: 12px;
        }}
        QLineEdit:focus, QComboBox:focus, QKeySequenceEdit:focus {{
            border-color: #2563eb;
        }}
        QComboBox QAbstractItemView, QComboBox QListView {{
            background-color: {p['card_bg']};
            color: {p['text_main']};
            selection-background-color: #2563eb;
            selection-color: #ffffff;
            border: 1px solid #3b82f6;
            padding: 3px;
            outline: none;
            font-size: 12px;
        }}
        QGroupBox {{
            background-color: {p['card_bg']};
            border: 1px solid {p['card_border']};
            border-radius: 8px;
            margin-top: 12px;
            font-weight: bold;
            color: {p['text_muted']};
            padding-top: 14px;
            padding-bottom: 8px;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 12px;
            padding: 0 5px;
        }}
        QTabWidget::pane {{
            background-color: {p['dlg_bg']};
            border: 1px solid {p['card_border']};
            border-radius: 8px;
            top: -1px;
        }}
        QTabBar::tab {{
            background-color: {p['tab_bg']};
            color: {p['tab_text']};
            border: 1px solid {p['card_border']};
            border-bottom: none;
            border-top-left-radius: 7px;
            border-top-right-radius: 7px;
            padding: 6px 10px;
            margin-right: 2px;
            font-size: 12px;
            font-weight: 600;
        }}
        QTabBar::tab:hover:!selected {{
            background-color: {p['tab_hover']};
            color: {p['text_main']};
        }}
        QTabBar::tab:selected {{
            background-color: #2563eb;
            color: #ffffff;
            border-color: #2563eb;
        }}
        QFrame#wizCard {{
            background-color: {p['card_bg']};
            border: 1px solid {p['card_border']};
            border-radius: 10px;
        }}
        QSlider::groove:horizontal {{
            border: none;
            height: 6px;
            background: {p['scroll_track']};
            border-radius: 3px;
        }}
        QSlider::sub-page:horizontal {{
            background: #2563eb;
            border-radius: 3px;
        }}
        QSlider::handle:horizontal {{
            background: #3b82f6;
            border: 2px solid #ffffff;
            width: 14px;
            height: 14px;
            margin: -5px 0;
            border-radius: 8px;
        }}
        QSlider::handle:horizontal:hover {{
            background: #1d4ed8;
        }}
        QScrollArea {{
            background-color: transparent;
            border: none;
        }}
        QScrollBar:vertical {{
            border: none;
            background: {p['scroll_track']};
            width: 8px;
            border-radius: 4px;
        }}
        QScrollBar::handle:vertical {{
            background: {p['scroll_thumb']};
            min-height: 24px;
            border-radius: 4px;
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0px;
        }}
        QPushButton {{
            background-color: #2563eb;
            color: #ffffff;
            border: none;
            border-radius: 6px;
            padding: 7px 14px;
            font-weight: 600;
            font-size: 12px;
        }}
        QPushButton:hover {{
            background-color: #1d4ed8;
        }}
        QPushButton:disabled {{
            background-color: {p['tool_bg']};
            color: {p['text_dim']};
            border: 1px solid {p['card_border']};
        }}
        QPushButton#secBtn {{
            background-color: {p['tool_bg']};
            color: {p['tool_text']};
            border: 1px solid {p['tool_border']};
        }}
        QPushButton#secBtn:hover {{
            background-color: {p['tool_hover']};
            color: {p['text_main']};
        }}
    """


def get_tray_menu_qss(dark: bool = True) -> str:
    p = get_palette(dark)
    return f"""
        QMenu {{
            background-color: {p['card_bg']};
            color: {p['text_main']};
            border: 1px solid {p['card_border']};
            border-radius: 8px;
            padding: 6px;
        }}
        QMenu::item {{
            padding: 6px 20px;
            border-radius: 4px;
        }}
        QMenu::item:selected {{
            background-color: #2563eb;
            color: #ffffff;
        }}
    """


class AudioWaveformWidget(QWidget):
    """
    Adobe Audition-style real-time audio waveform visualizer:
    - Calm horizontal timeline speed (~9.5s window across 148 columns)
    - Center horizontal zero-crossing axis line
    - Dual Peak (outer crisp spikes) + RMS (inner dense acoustic core) symmetric blue rendering
    - Red vertical playhead cursor line topped with a hollow circular red ring handle
    """

    def __init__(self, bar_count: int = 148, height: int = 46, parent=None):
        super().__init__(parent)
        self.column_count = max(48, bar_count)
        self._playhead_ratio = 0.82
        self._playhead_slot = max(20, int(self.column_count * self._playhead_ratio))
        self._history: List[tuple] = []  # list of (peak, rms) in 0..1
        self._speech_active = False
        self.setMinimumSize(150, height)
        self.setFixedHeight(height)

    def reset(self):
        self._history = []
        self._speech_active = False
        self.update()

    def push_samples(self, samples: list, speech_active: bool = False):
        self._speech_active = speech_active
        if not samples:
            return
        for item in samples:
            if isinstance(item, (tuple, list)) and len(item) >= 2:
                pk = min(1.0, max(0.015, float(item[0])))
                rm = min(pk, max(0.01, float(item[1])))
            else:
                pk = min(1.0, max(0.015, float(item)))
                rm = pk * 0.62
            self._history.append((pk, rm))

        # Keep up to _playhead_slot columns so once playhead reaches ~82% width,
        # the waveform scrolls smoothly to the left underneath the parked red playhead!
        if len(self._history) > self._playhead_slot:
            self._history = self._history[-self._playhead_slot :]
        self.update()

    def paintEvent(self, event: QPaintEvent):
        from PyQt6.QtGui import QPen
        from PyQt6.QtCore import QPointF

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        if w <= 8 or h <= 8:
            return

        dark = is_dark_mode()
        bg_col = QColor("#111622") if dark else QColor("#f8fafc")
        border_col = QColor("#283248") if dark else QColor("#dbe3ef")

        painter.setPen(QPen(border_col, 1.0))
        painter.setBrush(QBrush(bg_col))
        painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 7.0, 7.0)

        pad_x = 8.0
        top_margin = 9.0  # room for playhead top ring handle
        bot_margin = 4.0
        wave_top = top_margin
        wave_bot = h - bot_margin
        center_y = (wave_top + wave_bot) * 0.5
        half_amp = max(4.0, (wave_bot - wave_top) * 0.48)

        avail_w = max(20.0, w - 2.0 * pad_x)
        col_step = avail_w / float(self.column_count)

        n_hist = len(self._history)
        playhead_x = pad_x + n_hist * col_step

        # 1. Center horizontal zero-axis line (0 dB baseline)
        axis_rec_col = QColor("#254670") if dark else QColor("#93c5fd")
        axis_empty_col = QColor("#1e2638") if dark else QColor("#cbd5e1")

        if n_hist > 0:
            painter.setPen(QPen(axis_rec_col, 1.0))
            painter.drawLine(QPointF(pad_x, center_y), QPointF(playhead_x, center_y))
        if playhead_x < w - pad_x:
            painter.setPen(QPen(axis_empty_col, 1.0))
            painter.drawLine(QPointF(playhead_x, center_y), QPointF(w - pad_x, center_y))

        # 2. Symmetric Adobe Audition Dual Waveform (outer Peak spikes + inner RMS core)
        peak_col = QColor("#38bdf8") if dark else QColor("#2563eb")
        rms_col = QColor("#2563eb") if dark else QColor("#1d4ed8")
        quiet_col = QColor("#475569") if dark else QColor("#94a3b8")

        peak_pen_w = max(1.15, min(1.8, col_step * 0.58))
        rms_pen_w = max(1.4, min(2.3, col_step * 0.78))

        pen_peak = QPen(peak_col, peak_pen_w)
        pen_rms = QPen(rms_col, rms_pen_w)
        pen_quiet = QPen(quiet_col, 1.1)

        for idx, (pk, rm) in enumerate(self._history):
            x = pad_x + (idx + 0.5) * col_step
            pk_h = pk * half_amp
            rm_h = rm * half_amp

            if pk < 0.045:
                painter.setPen(pen_quiet)
                painter.drawLine(QPointF(x, center_y - 1.2), QPointF(x, center_y + 1.2))
                continue

            painter.setPen(pen_peak)
            painter.drawLine(QPointF(x, center_y - pk_h), QPointF(x, center_y + pk_h))

            if rm_h >= 1.5:
                painter.setPen(pen_rms)
                painter.drawLine(QPointF(x, center_y - rm_h), QPointF(x, center_y + rm_h))

        # 3. Red Playhead Vertical Line + Top Circular Ring Handle (matching Adobe Audition & user mockup!)
        head_col = QColor("#ef4444") if dark else QColor("#dc2626")
        ring_fill = QColor("#111622") if dark else QColor("#ffffff")
        ring_r = 3.6
        ring_cy = 5.4

        painter.setPen(QPen(head_col, 1.8))
        painter.drawLine(QPointF(playhead_x, ring_cy + ring_r), QPointF(playhead_x, h - 2.5))

        painter.setBrush(QBrush(ring_fill))
        painter.setPen(QPen(head_col, 1.9))
        painter.drawEllipse(QPointF(playhead_x, ring_cy), ring_r, ring_r)


class VuLevelMeterWidget(QWidget):
    """
    Segmented vertical mini-LED input level meter (||||||||) shown next to the Audition waveform.
    """

    def __init__(self, segments: int = 8, parent=None):
        super().__init__(parent)
        self.segments = max(5, segments)
        self._level = 0.0
        self.setFixedSize(54, 16)

    def set_level(self, level: float):
        self._level = min(1.0, max(0.0, float(level)))
        self.update()

    def reset(self):
        self._level = 0.0
        self.update()

    def paintEvent(self, event: QPaintEvent):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        w = float(self.width())
        h = float(self.height())
        dark = is_dark_mode()

        off_col = QColor("#293246") if dark else QColor("#cbd5e1")
        green_col = QColor("#22c55e") if dark else QColor("#16a34a")
        amber_col = QColor("#eab308") if dark else QColor("#d97706")
        red_col = QColor("#ef4444") if dark else QColor("#dc2626")

        gap = 2.4
        bar_w = max(2.5, (w - gap * (self.segments - 1)) / float(self.segments))
        lit_count = int(round(self._level * self.segments))
        if self._level > 0.04 and lit_count == 0:
            lit_count = 1

        for i in range(self.segments):
            x = i * (bar_w + gap)
            if i < lit_count:
                frac = (i + 1) / float(self.segments)
                if frac > 0.88:
                    col = red_col
                elif frac > 0.68:
                    col = amber_col
                else:
                    col = green_col
            else:
                col = off_col
            painter.setBrush(QBrush(col))
            painter.drawRoundedRect(QRectF(x, 1.5, bar_w, h - 3.0), 1.6, 1.6)
