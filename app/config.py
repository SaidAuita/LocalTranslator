import json
import os
import sys
import socket
import string
from typing import Dict, Any, List, Optional

from app.languages_data import LANGUAGES, get_nllb_code, get_language_info, get_display_name

APP_VERSION = "1.5.11"

DEFAULT_CONFIG: Dict[str, Any] = {
    "engine": "compare",  # "nllb" | "lmstudio" | "compare"
    "source_lang": "auto",
    "target_lang": "auto",
    "recent_source_langs": ["ru", "en"],
    "recent_target_langs": ["ru", "en"],
    "models_root_dir": "",  # "" = auto-detect across drives & app dir
    "nllb_model_path": "models/nllb-200-distilled-1.3B-ct2-int8",
    "device": "auto",  # "cuda" | "cpu" | "auto"
    "compute_type": "int8_float16",  # "int8", "float16", "int8_float16"
    "lm_studio_url": "http://127.0.0.1:1234/v1",
    "lm_studio_model": "",
    "lm_studio_temperature": 0.2,
    "local_model_backend": "auto",  # "auto" | "lmstudio" | "ollama" | "custom"
    "auto_start_local_server": True,
    "vram_timeout_minutes": 15,  # 0 = never auto-unload, >0 = unload LLM/STT after N min idle
    "llm_max_vram_pct": 80,  # Max % of total GPU VRAM allowed for GGUF full offload (0 = unlimited, 70/80/90 = smart cap)
    "stt_model_size": "turbo",  # "turbo" (~809MB) | "small" (~465MB) | "base" (~145MB)
    "stt_device": "auto",  # "auto" (GPU if free VRAM >= threshold + cuDNN 9, else CPU) | "cpu" | "cuda"
    "stt_min_free_vram_mb": 2500,  # minimum free VRAM (MB) required for Whisper auto-GPU
    "stt_mic_device": "",  # "" = system default microphone
    "stt_mic_gain": 1.0,  # 0.5 (50%) .. 3.0 (300%) microphone input gain multiplier
    "audio_output_device": "",  # "" = system default playback device
    "audio_output_volume": 80,  # 0 .. 100 playback / TTS output volume percent
    "stt_mute_output_on_record": True,  # temporarily mute playback device while dictating to prevent headphone echo
    "stt_noise_filter": True,  # 85 Hz high-pass filter & soft noise gate for laptop fans
    "stt_agc": True,  # automatic gain normalization for quiet microphones
    "stt_hotwords": "",  # custom vocabulary / terms passed to Whisper hotwords
    "cudnn_dll_dir": "",  # cached path to discovered or downloaded cuDNN 9 DLLs
    "stt_auto_stop_silence": True,  # stop automatically on pause like smartphone voice input
    "stt_silence_seconds": 1.8,
    "stt_live_preview": True,
    "stt_auto_translate": True,
    "hotkeys_enabled": True,
    "hotkey_translate": "<ctrl>+q",
    "hotkey_replace": "<ctrl>+<shift>+q",
    "hotkey_ocr": "<ctrl>+<shift>+s",
    "hotkey_layout": "<pause>",
    "hotkey_layout_translate": "<ctrl>+<shift>+r",
    "hotkey_voice": "<ctrl>+<shift>+m",
    "hotkey_global_dictate": "<ctrl>+<shift>+<space>",
    "global_dictate_translate": False,
    "global_dictate_autostop": False,  # False = continuous live stream into document until Stop; True = single phrase auto-stop
    "global_dictate_keep_open": True,  # Keep floating HUD open after dictation for multi-phrase document work
    "global_dictate_method": "unicode",  # "unicode" (Win32 SendInput KEYEVENTF_UNICODE, preserves clipboard) | "clipboard" (Ctrl+V)
    "voice_commands_enabled": True,  # Voice formatting commands ("команда новая строка / заголовок / список")
    "auto_newline_after_heading": True,  # Automatically insert Enter after dictating a Heading
    "voice_command_trigger": "",  # "" = auto from UI language ("команда" / "command" / etc.), or custom word(s)
    "voice_command_phrases": {},  # Custom per-action comma-separated phrases overriding language preset
    "fix_layout_on_translate": True,
    "auto_copy_translation": False,
    "close_popup_on_copy": True,
    "proxy": "",
    "dark_mode": True,
    "ui_language": "ru",  # "en", "ru", "de", "fr", "es", "it", "zh", "ja", "uk", "tr", "pl", "pt"
    "start_minimized": False,
    "minimize_to_tray": True,
    "first_run_completed": False,
}

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_appdata_dir() -> str:
    """Return per-user writable data directory (%APPDATA%/LocalTranslator)."""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "LocalTranslator")
    os.makedirs(path, exist_ok=True)
    return path


