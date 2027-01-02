"""
Studio-Grade Real-Time Microphone Voice Input & Speech-to-Text Engine.
Uses PyQt6.QtMultimedia (WASAPI on Windows, zero external audio drivers) +
Faster-Whisper (CTranslate2 CUDA / CPU INT8) with:
- Automatic multi-drive cuDNN 9 discovery (ComfyUI, SwarmUI, Conda, DaVinci, models/cudnn9)
- Two recording modes: Auto-stop on pause (smartphone style) & Continuous manual until Stop
- DSP 85 Hz High-Pass Laptop Fan Filter + Soft Noise Gate + Smooth Automatic Gain Control (AGC)
- Custom Vocabulary / Hotwords support for technical terms & mixed speech
- Adobe Audition-style dual Peak + RMS waveform streaming
"""
import os
import re
import sys
import glob
import json
import time
import types
import queue
import threading
from typing import Optional, List, Dict, Tuple

import numpy as np
import ctranslate2
from PyQt6.QtCore import QObject, QIODevice, QTimer, pyqtSignal, QThread

if sys.platform == "win32":
    try:
        import ctypes
        # Suppress Windows system modal error popups ("Точка входа не найдена") during DLL probing
        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x8000)
    except Exception:
        pass

from app.translator_nllb import init_cuda_dlls
init_cuda_dlls()

try:
    import av  # noqa: F401
except ImportError:
    _av_shim = types.ModuleType("av")
    _av_shim.audio = types.SimpleNamespace(resampler=types.SimpleNamespace(), fifo=types.SimpleNamespace())
    _av_shim.error = types.SimpleNamespace(InvalidDataError=Exception)
    sys.modules["av"] = _av_shim

from app.config import (
    config,
    APP_DIR,
    get_windows_drives,
    get_candidate_model_roots,
    get_effective_models_root,
)
from app.model_downloader import (
    WHISPER_CATALOG,
    resolve_whisper_model_dir,
    is_whisper_model_complete,
    resolve_cudnn9_dir,
)
from app.audio_devices import recording_output_muter

HALLUCINATION_PHRASES = (
    "субтитры сделал",
    "субтитры создавал",
    "субтитры подготовил",
    "редактор субтитров",
    "корректор а.егорова",
    "продолжение следует",
    "подписывайтесь на канал",
    "ставьте лайки",
    "спасибо за просмотр",
    "thank you for watching",
    "thanks for watching",
    "subtitles by",
    "amara.org",
    "mbc 뉴스",
)

WHISPER_LANG_CODES = {
    "af", "am", "ar", "as", "az", "ba", "be", "bg", "bn", "bo", "br", "bs",
    "ca", "cs", "cy", "da", "de", "el", "en", "es", "et", "eu", "fa", "fi",
    "fo", "fr", "gl", "gu", "ha", "haw", "he", "hi", "hr", "ht", "hu", "hy",
    "id", "is", "it", "ja", "jw", "ka", "kk", "km", "kn", "ko", "la", "lb",
    "ln", "lo", "lt", "lv", "mg", "mi", "mk", "ml", "mn", "mr", "ms", "mt",
    "my", "ne", "nl", "nn", "no", "oc", "pa", "pl", "ps", "pt", "ro", "ru",
    "sa", "sd", "si", "sk", "sl", "sn", "so", "sq", "sr", "su", "sv", "sw",
    "ta", "te", "tg", "th", "tk", "tl", "tr", "tt", "uk", "ur", "uz", "vi",
    "yi", "yo", "zh", "yue",
}

_REGISTERED_DLL_DIRS = set()

# Complete coherent set of cuDNN 9 sub-libraries required from ONE single CUDA 12 directory
REQUIRED_CUDNN9_DLLS = (
    "cudnn64_9.dll",
    "cudnn_graph64_9.dll",
    "cudnn_ops64_9.dll",
    "cudnn_cnn64_9.dll",
    "cudnn_heuristic64_9.dll",
    "cudnn_engines_runtime_compiled64_9.dll",
    "cudnn_engines_precompiled64_9.dll",
)


def _register_dll_dir(path: str):
    if not path or not os.path.isdir(path):
        return
    norm = os.path.normcase(os.path.normpath(path))
    if norm in _REGISTERED_DLL_DIRS:
        return
    _REGISTERED_DLL_DIRS.add(norm)
    try:
        os.add_dll_directory(path)
        cur_path = os.environ.get("PATH", "")
        if path.lower() not in cur_path.lower():
            os.environ["PATH"] = path + ";" + cur_path
    except Exception:
        pass


def _get_dll_version_tuple(dll_path: str) -> Tuple[int, int, int, int]:
    """Read PE FileVersion (major, minor, patch, build) on Windows without loading the DLL."""
    if sys.platform != "win32" or not os.path.isfile(dll_path):
        return (0, 0, 0, 0)
    try:
        import ctypes
        ver_dll = ctypes.windll.version
        sz = ver_dll.GetFileVersionInfoSizeW(dll_path, None)
        if not sz:
            return (0, 0, 0, 0)
        buf = ctypes.create_string_buffer(sz)
        if not ver_dll.GetFileVersionInfoW(dll_path, 0, sz, buf):
            return (0, 0, 0, 0)
        ptr = ctypes.c_void_p()
        length = ctypes.c_uint()
        if not ver_dll.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return (0, 0, 0, 0)

        class _VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [
                ("dwSignature", ctypes.c_uint32),
                ("dwStrucVersion", ctypes.c_uint32),
                ("dwFileVersionMS", ctypes.c_uint32),
                ("dwFileVersionLS", ctypes.c_uint32),
            ]

        ffi = ctypes.cast(ptr, ctypes.POINTER(_VS_FIXEDFILEINFO)).contents
        return (
            int(ffi.dwFileVersionMS >> 16),
            int(ffi.dwFileVersionMS & 0xFFFF),
            int(ffi.dwFileVersionLS >> 16),
            int(ffi.dwFileVersionLS & 0xFFFF),
        )
    except Exception:
        return (0, 0, 0, 0)


def _score_cudnn9_dir(folder: str) -> int:
    """
    Validate & score a candidate cuDNN 9 folder for CTranslate2 (CUDA 12).
    Returns <= 0 if incompatible (e.g. CUDA 13 build, cuDNN 9.20+ ABI split, or incomplete DLL set),
    or positive priority score (higher = better match for CTranslate2 CUDA 12).
    """
    if not folder or not os.path.isdir(folder):
        return 0

    # 1. Must contain ALL 7 core cuDNN 9 sub-libraries in THIS single directory (no cross-folder mixing!)
    for req in REQUIRED_CUDNN9_DLLS:
        if not os.path.isfile(os.path.join(folder, req)):
            return 0

    # 2. Reject CUDA 13 environments (CTranslate2 is linked against CUDA 12: cublas64_12 / cudart64_12)
    has_cu13 = os.path.isfile(os.path.join(folder, "cublas64_13.dll")) or os.path.isfile(os.path.join(folder, "cudart64_13.dll"))
    has_cu12 = os.path.isfile(os.path.join(folder, "cublas64_12.dll")) or os.path.isfile(os.path.join(folder, "cudart64_12.dll"))
    if has_cu13 and not has_cu12:
        return 0

    # 3. Reject cuDNN 9.20+ split-graph ABI (marked by cudnn_ext64_9.dll or minor >= 15)
    # because CTranslate2 bundles cudnn64_9.dll 9.1.0.70 (compatible with cuDNN 9.1 .. 9.14 CUDA 12)
    if os.path.isfile(os.path.join(folder, "cudnn_ext64_9.dll")):
        return 0

    ver = _get_dll_version_tuple(os.path.join(folder, "cudnn_ops64_9.dll"))
    major, minor = ver[0], ver[1]
    if major != 0:
        if major != 9 or minor >= 15:
            return 0

    score = 100
    low = folder.lower()
    if "cudnn9" in low:
        score += 60  # Dedicated LocalTranslator models/cudnn9 folder
    if has_cu12:
        score += 30
    if "davinci" in low or "blackmagic" in low:
        score -= 40  # Mixed legacy CUDA 6/7/8/11 DLLs live in DaVinci Resolve folder

    # Prefer 9.1.x (exact match to CTranslate2 shim) and 9.5..9.8 (verified CUDA 12 PyTorch/NVIDIA releases)
    if major == 9 and minor == 1:
        score += 45
    elif major == 9 and 2 <= minor <= 10:
        score += 35

    return score


