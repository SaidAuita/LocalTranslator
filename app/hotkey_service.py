import os
import time
import threading
import ctypes
from ctypes import wintypes
from PyQt6.QtCore import QObject, pyqtSignal, QThread
from PyQt6.QtWidgets import QApplication
from pynput import keyboard
from pynput.keyboard import Controller, Key

# Win32 Constants
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_RETURN = 0x0D
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

user32.OpenClipboard.restype = wintypes.BOOL
user32.OpenClipboard.argtypes = [wintypes.HWND]

user32.CloseClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []

user32.EmptyClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []

user32.SetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]

user32.GetClipboardData.restype = wintypes.HANDLE
user32.GetClipboardData.argtypes = [wintypes.UINT]

user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]

user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
user32.GetClipboardSequenceNumber.argtypes = []

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetForegroundWindow.argtypes = []

user32.SetForegroundWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]

user32.IsWindow.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]

user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]

user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]

user32.SendInput.restype = wintypes.UINT
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]


def apply_win32_noactivate(hwnd: int):
    """Set WS_EX_NOACTIVATE on a floating HUD window so clicking its buttons never steals focus from MS Word!"""
    if not hwnd:
        return
    try:
        get_ex = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_ex = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        ex_style = get_ex(wintypes.HWND(hwnd), GWL_EXSTYLE)
        set_ex(wintypes.HWND(hwnd), GWL_EXSTYLE, ex_style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    except Exception as e:
        print(f"[Hotkey] WS_EX_NOACTIVATE warning: {e}")


def get_external_foreground_window() -> tuple:
    """
    If current foreground window belongs to an external application (not LocalTranslator),
    return (hwnd, window_title); otherwise return (0, "").
    """
    try:
        hwnd = int(user32.GetForegroundWindow() or 0)
        if not hwnd or not user32.IsWindow(hwnd):
            return (0, "")
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) == os.getpid():
            return (0, "")
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 255)
        title = (buf.value or "").strip()
        if title in ("Program Manager", "Windows Input Experience"):
            return (0, "")
        return (hwnd, title)
    except Exception:
        return (0, "")


def send_unicode_text_win32(text: str) -> bool:
    """
    Type Unicode text directly into the active document cursor via Win32 SendInput(KEYEVENTF_UNICODE).
    Preserves clipboard contents 100% and works regardless of active RU/EN keyboard layout.
    """
    if not text:
        return True
    try:
        # Send in clean chunks of 120 UTF-16 code units so target app message queue never overflows
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        events = []
        for ch in normalized:
            if ch == "\n":
                events.append((VK_RETURN, 0, 0))
                events.append((VK_RETURN, 0, KEYEVENTF_KEYUP))
            else:
                utf16 = ch.encode("utf-16le")
                for i in range(0, len(utf16), 2):
                    cu = int.from_bytes(utf16[i : i + 2], "little")
                    events.append((0, cu, KEYEVENTF_UNICODE))
                    events.append((0, cu, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))

        batch_size = 240
        cb_input = ctypes.sizeof(INPUT)
        for start in range(0, len(events), batch_size):
            sub = events[start : start + batch_size]
            arr = (INPUT * len(sub))()
            for idx, (vk, scan, flags) in enumerate(sub):
                arr[idx].type = INPUT_KEYBOARD
                arr[idx].u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
            sent = user32.SendInput(len(sub), arr, cb_input)
            if sent == 0:
                return False
            if start + batch_size < len(events):
                time.sleep(0.01)
        return True
    except Exception as e:
        print(f"[Hotkey] SendInput Unicode error: {e}")
        return False

kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]

kernel32.GlobalLock.restype = wintypes.LPVOID
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]

kernel32.GlobalUnlock.restype = wintypes.BOOL
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]