def get_localappdata_dir() -> str:
    """Return per-user local data directory (%LOCALAPPDATA%/LocalTranslator)."""
    base = os.environ.get("LOCALAPPDATA") or get_appdata_dir()
    path = os.path.join(base, "LocalTranslator")
    os.makedirs(path, exist_ok=True)
    return path


def is_dir_writable(path: str) -> bool:
    """Check whether a directory exists and can be written to without elevation."""
    try:
        if not os.path.isdir(path):
            return False
        probe = os.path.join(path, f".write_test_{os.getpid()}")
        with open(probe, "w", encoding="utf-8") as fp:
            fp.write("ok")
        os.remove(probe)
        return True
    except Exception:
        return False


def get_windows_drives() -> List[str]:
    """Return list of existing drive roots on Windows (e.g. ['C:\\', 'D:\\', 'X:\\'])."""
    if sys.platform != "win32":
        return ["/"]
    drives = []
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if os.path.exists(root):
            drives.append(root)
    return drives


def get_candidate_model_roots() -> List[str]:
    """
    Build prioritized list of directories where models (NLLB, Whisper) might live,
    including custom moved folders across all drives (C:..Z:).
    """
    roots: List[str] = []

    def _add(p: Optional[str]):
        if p:
            norm = os.path.normpath(p)
            if norm not in roots:
                roots.append(norm)

    # 1. Explicit user setting
    try:
        custom = config.get("models_root_dir", "") if "config" in globals() else ""
        if custom:
            _add(custom)
    except Exception:
        pass

    # 2. Portable / project models folder next to app
    _add(os.path.join(APP_DIR, "models"))
    # Parent project models folder (when running from dist/LocalTranslator)
    parent_dir = os.path.dirname(os.path.dirname(APP_DIR))
    if os.path.isdir(os.path.join(parent_dir, "models")):
        _add(os.path.join(parent_dir, "models"))

    # 3. Standard user localappdata models folder
    _add(os.path.join(get_localappdata_dir(), "models"))

    # 4. Scan common model directories across all mounted drives (X:, D:, Z:, E:, etc.)
    common_rel_dirs = [
        "Models_Translator",
        os.path.join("LocalTranslator", "models"),
        os.path.join("Models", "LocalTranslator"),
        "Models",
        "models",
        os.path.join("AI", "Models"),
    ]
    for drive in get_windows_drives():
        for rel in common_rel_dirs:
            cand = os.path.join(drive, rel)
            if os.path.isdir(cand):
                _add(cand)

    return roots


def find_existing_model_folder(subfolder_name: str, marker_file: str = "model.bin") -> Optional[str]:
    """Search all candidate model roots for an already-downloaded model directory."""
    for root in get_candidate_model_roots():
        cand = os.path.join(root, subfolder_name)
        marker = os.path.join(cand, marker_file)
        if os.path.isdir(cand) and os.path.isfile(marker) and os.path.getsize(marker) > 1024:
            return cand
        # Also check if root itself is the model folder
        direct_marker = os.path.join(root, marker_file)
        if os.path.basename(root).lower() == subfolder_name.lower() and os.path.isfile(direct_marker):
            return root
    return None