def discover_cudnn9_dirs() -> List[str]:
    """
    Fast multi-drive auto-discovery of CUDA-12-compatible cuDNN 9 runtime directories,
    sorted best-first so ONLY ONE coherent directory is ever loaded into the process.
    """
    scored: List[Tuple[int, str]] = []
    seen = set()

    def _check(p: str):
        if not p:
            return
        norm = os.path.normcase(os.path.normpath(p))
        if norm in seen:
            return
        seen.add(norm)
        sc = _score_cudnn9_dir(p)
        if sc > 0:
            scored.append((sc, p))

    # 1. Cached or standalone downloaded models/cudnn9
    _check(config.get("cudnn_dll_dir", ""))
    _check(resolve_cudnn9_dir())
    _check(os.path.join(get_effective_models_root(), "cudnn9"))
    _check(os.path.join(APP_DIR, "cudnn9"))
    for root in get_candidate_model_roots():
        _check(os.path.join(root, "cudnn9"))

    # 2. System NVIDIA CUDNN / CUDA 12 Toolkit
    for p in (
        os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.1\bin\12.4"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.2\bin\12.4"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.3\bin\12.6"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.5\bin\12.6"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.6\bin\12.6"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.7\bin\12.6"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.8\bin\12.8"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.8\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.6\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.4\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.2\bin"),
    ):
        _check(p)

    for g in glob.glob(os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9*\bin\12*")):
        _check(g)

    # 3. Standard Python installations (3.10 .. 3.13)
    for py_ver in ("Python310", "Python311", "Python312", "Python313"):
        for base in (
            os.path.expandvars(rf"%ProgramFiles%\{py_ver}\Lib\site-packages"),
            os.path.expandvars(rf"%LOCALAPPDATA%\Programs\Python\{py_ver}\Lib\site-packages"),
            os.path.expandvars(rf"%APPDATA%\Python\{py_ver}\site-packages"),
        ):
            _check(os.path.join(base, "nvidia", "cudnn", "bin"))
            _check(os.path.join(base, "torch", "lib"))

    # 4. Conda / Miniconda / Miniforge / Mambaforge environments
    home = os.path.expanduser("~")
    conda_roots = [
        os.path.join(home, "anaconda3"),
        os.path.join(home, "miniconda3"),
        os.path.join(home, "miniforge3"),
        os.path.join(home, "mambaforge"),
        os.path.expandvars(r"%ProgramData%\anaconda3"),
        os.path.expandvars(r"%ProgramData%\miniconda3"),
        os.path.expandvars(r"%LOCALAPPDATA%\anaconda3"),
        os.path.expandvars(r"%LOCALAPPDATA%\miniconda3"),
    ]
    for c_root in conda_roots:
        if os.path.isdir(c_root):
            _check(os.path.join(c_root, "Lib", "site-packages", "torch", "lib"))
            _check(os.path.join(c_root, "Lib", "site-packages", "nvidia", "cudnn", "bin"))
            for env_sp in glob.glob(os.path.join(c_root, "envs", "*", "Lib", "site-packages")):
                _check(os.path.join(env_sp, "torch", "lib"))
                _check(os.path.join(env_sp, "nvidia", "cudnn", "bin"))

    # 5. ComfyUI / SD_SwarmUI / SwarmUI / StabilityMatrix across mounted drives
    rel_patterns = (
        r"SD_SwarmUI\dlbackend\comfy\python_embeded\Lib\site-packages\torch\lib",
        r"SwarmUI\dlbackend\comfy\python_embeded\Lib\site-packages\torch\lib",
        r"ComfyUI*\python_embeded\Lib\site-packages\torch\lib",
        r"ComfyUI\ComfyUI*\python_embeded\Lib\site-packages\torch\lib",
        r"AI\ComfyUI*\python_embeded\Lib\site-packages\torch\lib",
        r"StabilityMatrix\Data\Packages\*\venv\Lib\site-packages\torch\lib",
        r"anaconda3\envs\*\Lib\site-packages\torch\lib",
        r"miniconda3\envs\*\Lib\site-packages\torch\lib",
    )
    for drv in get_windows_drives():
        for pat in rel_patterns:
            full_pat = os.path.join(drv, pat)
            if "*" in pat:
                for match in glob.glob(full_pat):
                    _check(match)
            else:
                _check(full_pat)

    # 6. DaVinci Resolve as last resort only if no clean Python/CUDA12 cuDNN 9 exists
    _check(os.path.expandvars(r"%ProgramFiles%\Blackmagic Design\DaVinci Resolve"))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [p for _, p in scored]


def resolve_whisper_lang(src_lang: str) -> Optional[str]:
    """Map UI source language code to Whisper ISO code, or None for auto-detect."""
    if not src_lang or src_lang == "auto":
        return None
    base = src_lang.lower().split("-")[0].split("_")[0]
    if base in WHISPER_LANG_CODES:
        return base
    return None


def get_free_gpu_vram_mb() -> int:
    """Query free NVIDIA GPU VRAM in megabytes via cached/fresh nvidia-smi (returns -1 if unavailable)."""
    try:
        from app.local_models import get_gpu_vram_stats_mb
        stats = get_gpu_vram_stats_mb(max_age_sec=1.0)
        if stats and stats[2] > 0:
            return int(stats[1])
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            import subprocess
            res = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=2.5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if res.returncode == 0 and res.stdout.strip():
                first_line = res.stdout.strip().splitlines()[0].strip()
                return int(float(first_line))
        except Exception:
            pass
    return -1


def list_audio_input_devices() -> List[Dict[str, str]]:
    """Return available microphone input devices via QtMultimedia."""
    devices = []
    try:
        from PyQt6.QtMultimedia import QMediaDevices
        for dev in QMediaDevices.audioInputs():
            dev_id = bytes(dev.id()).decode("utf-8", errors="ignore")
            devices.append({
                "id": dev_id,
                "name": dev.description(),
            })
    except Exception as e:
        print(f"[Speech] Error listing audio inputs: {e}")
    return devices


class ParakeetOnnxRecognizer:
    """
    Zero-dependency pure ONNX Runtime + NumPy inference engine for NVIDIA Parakeet TDT 0.6B v3 INT8.
    Ideal ultra-fast CPU backup recognizer for laptops/office PCs without NVIDIA CUDA/cuDNN
    (supports 25 European languages including Russian & English with automatic punctuation).
    """

    def __init__(self, model_dir: str, cpu_threads: int = 4):
        import onnxruntime as ort

        cfg_path = os.path.join(model_dir, "config.json")
        with open(cfg_path, "r", encoding="utf-8") as fp:
            self.cfg = json.load(fp)

        self._dec_layers = int(self.cfg.get("decoder_layers", 2))
        self._dec_hidden = int(self.cfg.get("decoder_hidden_size", 640))
        self._max_per_step = int(self.cfg.get("max_tokens_per_step", 10))

        self._vocab: Dict[int, str] = {}
        self._blank_idx: int = 0
        vocab_path = os.path.join(model_dir, "vocab.txt")
        with open(vocab_path, "r", encoding="utf-8") as vf:
            for line in vf:
                clean_l = line.rstrip("\r\n")
                if not clean_l:
                    continue
                tok, idx_str = clean_l.rsplit(" ", 1)
                idx = int(idx_str)
                if tok == "<blk>":
                    self._blank_idx = idx
                self._vocab[idx] = tok.replace("\u2581", " ")
        self._vocab_size = len(self._vocab)

        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = max(2, cpu_threads)
        sess_opts.inter_op_num_threads = 1
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        providers = ["CPUExecutionProvider"]

        self._preproc = ort.InferenceSession(os.path.join(model_dir, "nemo128.onnx"), sess_options=sess_opts, providers=providers)
        self._encoder = ort.InferenceSession(os.path.join(model_dir, "encoder-model.int8.onnx"), sess_options=sess_opts, providers=providers)
        self._decoder = ort.InferenceSession(os.path.join(model_dir, "decoder_joint-model.int8.onnx"), sess_options=sess_opts, providers=providers)

        dec_in_types = {inp.name: inp.type for inp in self._decoder.get_inputs()}
        self._target_dtype = np.int32 if "int32" in dec_in_types.get("targets", "int32") else np.int64
        self._target_len_dtype = np.int32 if "int32" in dec_in_types.get("target_length", "int32") else np.int64

    def _transcribe_chunk(self, chunk_16k: np.ndarray) -> str:
        if chunk_16k.size < 1600:
            return ""
        waveforms = chunk_16k[None, :].astype(np.float32)
        waveforms_lens = np.array([chunk_16k.size], dtype=np.int64)

        features, features_lens = self._preproc.run(
            ["features", "features_lens"],
            {"waveforms": waveforms, "waveforms_lens": waveforms_lens},
        )
        enc_out, enc_lens = self._encoder.run(
            ["outputs", "encoded_lengths"],
            {"audio_signal": features, "length": features_lens},
        )
        # enc_out: [1, D, T] -> transpose to [1, T, D]
        enc_t = enc_out.transpose(0, 2, 1)
        total_frames = min(int(enc_lens[0]), int(enc_t.shape[1]))
        if total_frames <= 0:
            return ""

        state1 = np.zeros((self._dec_layers, 1, self._dec_hidden), dtype=np.float32)
        state2 = np.zeros((self._dec_layers, 1, self._dec_hidden), dtype=np.float32)
        tokens: List[int] = []
        pos = 0
        emitted = 0
        t_len_arr = np.array([1], dtype=self._target_len_dtype)

        while pos < total_frames:
            frame = enc_t[:, pos, :][:, :, None]  # [1, D, 1]
            last_tok = tokens[-1] if tokens else self._blank_idx
            out, next_s1, next_s2 = self._decoder.run(
                ["outputs", "output_states_1", "output_states_2"],
                {
                    "encoder_outputs": frame,
                    "targets": np.array([[last_tok]], dtype=self._target_dtype),
                    "target_length": t_len_arr,
                    "input_states_1": state1,
                    "input_states_2": state2,
                },
            )
            flat = out.reshape(-1)
            logits = flat[: self._vocab_size]
            dur_logits = flat[self._vocab_size :]
            pred = int(np.argmax(logits))
            step = int(np.argmax(dur_logits)) if dur_logits.size > 0 else 0

            if pred != self._blank_idx:
                state1 = next_s1
                state2 = next_s2
                tokens.append(pred)
                emitted += 1

            if step > 0 or pred == self._blank_idx or emitted >= self._max_per_step:
                pos += step if step > 0 else 1
                emitted = 0

        if not tokens:
            return ""
        raw_str = "".join(self._vocab.get(t, "") for t in tokens if t != self._blank_idx).lstrip(" ")
        return re.sub(r"\s+([.,!?;:])", r"\1", raw_str).strip()

    def transcribe(self, audio_16k: np.ndarray) -> str:
        # Chunk audio > 28s into 24s windows for fast linear-time Conformer inference
        chunk_samples = 16000 * 24
        if audio_16k.size <= 16000 * 28:
            return self._transcribe_chunk(audio_16k)
        parts = []
        for start in range(0, audio_16k.size, chunk_samples):
            sub = audio_16k[start : start + chunk_samples]
            if sub.size >= 2400:
                txt = self._transcribe_chunk(sub)
                if txt:
                    parts.append(txt)
        return " ".join(parts).strip()


class SpeechEngine:
    """Thread-safe Faster-Whisper & NVIDIA Parakeet TDT ONNX Speech-to-Text engine singleton."""

    def __init__(self):
        self.model = None
        self.engine_type: str = "whisper"
        self.loaded_size: Optional[str] = None
        self.device: str = "cpu"
        self.compute_type: str = "int8"
        self.is_loaded: bool = False
        self.load_error: Optional[str] = None
        self.last_activity_time: float = 0.0
        self._lock = threading.Lock()
        self._has_ort: Optional[bool] = None
        self._cudnn_verified: Optional[bool] = None

    def _check_onnxruntime(self) -> bool:
        if self._has_ort is None:
            try:
                import onnxruntime  # noqa: F401
                self._has_ort = True
            except Exception:
                self._has_ort = False
        return self._has_ort

    def has_nvidia_cuda_device(self) -> bool:
        try:
            return ctranslate2.get_cuda_device_count() > 0
        except Exception:
            return False

    def reset_cuda_cache(self):
        self._cudnn_verified = None

    def check_cuda_available(self) -> bool:
        """
        Verify CUDA device availability AND load a STRICTLY SINGLE coherent CUDA-12 cuDNN 9 directory.
        Never registers multiple cuDNN folders on PATH (preventing cross-version DLL symbol collisions!).
        """
        if not self.has_nvidia_cuda_device():
            return False

        if self._cudnn_verified is not None:
            return self._cudnn_verified

        if sys.platform == "win32":
            import ctypes
            ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x8000)

            cudnn_dirs = discover_cudnn9_dirs()
            loaded_ok = False

            for p in cudnn_dirs:
                try:
                    # Register ONLY this single candidate before loading its coherent DLL set
                    _register_dll_dir(p)
                    for dll_name in REQUIRED_CUDNN9_DLLS:
                        ctypes.WinDLL(os.path.join(p, dll_name))
                    adv_path = os.path.join(p, "cudnn_adv64_9.dll")
                    if os.path.isfile(adv_path):
                        ctypes.WinDLL(adv_path)

                    loaded_ok = True
                    ver = _get_dll_version_tuple(os.path.join(p, "cudnn_ops64_9.dll"))
                    ver_str = ".".join(str(x) for x in ver) if ver[0] else "9.x"
                    if config.get("cudnn_dll_dir", "") != p:
                        config.set("cudnn_dll_dir", p)
                    print(f"[Speech] Активирован единый набор cuDNN {ver_str} (CUDA 12) из: {p}")
                    break
                except OSError as e:
                    print(f"[Speech] Пропуск папки cuDNN {p}: {e}")
                    continue

            if not loaded_ok:
                print("[Speech] Совместимый набор cuDNN 9 (CUDA 12) не найден — безопасный режим CPU INT8.")
                self._cudnn_verified = False
                return False

        self._cudnn_verified = True
        return True

    def get_expected_device_badge(self) -> Tuple[str, str]:
        """
        Return ('CUDA' | 'CPU' | 'ONNX CPU', detail) describing which device speech engine uses/will use.
        """
        sel_size = config.get("stt_model_size", "turbo")
        if WHISPER_CATALOG.get(sel_size, {}).get("engine_type") == "parakeet_onnx":
            return (
                "ONNX CPU",
                "Резервный скоростной CPU-движок NVIDIA Parakeet TDT 0.6B INT8 (не требует видеокарты NVIDIA)",
            )

        stt_device = config.get("stt_device", "auto")
        min_vram = int(config.get("stt_min_free_vram_mb", 2500) or 2500)

        if self.is_loaded and self.model is not None and self.loaded_size == sel_size:
            # If previously fell back to CPU while VRAM was busy, check if VRAM is now free so Auto promotes back to CUDA!
            if self.device == "cpu" and stt_device in ("auto", "cuda") and self.has_nvidia_cuda_device() and self.check_cuda_available():
                free_vram = get_free_gpu_vram_mb()
                if stt_device == "cuda" or free_vram < 0 or free_vram >= min_vram:
                    return ("CUDA", f"VRAM освободилась ({free_vram} МБ свободно) — автопереключение на GPU CUDA при следующей записи")
            return (self.device.upper(), f"Активно в памяти: {self.device.upper()} ({self.compute_type})")

        if stt_device == "cpu":
            return ("CPU", "В настройках выбран режим Только CPU INT8")

        if not self.has_nvidia_cuda_device():
            return ("CPU", "Видеокарта NVIDIA CUDA не обнаружена")

        if not self.check_cuda_available():
            return ("CPU", "Не найдены библиотеки NVIDIA cuDNN 9 (можно докачать в 1 клик в Настройках)")

        if stt_device == "auto":
            min_vram = int(config.get("stt_min_free_vram_mb", 2500) or 2500)
            free_vram = get_free_gpu_vram_mb()
            if 0 <= free_vram < min_vram:
                return ("CPU", f"Свободно {free_vram} МБ VRAM (порог Авто-GPU: {min_vram} МБ)")
            if free_vram > 0:
                return ("CUDA", f"Готов к ускорению на GPU (свободно {free_vram} МБ VRAM)")

        return ("CUDA", "Готов к ускорению на NVIDIA CUDA GPU")

    def is_model_downloaded(self, size_key: Optional[str] = None) -> bool:
        return is_whisper_model_complete(size_key)

    def unload_model(self):
        with self._lock:
            self.model = None
            self.is_loaded = False
            self.loaded_size = None

    def load_model(self, size_key: Optional[str] = None) -> bool:
        with self._lock:
            target_size = size_key or config.get("stt_model_size", "turbo")
            if target_size not in WHISPER_CATALOG:
                target_size = "turbo"

            spec = WHISPER_CATALOG[target_size]
            is_parakeet = spec.get("engine_type") == "parakeet_onnx"
            stt_device = config.get("stt_device", "auto")
            min_vram_mb = int(config.get("stt_min_free_vram_mb", 2500) or 2500)

            if self.is_loaded and self.model is not None and self.loaded_size == target_size:
                if is_parakeet:
                    return True
                need_reload = False
                if stt_device == "cpu" and self.device == "cuda":
                    need_reload = True
                elif stt_device == "cuda" and self.device == "cpu":
                    need_reload = True
                elif stt_device == "auto" and self.device == "cpu" and self.check_cuda_available():
                    # Automatically promote back from CPU to GPU CUDA as soon as free VRAM >= threshold!
                    free_now = get_free_gpu_vram_mb()
                    if free_now < 0 or free_now >= min_vram_mb:
                        print(f"[Speech] Свободно {free_now} МБ VRAM (>= {min_vram_mb} МБ) — автовозврат Whisper с CPU на GPU CUDA!")
                        need_reload = True
                if not need_reload:
                    return True
                self.model = None
                self.is_loaded = False

            model_dir = os.path.realpath(resolve_whisper_model_dir(target_size))
            if not is_whisper_model_complete(target_size):
                self.load_error = f"Модель распознавания речи ({spec['title']}) ещё не скачана."
                return False

            cpu_threads = min(8, max(2, os.cpu_count() or 4))

            if is_parakeet:
                try:
                    self.model = ParakeetOnnxRecognizer(model_dir, cpu_threads=cpu_threads)
                    self.engine_type = "parakeet_onnx"
                    self.device = "onnx cpu"
                    self.compute_type = "int8"
                    self.loaded_size = target_size
                    self.is_loaded = True
                    self.load_error = None
                    self.last_activity_time = time.time()
                    print(f"[Speech] NVIDIA Parakeet TDT 0.6B v3 INT8 загружен (ONNX CPU, потоков: {cpu_threads}) из {model_dir}")
                    return True
                except Exception as e:
                    self.load_error = f"Ошибка загрузки Parakeet TDT ONNX: {e}"
                    self.is_loaded = False
                    return False

            from faster_whisper import WhisperModel

            try_cuda = False
            if stt_device == "cpu":
                try_cuda = False
            elif stt_device == "cuda":
                try_cuda = self.check_cuda_available()
            else:
                if self.check_cuda_available():
                    free_vram = get_free_gpu_vram_mb()
                    if 0 <= free_vram < min_vram_mb:
                        print(f"[Speech] Свободно {free_vram} МБ VRAM (< {min_vram_mb} МБ) — запуск Whisper на CPU INT8.")
                        try_cuda = False
                    else:
                        try_cuda = True

            if try_cuda:
                for ctype in ("int8_float16", "float16", "int8"):
                    try:
                        cand_model = WhisperModel(
                            model_dir,
                            device="cuda",
                            compute_type=ctype,
                            cpu_threads=4,
                            local_files_only=True,
                        )
                        # Execute real 0.25s Conv1D encoder warm-up right now to verify cuDNN sub-libraries
                        # at load time (and warm up CUDA kernels so first live dictation is instant!)
                        warm_segs, _ = cand_model.transcribe(
                            np.zeros(4000, dtype=np.float32),
                            language="ru",
                            beam_size=1,
                            vad_filter=False,
                            without_timestamps=True,
                        )
                        list(warm_segs)

                        self.model = cand_model
                        self.engine_type = "whisper"
                        self.device = "cuda"
                        self.compute_type = ctype
                        self.loaded_size = target_size
                        self.is_loaded = True
                        self.load_error = None
                        self.last_activity_time = time.time()
                        print(f"[Speech] Whisper '{target_size}' загружен и проверен на CUDA ({ctype}) из {model_dir}")
                        return True
                    except Exception as e:
                        print(f"[Speech] CUDA ({ctype}) Conv1D проверка не прошла, переключение: {e}")
                        if "cudnn" in str(e).lower():
                            self._cudnn_verified = False
                            config.set("cudnn_dll_dir", "")
                            break

            try:
                self.model = WhisperModel(
                    model_dir,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=cpu_threads,
                    local_files_only=True,
                )
                self.engine_type = "whisper"
                self.device = "cpu"
                self.compute_type = "int8"
                self.loaded_size = target_size
                self.is_loaded = True
                self.load_error = None
                self.last_activity_time = time.time()
                print(f"[Speech] Whisper '{target_size}' загружен на CPU (int8) из {model_dir}")
                return True
            except Exception as e:
                self.load_error = f"Ошибка загрузки модели речи: {e}"
                self.is_loaded = False
                return False

    @staticmethod
    def _trim_leading_trailing_silence(audio: np.ndarray, sample_rate: int = 16000) -> np.ndarray:
        """Fast energy-based trim to strip dead air at start/end of microphone buffer."""
        if audio.size < sample_rate // 4:
            return audio
        win = int(sample_rate * 0.03)
        n_frames = audio.size // win
        if n_frames < 3:
            return audio
        frames = audio[: n_frames * win].reshape(n_frames, win)
        rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
        noise_floor = float(np.percentile(rms, 15))
        thresh = max(0.004, noise_floor * 2.2)
        active = np.where(rms > thresh)[0]
        if active.size == 0:
            return np.array([], dtype=np.float32)
        pad_frames = 8
        start_f = max(0, int(active[0]) - pad_frames)
        end_f = min(n_frames, int(active[-1]) + pad_frames + 1)
        return audio[start_f * win : min(audio.size, end_f * win)]

    @staticmethod
    def _is_hallucination(text: str) -> bool:
        clean = text.strip().lower()
        if not clean:
            return True
        for phrase in HALLUCINATION_PHRASES:
            if phrase in clean and len(clean) < len(phrase) + 25:
                return True
        return False

    def transcribe_array(
        self,
        audio_16k: np.ndarray,
        src_lang: str = "auto",
        fast_preview: bool = False,
        live_stream: bool = False,
    ) -> Tuple[str, float, str]:
        """
        Transcribe 16 kHz mono float32 numpy waveform.
        Returns: (text, latency_ms, detected_language)
        """
        if audio_16k is None or audio_16k.size < 3200:
            return "", 0.0, ""

        trimmed = self._trim_leading_trailing_silence(audio_16k, 16000)
        if trimmed.size < 2400:
            return "", 0.0, ""

        peak = float(np.max(np.abs(trimmed)))
        if 0.01 < peak < 0.25:
            trimmed = np.clip(trimmed * (0.45 / peak), -1.0, 1.0).astype(np.float32)

        if not self.is_loaded or self.loaded_size != config.get("stt_model_size", "turbo"):
            if not self.load_model():
                raise RuntimeError(self.load_error or "Модель распознавания речи не загружена.")

        lang_code = resolve_whisper_lang(src_lang)

        if self.engine_type == "parakeet_onnx":
            t0 = time.perf_counter()
            with self._lock:
                if self.model is None:
                    return "", 0.0, ""
                full_text = self.model.transcribe(trimmed)
            latency_ms = (time.perf_counter() - t0) * 1000.0
            self.last_activity_time = time.time()
            if self._is_hallucination(full_text):
                return "", latency_ms, ""
            return full_text, latency_ms, (lang_code or "")

        min_vad_samples = (16000 * 8) if live_stream else 16000
        use_silero_vad = (not fast_preview) and self._check_onnxruntime() and trimmed.size >= min_vad_samples
        beam_sz = 1 if fast_preview else (2 if live_stream else 4)
        best_n = 1 if (fast_preview or live_stream) else 3
        user_hw = (config.get("stt_hotwords", "") or "").strip()
        cmd_hw = ""
        if config.get("voice_commands_enabled", True):
            try:
                from app.voice_commands import get_voice_command_hotwords
                cmd_hw = get_voice_command_hotwords()
            except Exception:
                cmd_hw = ""
        merged_hw = ", ".join(x for x in (user_hw, cmd_hw) if x)
        hotwords = merged_hw or None

        t0 = time.perf_counter()
        with self._lock:
            if self.model is None:
                return "", 0.0, ""

            try:
                segments, info = self.model.transcribe(
                    trimmed,
                    language=lang_code,
                    beam_size=beam_sz,
                    best_of=best_n,
                    temperature=0.0,
                    condition_on_previous_text=False,
                    hotwords=hotwords,
                    no_speech_threshold=0.58,
                    log_prob_threshold=-1.0,
                    compression_ratio_threshold=2.4,
                    vad_filter=use_silero_vad,
                    vad_parameters=dict(
                        threshold=0.42,
                        min_speech_duration_ms=180,
                        min_silence_duration_ms=550,
                        speech_pad_ms=280,
                    ) if use_silero_vad else None,
                    without_timestamps=True,
                )
                parts = []
                for seg in segments:
                    s_txt = (seg.text or "").strip()
                    if s_txt and not self._is_hallucination(s_txt):
                        parts.append(s_txt)
            except Exception as e:
                if use_silero_vad:
                    self._has_ort = False
                    segments, info = self.model.transcribe(
                        trimmed,
                        language=lang_code,
                        beam_size=1 if fast_preview else 4,
                        temperature=0.0,
                        condition_on_previous_text=False,
                        hotwords=hotwords,
                        no_speech_threshold=0.58,
                        vad_filter=False,
                        without_timestamps=True,
                    )
                    parts = [seg.text.strip() for seg in segments if seg.text and not self._is_hallucination(seg.text)]
                elif self.device == "cuda" and any(
                    k in str(e).lower() for k in ("cuda", "cudnn", "cublas", "out of memory", "alloc", "device")
                ):
                    # Transparent runtime CUDA/cuDNN fallback to CPU INT8 ONLY on genuine GPU errors!
                    print(f"[Speech] Ошибка CUDA во время распознавания ({e}) — автоматический повтор на CPU INT8...")
                    if "cudnn" in str(e).lower():
                        self._cudnn_verified = False
                    from faster_whisper import WhisperModel
                    model_dir = os.path.realpath(resolve_whisper_model_dir(self.loaded_size))
                    cpu_threads = min(8, max(2, os.cpu_count() or 4))
                    self.model = WhisperModel(
                        model_dir,
                        device="cpu",
                        compute_type="int8",
                        cpu_threads=cpu_threads,
                        local_files_only=True,
                    )
                    self.device = "cpu"
                    self.compute_type = "int8"
                    segments, info = self.model.transcribe(
                        trimmed,
                        language=lang_code,
                        beam_size=1 if fast_preview else 4,
                        temperature=0.0,
                        condition_on_previous_text=False,
                        hotwords=hotwords,
                        no_speech_threshold=0.58,
                        vad_filter=False,
                        without_timestamps=True,
                    )
                    parts = [seg.text.strip() for seg in segments if seg.text and not self._is_hallucination(seg.text)]
                else:
                    raise e

        latency_ms = (time.perf_counter() - t0) * 1000.0
        self.last_activity_time = time.time()
        full_text = " ".join(parts).strip()
        if self._is_hallucination(full_text):
            return "", latency_ms, ""

        det_lang = getattr(info, "language", "") or (lang_code or "")
        return full_text, latency_ms, det_lang