def pynput_to_qt(pynput_str: str) -> str:
    """Convert pynput hotkey format (e.g. '<ctrl>+<shift>+q') to Qt string ('Ctrl+Shift+Q')."""
    if not pynput_str:
        return ""
    parts = pynput_str.split("+")
    qt_parts = []
    mod_map = {
        "<ctrl>": "Ctrl",
        "<shift>": "Shift",
        "<alt>": "Alt",
        "<cmd>": "Meta",
        "<space>": "Space",
        "<enter>": "Enter",
        "<tab>": "Tab",
        "<esc>": "Esc",
        "<pause>": "Pause",
        "<break>": "Pause",
    }
    for p in parts:
        p_clean = p.strip()
        p_lower = p_clean.lower()
        if p_lower in mod_map:
            qt_parts.append(mod_map[p_lower])
        elif p_lower.startswith("<f") and p_lower.endswith(">") and p_lower[2:-1].isdigit():
            qt_parts.append(p_lower[1:-1].upper())
        else:
            qt_parts.append(p_clean.strip("<>").upper())
    return "+".join(qt_parts)


def qt_to_pynput(qt_str: str) -> str:
    """Convert Qt key sequence string (e.g. 'Ctrl+Shift+Q') to pynput string ('<ctrl>+<shift>+q')."""
    if not qt_str:
        return ""
    parts = qt_str.split("+")
    pynput_parts = []
    mod_map = {
        "ctrl": "<ctrl>",
        "control": "<ctrl>",
        "shift": "<shift>",
        "alt": "<alt>",
        "meta": "<cmd>",
        "cmd": "<cmd>",
        "win": "<cmd>",
    }
    for p in parts:
        p_clean = p.strip().lower()
        if not p_clean:
            continue
        if p_clean in mod_map:
            pynput_parts.append(mod_map[p_clean])
        elif p_clean.startswith("f") and p_clean[1:].isdigit():
            pynput_parts.append(f"<{p_clean}>")
        elif p_clean == "space":
            pynput_parts.append("<space>")
        elif p_clean in ("enter", "return"):
            pynput_parts.append("<enter>")
        elif p_clean == "tab":
            pynput_parts.append("<tab>")
        elif p_clean in ("esc", "escape"):
            pynput_parts.append("<esc>")
        elif p_clean in ("pause", "break"):
            pynput_parts.append("<pause>")
        else:
            pynput_parts.append(p_clean)
    return "+".join(pynput_parts)


def get_clipboard_text() -> str:
    """Read plain Unicode text from Windows clipboard safely."""
    try:
        app = QApplication.instance()
        if app and QThread.currentThread() == app.thread():
            cb = app.clipboard()
            if cb:
                text = cb.text()
                if text:
                    return text
    except Exception:
        pass

    try:
        opened = False
        for _ in range(10):
            if user32.OpenClipboard(None):
                opened = True
                break
            time.sleep(0.02)

        if not opened:
            return ""

        try:
            if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                return ""
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                text = ctypes.c_wchar_p(ptr).value or ""
            finally:
                kernel32.GlobalUnlock(handle)
            return text
        finally:
            user32.CloseClipboard()
    except Exception as e:
        print(f"[Hotkey] Clipboard get error: {e}")
        return ""


def set_clipboard_text(text: str) -> bool:
    """Set plain Unicode text into Windows clipboard safely and reliably."""
    if text is None:
        text = ""

    try:
        app = QApplication.instance()
        if app and QThread.currentThread() == app.thread():
            cb = app.clipboard()
            if cb:
                cb.setText(text)
                return True
    except Exception:
        pass

    try:
        encoded = text.encode("utf-16le") + b"\x00\x00"
        opened = False
        for _ in range(10):
            if user32.OpenClipboard(None):
                opened = True
                break
            time.sleep(0.02)

        if opened:
            try:
                user32.EmptyClipboard()
                handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
                if handle:
                    ptr = kernel32.GlobalLock(handle)
                    if ptr:
                        ctypes.memmove(ptr, encoded, len(encoded))
                        kernel32.GlobalUnlock(handle)
                        user32.SetClipboardData(CF_UNICODETEXT, handle)
                        return True
            finally:
                user32.CloseClipboard()
    except Exception as e:
        print(f"[Hotkey] Clipboard set error: {e}")

    return False