def get_effective_models_root() -> str:
    """
    Return the active writable root folder for storing/downloading NLLB & Whisper models.
    Respects user's custom drive selection, existing non-empty models dir, or LocalAppData.
    """
    custom = config.get("models_root_dir", "").strip()
    if custom:
        try:
            os.makedirs(custom, exist_ok=True)
            if is_dir_writable(custom):
                return os.path.abspath(custom)
        except Exception:
            pass

    # If APP_DIR/models already exists (e.g. portable / dev junction) or APP_DIR is portable
    app_models = os.path.join(APP_DIR, "models")
    if os.path.isdir(app_models) and is_dir_writable(app_models):
        return os.path.realpath(app_models)

    # Check if NLLB already exists on another drive and its parent is writable
    existing_nllb = find_existing_model_folder("nllb-200-distilled-1.3B-ct2-int8")
    if existing_nllb:
        parent = os.path.realpath(os.path.dirname(existing_nllb))
        if is_dir_writable(parent):
            return parent

    if is_dir_writable(APP_DIR) and not APP_DIR.lower().startswith(os.environ.get("PROGRAMFILES", "C:\\Program Files").lower()):
        os.makedirs(app_models, exist_ok=True)
        if is_dir_writable(app_models):
            return app_models

    fallback = os.path.join(get_localappdata_dir(), "models")
    os.makedirs(fallback, exist_ok=True)
    return fallback


def resolve_nllb_model_dir() -> str:
    """Resolve the path to NLLB-200 1.3B model, auto-discovering across drives if moved."""
    subfolder = "nllb-200-distilled-1.3B-ct2-int8"
    cfg_path = config.get("nllb_model_path", f"models/{subfolder}")

    # 1. Check explicitly configured path
    if cfg_path:
        abs_cfg = cfg_path if os.path.isabs(cfg_path) else os.path.join(APP_DIR, cfg_path)
        if os.path.isfile(os.path.join(abs_cfg, "model.bin")):
            return os.path.realpath(os.path.abspath(abs_cfg))

    # 2. Auto-discover across all candidate roots and drives
    found = find_existing_model_folder(subfolder, "model.bin")
    if found:
        return os.path.realpath(found)

    # 3. Default target under effective models root (for downloading)
    return os.path.join(get_effective_models_root(), subfolder)


def is_port_listening(host: str, port: int, timeout: float = 0.25) -> bool:
    """Check if a specific host and port is reachable."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            return s.connect_ex((host, port)) == 0
    except Exception:
        return False


def get_default_proxy() -> str:
    """Detect if local proxy (Happ / v2ray / clash) is currently listening."""
    for port in (10808, 10809, 7890):
        if is_port_listening("127.0.0.1", port, timeout=0.08):
            return f"http://127.0.0.1:{port}"
    return os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY") or ""


def resolve_config_file_path(config_file: str = "config.json") -> str:
    """
    Determine where config.json should be read/written:
    - Portable mode: if portable.flag or config.json exists in APP_DIR and APP_DIR is writable.
    - Standard installed mode: %APPDATA%/LocalTranslator/config.json.
    """
    if os.path.isabs(config_file):
        return config_file

    local_cfg = os.path.join(APP_DIR, config_file)
    portable_flag = os.path.join(APP_DIR, "portable.flag")

    if os.path.exists(portable_flag) and is_dir_writable(APP_DIR):
        return local_cfg

    if not getattr(sys, "frozen", False) and is_dir_writable(APP_DIR):
        # Development mode in source tree
        return local_cfg

    if os.path.exists(local_cfg) and is_dir_writable(APP_DIR):
        return local_cfg

    return os.path.join(get_appdata_dir(), config_file)


class ConfigManager:
    def __init__(self, config_file: str = "config.json"):
        self.config_file = resolve_config_file_path(config_file)
        self.data: Dict[str, Any] = dict(DEFAULT_CONFIG)

        # Auto-detect system UI language on fresh install (Russian for CIS locales, else English)
        try:
            import locale
            sys_loc = (locale.getdefaultlocale()[0] or "").lower()
            if any(k in sys_loc for k in ("ru", "be", "kk")):
                self.data["ui_language"] = "ru"
            elif "uk" in sys_loc:
                self.data["ui_language"] = "uk"
        except Exception:
            pass

        detected_proxy = get_default_proxy()
        if detected_proxy:
            self.data["proxy"] = detected_proxy

        self.load()

    def load(self) -> None:
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                    if isinstance(saved, dict):
                        self.data.update(saved)
            except Exception as e:
                print(f"[Config] Error loading {self.config_file}: {e}")

    def save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.config_file), exist_ok=True)
            with open(self.config_file, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[Config] Error saving {self.config_file}: {e}")

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self.data[key] = value
        self.save()


# Global singleton instance
config = ConfigManager()