speech_engine = SpeechEngine()


class _PreviewTranscribeWorker(QThread):
    preview_ready = pyqtSignal(int, str)  # session_id, partial_text

    def __init__(self, session_id: int, audio_16k: np.ndarray, src_lang: str, prefix_ellipsis: bool = False):
        super().__init__()
        self.session_id = session_id
        self.audio_16k = audio_16k
        self.src_lang = src_lang
        self.prefix_ellipsis = prefix_ellipsis

    def run(self):
        try:
            text, _, _ = speech_engine.transcribe_array(self.audio_16k, self.src_lang, fast_preview=True)
            if text:
                out = f"… {text}" if self.prefix_ellipsis else text
                self.preview_ready.emit(self.session_id, out)
        except Exception:
            pass


class FinalTranscribeWorker(QThread):
    finished = pyqtSignal(int, str, float, str, str)  # session_id, text, latency_ms, detected_lang, error

    def __init__(self, session_id: int, audio_16k: np.ndarray, src_lang: str):
        super().__init__()
        self.session_id = session_id
        self.audio_16k = audio_16k
        self.src_lang = src_lang

    def run(self):
        try:
            text, lat, lang = speech_engine.transcribe_array(self.audio_16k, self.src_lang, fast_preview=False)
            self.finished.emit(self.session_id, text, lat, lang, "")
        except Exception as e:
            self.finished.emit(self.session_id, "", 0.0, "", str(e))