class HotkeyService(QObject):
    # Signals sent to Qt Main Thread
    translate_requested = pyqtSignal(str)         # text to translate in popup
    replace_requested = pyqtSignal(str)           # text to translate & replace
    ocr_requested = pyqtSignal()                  # trigger screen snippet OCR
    layout_switch_requested = pyqtSignal(str)     # Punto Switcher: switch layout in-place
    layout_translate_requested = pyqtSignal(str)  # switch layout & translate in popup
    voice_requested = pyqtSignal()                # toggle microphone dictation in main window
    global_dictate_requested = pyqtSignal(object) # toggle global dictation HUD for active window (target_hwnd)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.keyboard_controller = Controller()
        self.listener: keyboard.GlobalHotKeys = None
        self.is_running = False
        self._copy_lock = threading.Lock()

    def start(
        self,
        hotkey_translate="<ctrl>+q",
        hotkey_replace="<ctrl>+<shift>+q",
        hotkey_ocr="<ctrl>+<shift>+s",
        hotkey_layout="<pause>",
        hotkey_layout_translate="<ctrl>+<shift>+r",
        hotkey_voice="<ctrl>+<shift>+m",
        hotkey_global_dictate="<ctrl>+<shift>+<space>",
    ):
        if self.is_running:
            self.stop()

        hotkeys_dict = {}

        def _reg(hk: str, cb, label: str):
            if hk:
                try:
                    keyboard.HotKey.parse(hk)
                    hotkeys_dict[hk] = cb
                except Exception as e:
                    print(f"[Hotkey] Некорректная комбинация для {label} '{hk}': {e}")

        _reg(hotkey_translate, self._on_hotkey_translate, "перевода")
        _reg(hotkey_replace, self._on_hotkey_replace, "замены")
        _reg(hotkey_ocr, self._on_hotkey_ocr, "OCR")
        _reg(hotkey_layout, self._on_hotkey_layout, "смены раскладки")
        _reg(hotkey_layout_translate, self._on_hotkey_layout_translate, "перевода со сменой раскладки")
        _reg(hotkey_voice, self._on_hotkey_voice, "голосового ввода")
        _reg(hotkey_global_dictate, self._on_hotkey_global_dictate, "глобальной диктовки")

        if not hotkeys_dict:
            print("[Hotkey] Нет активных горячих клавиш для регистрации.")
            return

        try:
            self.listener = keyboard.GlobalHotKeys(hotkeys_dict)
            self.listener.daemon = True
            self.listener.start()
            self.is_running = True
            print(f"[Hotkey] Зарегистрированы глобальные хоткеи: {list(hotkeys_dict.keys())}")
        except Exception as e:
            print(f"[Hotkey] Ошибка регистрации хоткеев: {e}")

    def update_hotkeys(
        self,
        enabled: bool = True,
        hotkey_translate: str = "<ctrl>+q",
        hotkey_replace: str = "<ctrl>+<shift>+q",
        hotkey_ocr: str = "<ctrl>+<shift>+s",
        hotkey_layout: str = "<pause>",
        hotkey_layout_translate: str = "<ctrl>+<shift>+r",
        hotkey_voice: str = "<ctrl>+<shift>+m",
        hotkey_global_dictate: str = "<ctrl>+<shift>+<space>",
    ):
        """Update hotkey configuration at runtime without application restart."""
        self.stop()
        if enabled:
            self.start(
                hotkey_translate,
                hotkey_replace,
                hotkey_ocr,
                hotkey_layout,
                hotkey_layout_translate,
                hotkey_voice,
                hotkey_global_dictate,
            )
        else:
            print("[Hotkey] Глобальные хоткеи отключены.")

    def _on_hotkey_ocr(self):
        self.ocr_requested.emit()

    def _on_hotkey_voice(self):
        self.voice_requested.emit()

    def _on_hotkey_global_dictate(self):
        hwnd = 0
        try:
            hwnd = int(user32.GetForegroundWindow() or 0)
        except Exception:
            hwnd = 0
        self.global_dictate_requested.emit(hwnd)

    def _on_hotkey_layout(self):
        threading.Thread(target=self._worker_layout, daemon=True).start()

    def _worker_layout(self):
        text = self._copy_selection(allow_select_all_fallback=True)
        if text:
            self.layout_switch_requested.emit(text)

    def _on_hotkey_layout_translate(self):
        threading.Thread(target=self._worker_layout_translate, daemon=True).start()

    def _worker_layout_translate(self):
        text = self._copy_selection(allow_select_all_fallback=False)
        if text:
            self.layout_translate_requested.emit(text)

    def stop(self):
        if self.listener:
            try:
                self.listener.stop()
            except Exception:
                pass
            self.listener = None
        self.is_running = False

    def _release_modifiers(self):
        for k in (Key.shift, Key.alt, Key.ctrl):
            try:
                self.keyboard_controller.release(k)
            except Exception:
                pass

    def _simulate_ctrl_key(self, char_key: str):
        self.keyboard_controller.press(Key.ctrl)
        self.keyboard_controller.press(char_key)
        time.sleep(0.025)
        self.keyboard_controller.release(char_key)
        self.keyboard_controller.release(Key.ctrl)

    def _copy_selection(self, allow_select_all_fallback: bool = False) -> str:
        """
        Simulate Ctrl+C and read grabbed text from clipboard reliably using
        Win32 clipboard sequence tracking so stale clipboard data is never mistaken for selection.
        """
        with self._copy_lock:
            seq_before = user32.GetClipboardSequenceNumber()
            time.sleep(0.06)
            self._release_modifiers()
            self._simulate_ctrl_key("c")

            grabbed = ""
            for _ in range(12):
                time.sleep(0.02)
                if user32.GetClipboardSequenceNumber() != seq_before:
                    grabbed = get_clipboard_text()
                    if grabbed:
                        break

            # Punto Switcher style fallback (Ctrl+A -> Ctrl+C) only when explicitly requested (Pause key)
            if not grabbed and allow_select_all_fallback:
                seq_before2 = user32.GetClipboardSequenceNumber()
                self._simulate_ctrl_key("a")
                time.sleep(0.03)
                self._simulate_ctrl_key("c")
                for _ in range(12):
                    time.sleep(0.02)
                    if user32.GetClipboardSequenceNumber() != seq_before2:
                        grabbed = get_clipboard_text()
                        if grabbed:
                            break

            return grabbed.strip() if grabbed else ""

    def _on_hotkey_translate(self):
        threading.Thread(target=self._worker_translate, daemon=True).start()

    def _worker_translate(self):
        text = self._copy_selection(allow_select_all_fallback=False)
        if text:
            self.translate_requested.emit(text)

    def _on_hotkey_replace(self):
        threading.Thread(target=self._worker_replace, daemon=True).start()

    def _worker_replace(self):
        text = self._copy_selection(allow_select_all_fallback=False)
        if text:
            self.replace_requested.emit(text)

    def paste_text(self, text: str, target_hwnd: int = 0):
        """Put text to clipboard, optionally restore target window focus, and simulate Ctrl+V."""
        if not text:
            return
        if target_hwnd:
            try:
                cur_fg = int(user32.GetForegroundWindow() or 0)
                if cur_fg != target_hwnd and user32.IsWindow(target_hwnd):
                    user32.SetForegroundWindow(target_hwnd)
                    time.sleep(0.045)
            except Exception:
                pass
        set_clipboard_text(text)
        time.sleep(0.05)
        self._release_modifiers()
        self._simulate_ctrl_key("v")

    def insert_dictated_text(self, text: str, target_hwnd: int = 0):
        """
        Insert dictated speech directly into the active document (MS Word, Browser, Editor).
        Uses direct Unicode keyboard injection by default (without touching clipboard),
        or Ctrl+V clipboard paste if selected in settings.
        """
        if not text:
            return
        from app.config import config

        if target_hwnd:
            try:
                cur_fg = int(user32.GetForegroundWindow() or 0)
                if cur_fg != target_hwnd and user32.IsWindow(target_hwnd):
                    user32.SetForegroundWindow(target_hwnd)
                    time.sleep(0.04)
            except Exception:
                pass

        self._release_modifiers()
        method = config.get("global_dictate_method", "unicode")
        if method == "unicode":
            if send_unicode_text_win32(text):
                return
        # Fallback or explicit clipboard mode
        set_clipboard_text(text)
        time.sleep(0.045)
        self._simulate_ctrl_key("v")