class _StreamingSegmentQueueWorker(QThread):
    """
    Sequential background FIFO queue worker for continuous live-to-document dictation.
    Transcribes each phrase pause immediately while microphone recording continues uninterrupted!
    """

    segment_ready = pyqtSignal(int, str, float, str)  # session_id, text, latency_ms, detected_lang
    queue_finished = pyqtSignal(int)                  # session_id when sentinel None reached after Stop

    def __init__(self, session_id: int, src_lang: str):
        super().__init__()
        self.session_id = session_id
        self.src_lang = src_lang
        self._q: "queue.Queue[Optional[np.ndarray]]" = queue.Queue()
        self._aborted = False

    def push_audio(self, audio_16k: Optional[np.ndarray]):
        self._q.put(audio_16k)

    def abort(self):
        self._aborted = True
        self._q.put(None)

    def run(self):
        while not self._aborted:
            item = self._q.get()
            if item is None or self._aborted:
                break
            try:
                text, lat, lang = speech_engine.transcribe_array(
                    item, self.src_lang, fast_preview=False, live_stream=True
                )
                if text and not self._aborted:
                    self.segment_ready.emit(self.session_id, text, lat, lang)
            except Exception as e:
                print(f"[Speech] Stream segment error: {e}")
        if not self._aborted:
            self.queue_finished.emit(self.session_id)


def _apply_highpass_85hz(samples: np.ndarray, state: List[float]) -> np.ndarray:
    """
    Fast vectorized/block 1st-order high-pass filter (~85 Hz cutoff at 16 kHz)
    stripping DC offset, laptop cooling fan hum, and desk vibrations without affecting voice.
    state = [prev_x, prev_y]
    """
    if samples.size == 0:
        return samples
    # Remove chunk DC + smooth 20ms moving baseline (fast vectorized high-pass ~80-90 Hz)
    # Using exact recursive IIR via scipy-free cumulative or fast loop over small 40-100ms chunks (~640-1600 samples)
    alpha = 0.9677  # fc = 85 Hz at fs = 16000 Hz
    out = np.empty_like(samples)
    px = state[0]
    py = state[1]
    # Note: raw microphone callback chunks are only 600..2400 samples (~40..150ms), loop runs in <0.15ms!
    for i in range(samples.size):
        x = float(samples[i])
        py = alpha * (py + x - px)
        px = x
        out[i] = py
    state[0] = px
    state[1] = py
    return out


class VoiceInputController(QObject):
    """
    Dual-mode studio microphone dictation controller:
    - Mode 1 (auto_stop=True): Smartphone auto-stop after ~1.8s natural pause
    - Mode 2 (auto_stop=False): Continuous manual recording until user presses Stop (up to 15 min)
    - DSP 85 Hz High-Pass Fan Filter + Soft Noise Gate + Automatic Gain Control (AGC)
    - Emits ~64ms (1024-sample) Peak+RMS columns (~15.6 cols/sec) for Adobe Audition waveform
    """

    recording_started = pyqtSignal(bool)            # is_auto_stop_mode
    level_updated = pyqtSignal(float, float, bool)  # normalized_level (0..1), elapsed_sec, speech_detected
    waveform_updated = pyqtSignal(list, bool)       # list of (peak, rms) tuples (0..1), speech_detected
    partial_transcript = pyqtSignal(str)            # live streaming preview text
    segment_committed = pyqtSignal(str, float, str) # phrase committed during continuous live document streaming
    transcribing_final = pyqtSignal()               # recording ended, running final accurate pass
    final_transcript = pyqtSignal(str, float, str)  # final_text, latency_ms, detected_lang
    error_occurred = pyqtSignal(str)
    recording_cancelled = pyqtSignal()

    # 1024 samples at 16000 Hz = 64.0 ms per waveform column (~15.6 columns/sec -> ~9.6s across 150px timeline)
    WAVE_BIN_SAMPLES = 1024

    def __init__(self, parent=None):
        super().__init__(parent)
        self.is_recording = False
        self.auto_stop_mode = True
        self.stream_segments_mode = False
        self._session_id = 0
        self._audio_source = None
        self._io_device: Optional[QIODevice] = None
        self._sample_rate = 16000
        self._channels = 1
        self._sample_fmt = None

        self._chunks_16k: List[np.ndarray] = []
        self._total_samples_16k = 0
        self._start_time = 0.0
        self._speech_detected = False
        self._speech_frames_count = 0
        self._last_voice_time = 0.0
        self._noise_floor = 0.006
        self._current_level = 0.0
        self._src_lang = "auto"
        self._test_only = False

        self._hpf_state: List[float] = [0.0, 0.0]
        self._agc_gain: float = 1.0
        self._wave_accum: np.ndarray = np.array([], dtype=np.float32)
        self._wave_bins_pending: List[Tuple[float, float]] = []

        self._preview_worker: Optional[_PreviewTranscribeWorker] = None
        self._final_worker: Optional[FinalTranscribeWorker] = None
        self._stream_worker: Optional[_StreamingSegmentQueueWorker] = None
        self._segment_start_time: float = 0.0
        self._last_preview_samples = 0

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(60)
        self._tick_timer.timeout.connect(self._on_tick)

        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(1300)
        self._preview_timer.timeout.connect(self._on_preview_tick)

    def start_recording(
        self,
        src_lang: str = "auto",
        test_only: bool = False,
        device_id_override: Optional[str] = None,
        auto_stop: Optional[bool] = None,
        stream_segments: bool = False,
    ) -> bool:
        if self.is_recording:
            self.stop_recording(cancel=self._test_only)
            return False

        try:
            from PyQt6.QtMultimedia import QMediaDevices, QAudioFormat, QAudioSource
        except Exception as e:
            self.error_occurred.emit(f"Модуль QtMultimedia недоступен: {e}")
            return False

        inputs = QMediaDevices.audioInputs()
        if not inputs:
            self.error_occurred.emit("Микрофон не обнаружен. Подключите микрофон и проверьте настройки звука Windows.")
            return False

        desired_id = device_id_override if device_id_override is not None else config.get("stt_mic_device", "")
        chosen_dev = QMediaDevices.defaultAudioInput()
        if desired_id:
            for d in inputs:
                if bytes(d.id()).decode("utf-8", errors="ignore") == desired_id:
                    chosen_dev = d
                    break

        if chosen_dev.isNull():
            chosen_dev = inputs[0]

        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)

        if not chosen_dev.isFormatSupported(fmt):
            fmt = chosen_dev.preferredFormat()

        self._sample_rate = max(8000, fmt.sampleRate())
        self._channels = max(1, fmt.channelCount())
        self._sample_fmt = fmt.sampleFormat()

        if auto_stop is None:
            self.auto_stop_mode = bool(config.get("stt_auto_stop_silence", True))
        else:
            self.auto_stop_mode = bool(auto_stop)
        self.stream_segments_mode = bool(stream_segments and not self.auto_stop_mode and not test_only)

        self._session_id += 1
        self._chunks_16k = []
        self._total_samples_16k = 0
        self._last_preview_samples = 0
        self._start_time = time.time()
        self._segment_start_time = self._start_time
        self._speech_detected = False
        self._speech_frames_count = 0
        self._last_voice_time = self._start_time
        self._noise_floor = 0.006
        self._current_level = 0.0
        self._src_lang = src_lang
        self._test_only = test_only
        self._hpf_state = [0.0, 0.0]
        self._agc_gain = 1.0
        self._wave_accum = np.array([], dtype=np.float32)
        self._wave_bins_pending = []

        try:
            if not test_only:
                recording_output_muter.mute_for_recording()
            self._audio_source = QAudioSource(chosen_dev, fmt, self)
            self._audio_source.setBufferSize(max(32768, int(self._sample_rate * self._channels * 4 * 0.25)))
            self._io_device = self._audio_source.start()
            if self._io_device is None:
                raise RuntimeError("Не удалось инициализировать аудиопоток микрофона.")
            self._io_device.readyRead.connect(self._drain_io_device)
        except Exception as e:
            self._cleanup_audio()
            self.error_occurred.emit(f"Не удалось открыть микрофон: {e}")
            return False

        self.is_recording = True
        if self.stream_segments_mode:
            self._stream_worker = _StreamingSegmentQueueWorker(self._session_id, self._src_lang)
            self._stream_worker.segment_ready.connect(self._on_stream_segment_ready)
            self._stream_worker.queue_finished.connect(self._on_stream_queue_finished)
            self._stream_worker.start()

        self._tick_timer.start()
        if not test_only and config.get("stt_live_preview", True):
            self._preview_timer.start()

        if not test_only and not speech_engine.is_loaded and speech_engine.is_model_downloaded():
            threading.Thread(target=speech_engine.load_model, daemon=True).start()

        self.recording_started.emit(self.auto_stop_mode)
        return True

    def stop_recording(self, cancel: bool = False):
        if not self.is_recording:
            return

        if not self._test_only:
            self._drain_io_device()
        was_test = self._test_only
        self.is_recording = False
        self._test_only = False
        self._tick_timer.stop()
        self._preview_timer.stop()
        self._cleanup_audio()

        if cancel or was_test:
            self._chunks_16k = []
            if self._stream_worker is not None:
                self._stream_worker.abort()
                self._stream_worker = None
            self.recording_cancelled.emit()
            return

        if self.stream_segments_mode and self._stream_worker is not None:
            # Flush any remaining spoken tail into the live stream queue before closing session
            if self._speech_detected and self._chunks_16k and self._total_samples_16k >= 2400:
                tail_audio = np.concatenate(self._chunks_16k, axis=0).astype(np.float32)
                self._chunks_16k = []
                self.transcribing_final.emit()
                self._stream_worker.push_audio(tail_audio)
            else:
                self._chunks_16k = []
            self._stream_worker.push_audio(None)
            return

        if not self._chunks_16k or self._total_samples_16k < 2400:
            self._chunks_16k = []
            self.recording_cancelled.emit()
            return

        full_audio = np.concatenate(self._chunks_16k, axis=0).astype(np.float32)
        self._chunks_16k = []

        self.transcribing_final.emit()
        sid = self._session_id
        self._final_worker = FinalTranscribeWorker(sid, full_audio, self._src_lang)
        self._final_worker.finished.connect(self._on_final_done)
        self._final_worker.start()

    def _cleanup_audio(self):
        recording_output_muter.restore()
        if self._io_device is not None:
            try:
                self._io_device.readyRead.disconnect(self._drain_io_device)
            except Exception:
                pass
            self._io_device = None
        if self._audio_source is not None:
            try:
                self._audio_source.stop()
            except Exception:
                pass
            self._audio_source = None

    def _drain_io_device(self):
        if not self.is_recording or self._io_device is None:
            return
        try:
            qba = self._io_device.readAll()
            if qba and qba.size() > 0:
                self._on_raw_pcm(qba.data())
        except Exception as e:
            print(f"[Speech] Buffer read error: {e}")

    def _on_raw_pcm(self, raw: bytes):
        if not self.is_recording or not raw:
            return
        try:
            from PyQt6.QtMultimedia import QAudioFormat
            if self._sample_fmt == QAudioFormat.SampleFormat.Int16:
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            elif self._sample_fmt == QAudioFormat.SampleFormat.Float:
                arr = np.frombuffer(raw, dtype=np.float32).copy()
            elif self._sample_fmt == QAudioFormat.SampleFormat.Int32:
                arr = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
            elif self._sample_fmt == QAudioFormat.SampleFormat.UInt8:
                arr = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
            else:
                arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

            if arr.size == 0:
                return

            if self._channels > 1:
                usable_len = (arr.size // self._channels) * self._channels
                if usable_len == 0:
                    return
                arr = arr[:usable_len].reshape(-1, self._channels).mean(axis=1)

            if self._sample_rate != 16000 and arr.size > 1:
                target_len = max(1, int(round(arr.size * 16000.0 / self._sample_rate)))
                x_old = np.linspace(0.0, 1.0, num=arr.size, endpoint=False)
                x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
                arr = np.interp(x_new, x_old, arr).astype(np.float32)

            # 1. DSP 85 Hz High-Pass Filter (strips laptop cooling fan hum & rumble)
            if config.get("stt_noise_filter", True):
                arr = _apply_highpass_85hz(arr, self._hpf_state)

            # 2. Manual Microphone Gain (50% .. 300%)
            gain = float(config.get("stt_mic_gain", 1.0) or 1.0)
            if abs(gain - 1.0) > 0.01:
                arr = arr * gain

            # Compute raw RMS & adapt noise floor before AGC so AGC never boosts background hiss!
            raw_rms = float(np.sqrt(np.mean(arr * arr) + 1e-12))
            now = time.time()

            if not self._speech_detected and (now - self._start_time) < 0.4:
                self._noise_floor = 0.75 * self._noise_floor + 0.25 * min(raw_rms, 0.03)
            elif raw_rms < self._noise_floor * 1.3:
                self._noise_floor = 0.95 * self._noise_floor + 0.05 * raw_rms

            # 3. Soft Noise Gate + Smooth Automatic Gain Control (AGC)
            if config.get("stt_noise_filter", True) and raw_rms < self._noise_floor * 1.15:
                arr = arr * 0.45  # gently attenuate steady background fan hiss during pauses

            if config.get("stt_agc", True):
                if raw_rms > max(0.008, self._noise_floor * 2.0):
                    # Smoothly bring quiet voice toward target RMS ~0.085 (max 2.6x boost)
                    desired_agc = min(2.6, max(0.85, 0.085 / max(raw_rms, 0.005)))
                    alpha_agc = 0.18 if desired_agc < self._agc_gain else 0.08
                    self._agc_gain = (1.0 - alpha_agc) * self._agc_gain + alpha_agc * desired_agc
                else:
                    # Relax slowly back toward 1.0 during silence
                    self._agc_gain = 0.92 * self._agc_gain + 0.08 * 1.0
                arr = np.tanh(arr * self._agc_gain).astype(np.float32)
            else:
                arr = np.clip(arr, -1.0, 1.0).astype(np.float32)

            if not self._test_only:
                self._chunks_16k.append(arr)
                self._total_samples_16k += arr.size

            # 4. Accumulate fixed 64ms (1024-sample) bins for calm, Audition-speed dual Peak+RMS waveform!
            if self._wave_accum.size > 0:
                combined = np.concatenate((self._wave_accum, arr))
            else:
                combined = arr

            bsz = self.WAVE_BIN_SAMPLES
            n_bins = combined.size // bsz
            for b_idx in range(n_bins):
                seg = combined[b_idx * bsz : (b_idx + 1) * bsz]
                pk = float(np.max(np.abs(seg)))
                rm = float(np.sqrt(np.mean(seg * seg) + 1e-12))
                # Perceptual scaling tuned for both desktop mics and quieter built-in laptop mics
                gate = self._noise_floor * 1.05
                eff_pk = max(0.0, pk - gate)
                eff_rm = max(0.0, rm - gate * 0.7)
                vis_peak = min(1.0, (eff_pk / 0.24) ** 0.56) if eff_pk > 0.002 else 0.015
                vis_rms = min(vis_peak, (eff_rm / 0.12) ** 0.58) if eff_rm > 0.0015 else 0.01
                self._wave_bins_pending.append((vis_peak, vis_rms))

            rem = combined.size % bsz
            self._wave_accum = combined[-rem:].copy() if rem > 0 else np.array([], dtype=np.float32)
            if len(self._wave_bins_pending) > 16:
                self._wave_bins_pending = self._wave_bins_pending[-16:]

            # 5. Voice Activity Detection & Smooth VU Meter
            post_rms = float(np.sqrt(np.mean(arr * arr) + 1e-12))
            voice_thresh = max(0.010, self._noise_floor * 2.4)
            if raw_rms >= voice_thresh:
                self._speech_frames_count += 1
                self._last_voice_time = now
                if self._speech_frames_count >= 3:
                    self._speech_detected = True

            norm_lvl = min(1.0, max(0.0, ((post_rms - self._noise_floor * 0.9) / 0.095) ** 0.7))
            self._current_level = 0.35 * self._current_level + 0.65 * norm_lvl

        except Exception as e:
            print(f"[Speech] PCM decode error: {e}")

    def _on_tick(self):
        if not self.is_recording:
            return
        self._drain_io_device()
        now = time.time()
        elapsed = now - self._start_time
        self.level_updated.emit(self._current_level, elapsed, self._speech_detected)

        if self._wave_bins_pending:
            self.waveform_updated.emit(list(self._wave_bins_pending), self._speech_detected)
            self._wave_bins_pending.clear()

        if self._test_only:
            return

        if self.auto_stop_mode:
            silence_limit = float(config.get("stt_silence_seconds", 1.8) or 1.8)
            if self._speech_detected and (now - self._last_voice_time) >= silence_limit:
                self.stop_recording(cancel=False)
                return
            if not self._speech_detected and elapsed >= 9.0:
                self.stop_recording(cancel=True)
                return
            if elapsed >= 120.0:
                self.stop_recording(cancel=False)
        else:
            # If live-to-document phrase streaming is active, slice and commit each phrase on natural ~0.88s breath pauses!
            if self.stream_segments_mode and self._stream_worker is not None and self._speech_detected:
                seg_elapsed = now - self._segment_start_time
                pause_dur = now - self._last_voice_time
                should_slice = (pause_dur >= 0.88) or (seg_elapsed >= 16.0 and pause_dur >= 0.32) or (seg_elapsed >= 24.0)
                if should_slice and self._chunks_16k and self._total_samples_16k >= 4400:
                    seg_audio = np.concatenate(self._chunks_16k, axis=0).astype(np.float32)
                    # Keep 100ms overlap tail so no upcoming syllable onset is ever clipped
                    tail = seg_audio[-1600:].copy() if seg_audio.size > 1600 else np.array([], dtype=np.float32)
                    self._chunks_16k = [tail] if tail.size > 0 else []
                    self._total_samples_16k = int(tail.size)
                    self._last_preview_samples = 0
                    self._speech_detected = False
                    self._speech_frames_count = 0
                    self._segment_start_time = now
                    self._stream_worker.push_audio(seg_audio)

            # Continuous manual mode: only safety-cap at 30 minutes (1800 seconds)
            if elapsed >= 1800.0:
                self.stop_recording(cancel=False)

    def _on_preview_tick(self):
        if not self.is_recording or not self._speech_detected:
            return
        if not speech_engine.is_loaded:
            return
        # Avoid locking GPU right when user pauses in live-stream mode so phrase commits instantaneously!
        if self.stream_segments_mode and (time.time() - self._last_voice_time) >= 0.28:
            return
        if self._preview_worker is not None and self._preview_worker.isRunning():
            return
        if (self._total_samples_16k - self._last_preview_samples) < 8000:
            return

        audio_snap = np.concatenate(self._chunks_16k, axis=0)
        window_sec = 28 if speech_engine.device == "cuda" else 18
        truncated = False
        if audio_snap.size > 16000 * window_sec:
            audio_snap = audio_snap[-16000 * window_sec :]
            truncated = True

        self._last_preview_samples = self._total_samples_16k
        self._preview_worker = _PreviewTranscribeWorker(
            self._session_id,
            audio_snap,
            self._src_lang,
            prefix_ellipsis=truncated,
        )
        self._preview_worker.preview_ready.connect(self._on_preview_done)
        self._preview_worker.start()

    def _on_preview_done(self, sid: int, text: str):
        if self.is_recording and sid == self._session_id and text:
            self.partial_transcript.emit(text)

    def _on_stream_segment_ready(self, sid: int, text: str, lat: float, lang: str):
        if sid == self._session_id and text:
            self.segment_committed.emit(text, lat, lang)

    def _on_stream_queue_finished(self, sid: int):
        if sid == self._session_id:
            self._stream_worker = None
            self.final_transcript.emit("", 0.0, "")

    def _on_final_done(self, sid: int, text: str, lat: float, lang: str, err: str):
        if sid != self._session_id:
            return
        if err:
            self.error_occurred.emit(err)
        else:
            self.final_transcript.emit(text, lat, lang)
