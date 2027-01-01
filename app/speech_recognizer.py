"""
Smartphone-style Real-Time Microphone Voice Input & Speech-to-Text Engine.
Uses PyQt6.QtMultimedia (WASAPI on Windows, zero external audio drivers) +
Faster-Whisper (CTranslate2 CUDA / CPU INT8) with live streaming preview,
adaptive silence auto-stop (VAD), and anti-hallucination filtering.
"""
import os
import sys
import time
import types
import threading
from typing import Optional, List, Dict, Tuple

import numpy as np
import ctranslate2
from PyQt6.QtCore import QObject, QIODevice, QTimer, pyqtSignal, QThread

# Ensure CUDA DLLs (Ollama / LM Studio / Toolkit) are registered before loading CTranslate2 Whisper
from app.translator_nllb import init_cuda_dlls
init_cuda_dlls()

# Provide lightweight shim if PyAV ('av') was excluded in standalone EXE build:
# we feed 16 kHz float32 numpy arrays directly from microphone, so FFmpeg file decoding is never needed.
try:
    import av  # noqa: F401
except ImportError:
    _av_shim = types.ModuleType("av")
    _av_shim.audio = types.SimpleNamespace(resampler=types.SimpleNamespace(), fifo=types.SimpleNamespace())
    _av_shim.error = types.SimpleNamespace(InvalidDataError=Exception)
    sys.modules["av"] = _av_shim

from app.config import config
from app.model_downloader import (
    WHISPER_CATALOG,
    resolve_whisper_model_dir,
    is_whisper_model_complete,
)

# Classic Whisper subtitle training hallucinations that can appear on pure background noise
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

# Map LocalTranslator language keys to ISO-639-1 codes supported by Whisper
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


def resolve_whisper_lang(src_lang: str) -> Optional[str]:
    """Map UI source language code to Whisper ISO code, or None for auto-detect."""
    if not src_lang or src_lang == "auto":
        return None
    base = src_lang.lower().split("-")[0].split("_")[0]
    if base in WHISPER_LANG_CODES:
        return base
    return None


def get_free_gpu_vram_mb() -> int:
    """Query free NVIDIA GPU VRAM in megabytes via nvidia-smi (returns -1 if unavailable)."""
    if sys.platform == "win32":
        try:
            import subprocess
            res = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=1.5,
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


class SpeechEngine:
    """Thread-safe Faster-Whisper Speech-to-Text engine singleton."""

    def __init__(self):
        self.model = None
        self.loaded_size: Optional[str] = None
        self.device: str = "cpu"
        self.compute_type: str = "int8"
        self.is_loaded: bool = False
        self.load_error: Optional[str] = None
        self.last_activity_time: float = 0.0
        self._lock = threading.Lock()
        self._has_ort: Optional[bool] = None

    def _check_onnxruntime(self) -> bool:
        if self._has_ort is None:
            try:
                import onnxruntime  # noqa: F401
                self._has_ort = True
            except Exception:
                self._has_ort = False
        return self._has_ort

    def check_cuda_available(self) -> bool:
        """
        Verify BOTH CUDA device availability AND cuDNN 9 runtime libraries
        (cudnn_ops64_9.dll + cudnn_cnn64_9.dll) required by Whisper Conv1D encoder.
        Without cuDNN 9 ops/cnn DLLs, ctranslate2's thin cudnn64_9.dll stub calls abort() (0xc0000409)!
        If cuDNN 9 is missing on a user's PC, safely return False so Whisper uses fast CPU INT8.
        """
        try:
            if ctranslate2.get_cuda_device_count() <= 0:
                return False
        except Exception:
            return False

        if sys.platform == "win32":
            import ctypes
            # Register common cuDNN 9 directories if installed (CUDA Toolkit, nvidia-cudnn-cu12, PyTorch)
            cudnn_candidates = [
                os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.1\bin\12.4"),
                os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.2\bin\12.4"),
                os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.3\bin\12.6"),
                os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.5\bin\12.6"),
                os.path.expandvars(r"%ProgramFiles%\NVIDIA\CUDNN\v9.6\bin\12.6"),
                os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.6\bin"),
                os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.4\bin"),
                os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.2\bin"),
            ]
            # Also check standard Python site-packages torch\lib & nvidia\cudnn\bin if present on host
            for py_ver in ("Python310", "Python311", "Python312", "Python313"):
                for base in (
                    os.path.expandvars(rf"%ProgramFiles%\{py_ver}\Lib\site-packages"),
                    os.path.expandvars(rf"%LOCALAPPDATA%\Programs\Python\{py_ver}\Lib\site-packages"),
                    os.path.expandvars(rf"%APPDATA%\Python\{py_ver}\site-packages"),
                ):
                    cudnn_candidates.append(os.path.join(base, "nvidia", "cudnn", "bin"))
                    cudnn_candidates.append(os.path.join(base, "torch", "lib"))

            for p in cudnn_candidates:
                if os.path.isdir(p) and os.path.isfile(os.path.join(p, "cudnn_ops64_9.dll")):
                    try:
                        os.add_dll_directory(p)
                        if p not in os.environ.get("PATH", ""):
                            os.environ["PATH"] = p + ";" + os.environ.get("PATH", "")
                    except Exception:
                        pass

            # Verify that cuDNN 9 ops & cnn DLLs actually load cleanly before letting CTranslate2 touch CUDA
            try:
                ctypes.WinDLL("cudnn_ops64_9.dll")
                ctypes.WinDLL("cudnn_cnn64_9.dll")
            except OSError:
                print("[Speech] cuDNN 9 (cudnn_ops64_9.dll / cudnn_cnn64_9.dll) не найден — безопасный режим CPU INT8.")
                return False

        return True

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

            stt_device = config.get("stt_device", "auto")
            min_vram_mb = int(config.get("stt_min_free_vram_mb", 2500) or 2500)

            if self.is_loaded and self.model is not None and self.loaded_size == target_size:
                if not (
                    (stt_device == "cpu" and self.device == "cuda")
                    or (stt_device == "cuda" and self.device == "cpu")
                ):
                    return True
                self.model = None
                self.is_loaded = False

            model_dir = resolve_whisper_model_dir(target_size)
            if not is_whisper_model_complete(target_size):
                self.load_error = f"Модель распознавания речи ({WHISPER_CATALOG[target_size]['title']}) ещё не скачана."
                return False

            from faster_whisper import WhisperModel

            # Determine whether Whisper should run on CUDA or CPU INT8
            try_cuda = False
            if stt_device == "cpu":
                try_cuda = False
            elif stt_device == "cuda":
                try_cuda = self.check_cuda_available()
            else:  # "auto"
                if self.check_cuda_available():
                    free_vram = get_free_gpu_vram_mb()
                    if free_vram >= 0 and free_vram < min_vram_mb:
                        print(f"[Speech] Свободно {free_vram} МБ VRAM (< {min_vram_mb} МБ) — запуск Whisper на CPU INT8.")
                        try_cuda = False
                    else:
                        try_cuda = True

            cpu_threads = min(8, max(2, os.cpu_count() or 4))

            if try_cuda:
                for ctype in ("int8_float16", "float16", "int8"):
                    try:
                        self.model = WhisperModel(
                            model_dir,
                            device="cuda",
                            compute_type=ctype,
                            cpu_threads=4,
                            local_files_only=True,
                        )
                        self.device = "cuda"
                        self.compute_type = ctype
                        self.loaded_size = target_size
                        self.is_loaded = True
                        self.load_error = None
                        self.last_activity_time = time.time()
                        print(f"[Speech] Whisper '{target_size}' загружен на CUDA ({ctype}) из {model_dir}")
                        return True
                    except Exception as e:
                        print(f"[Speech] CUDA ({ctype}) fallback: {e}")

            try:
                self.model = WhisperModel(
                    model_dir,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=cpu_threads,
                    local_files_only=True,
                )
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
        win = int(sample_rate * 0.03)  # 30ms frames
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
        pad_frames = 8  # ~240ms padding around speech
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
    ) -> Tuple[str, float, str]:
        """
        Transcribe 16 kHz mono float32 numpy waveform.
        Returns: (text, latency_ms, detected_language)
        """
        if audio_16k is None or audio_16k.size < 3200:  # < 0.2s
            return "", 0.0, ""

        trimmed = self._trim_leading_trailing_silence(audio_16k, 16000)
        if trimmed.size < 2400:  # Pure silence
            return "", 0.0, ""

        # Peak normalize softly if microphone gain is very quiet
        peak = float(np.max(np.abs(trimmed)))
        if 0.01 < peak < 0.25:
            trimmed = np.clip(trimmed * (0.45 / peak), -1.0, 1.0).astype(np.float32)

        if not self.is_loaded:
            if not self.load_model():
                raise RuntimeError(self.load_error or "Модель распознавания речи не загружена.")

        lang_code = resolve_whisper_lang(src_lang)
        use_silero_vad = (not fast_preview) and self._check_onnxruntime() and trimmed.size >= 16000

        t0 = time.perf_counter()
        with self._lock:
            if self.model is None:
                return "", 0.0, ""

            try:
                segments, info = self.model.transcribe(
                    trimmed,
                    language=lang_code,
                    beam_size=1 if fast_preview else 4,
                    best_of=1 if fast_preview else 3,
                    temperature=0.0,
                    condition_on_previous_text=False,
                    no_speech_threshold=0.58,
                    log_prob_threshold=-1.0,
                    compression_ratio_threshold=2.4,
                    vad_filter=use_silero_vad,
                    vad_parameters=dict(
                        threshold=0.42,
                        min_speech_duration_ms=180,
                        min_silence_duration_ms=600,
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
                    # Retry without ONNX VAD if onnxruntime DLL had any platform issue
                    self._has_ort = False
                    segments, info = self.model.transcribe(
                        trimmed,
                        language=lang_code,
                        beam_size=1 if fast_preview else 4,
                        temperature=0.0,
                        condition_on_previous_text=False,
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

    def __init__(self, session_id: int, audio_16k: np.ndarray, src_lang: str):
        super().__init__()
        self.session_id = session_id
        self.audio_16k = audio_16k
        self.src_lang = src_lang

    def run(self):
        try:
            text, _, _ = speech_engine.transcribe_array(self.audio_16k, self.src_lang, fast_preview=True)
            if text:
                self.preview_ready.emit(self.session_id, text)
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


class VoiceInputController(QObject):
    """
    High-level smartphone-like microphone dictation controller:
    - Captures 16 kHz mono audio (or auto-resamples from any hardware format)
    - Tracks live microphone volume level & elapsed duration
    - Streams live partial text previews every ~1.3s while user speaks
    - Automatically stops recording after natural pause (~1.8s silence after speech)
    - Runs high-accuracy final beam transcription on completion
    """

    recording_started = pyqtSignal()
    level_updated = pyqtSignal(float, float, bool)  # normalized_level (0..1), elapsed_sec, speech_detected
    partial_transcript = pyqtSignal(str)            # live streaming preview text
    transcribing_final = pyqtSignal()               # recording ended, running final accurate pass
    final_transcript = pyqtSignal(str, float, str)  # final_text, latency_ms, detected_lang
    error_occurred = pyqtSignal(str)
    recording_cancelled = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.is_recording = False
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
        self._noise_floor = 0.008
        self._current_level = 0.0
        self._src_lang = "auto"

        self._preview_worker: Optional[_PreviewTranscribeWorker] = None
        self._final_worker: Optional[FinalTranscribeWorker] = None
        self._last_preview_samples = 0

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(80)
        self._tick_timer.timeout.connect(self._on_tick)

        self._preview_timer = QTimer(self)
        self._preview_timer.setInterval(1250)
        self._preview_timer.timeout.connect(self._on_preview_tick)

    def start_recording(self, src_lang: str = "auto") -> bool:
        if self.is_recording:
            self.stop_recording()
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

        desired_id = config.get("stt_mic_device", "")
        chosen_dev = QMediaDevices.defaultAudioInput()
        if desired_id:
            for d in inputs:
                if bytes(d.id()).decode("utf-8", errors="ignore") == desired_id:
                    chosen_dev = d
                    break

        if chosen_dev.isNull():
            chosen_dev = inputs[0]

        # Prefer direct 16000 Hz mono Int16, else fallback seamlessly to device preferredFormat()
        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)

        if not chosen_dev.isFormatSupported(fmt):
            fmt = chosen_dev.preferredFormat()

        self._sample_rate = max(8000, fmt.sampleRate())
        self._channels = max(1, fmt.channelCount())
        self._sample_fmt = fmt.sampleFormat()

        self._session_id += 1
        self._chunks_16k = []
        self._total_samples_16k = 0
        self._last_preview_samples = 0
        self._start_time = time.time()
        self._speech_detected = False
        self._speech_frames_count = 0
        self._last_voice_time = self._start_time
        self._noise_floor = 0.006
        self._current_level = 0.0
        self._src_lang = src_lang

        try:
            self._audio_source = QAudioSource(chosen_dev, fmt, self)
            self._audio_source.setBufferSize(max(32768, int(self._sample_rate * self._channels * 4 * 0.25)))
            # Use Qt6's native C++ internal ring-buffer QIODevice (zero Python virtual overrides on WASAPI real-time thread!)
            self._io_device = self._audio_source.start()
            if self._io_device is None:
                raise RuntimeError("Не удалось инициализировать аудиопоток микрофона.")
            self._io_device.readyRead.connect(self._drain_io_device)
        except Exception as e:
            self._cleanup_audio()
            self.error_occurred.emit(f"Не удалось открыть микрофон: {e}")
            return False

        self.is_recording = True
        self._tick_timer.start()
        if config.get("stt_live_preview", True):
            self._preview_timer.start()

        # Pre-warm speech model asynchronously so first preview / final recognition is instant!
        if not speech_engine.is_loaded and speech_engine.is_model_downloaded():
            threading.Thread(target=speech_engine.load_model, daemon=True).start()

        self.recording_started.emit()
        return True

    def stop_recording(self, cancel: bool = False):
        if not self.is_recording:
            return

        # Drain any remaining buffered PCM samples before stopping QAudioSource
        self._drain_io_device()
        self.is_recording = False
        self._tick_timer.stop()
        self._preview_timer.stop()
        self._cleanup_audio()

        if cancel:
            self._chunks_16k = []
            self.recording_cancelled.emit()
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
        """Safely pull PCM bytes from Qt's native C++ audio buffer on the main GUI thread."""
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

            # Downmix multi-channel to mono
            if self._channels > 1:
                usable_len = (arr.size // self._channels) * self._channels
                if usable_len == 0:
                    return
                arr = arr[:usable_len].reshape(-1, self._channels).mean(axis=1)

            # Resample to 16000 Hz if device ran at 44100 / 48000 Hz
            if self._sample_rate != 16000 and arr.size > 1:
                target_len = max(1, int(round(arr.size * 16000.0 / self._sample_rate)))
                x_old = np.linspace(0.0, 1.0, num=arr.size, endpoint=False)
                x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
                arr = np.interp(x_new, x_old, arr).astype(np.float32)

            self._chunks_16k.append(arr)
            self._total_samples_16k += arr.size

            # Compute RMS level & adaptive voice activity detection
            rms = float(np.sqrt(np.mean(arr * arr) + 1e-12))
            now = time.time()

            # Adapt background noise floor slowly during quiet moments
            if not self._speech_detected and (now - self._start_time) < 0.4:
                self._noise_floor = 0.75 * self._noise_floor + 0.25 * min(rms, 0.03)
            elif rms < self._noise_floor * 1.3:
                self._noise_floor = 0.95 * self._noise_floor + 0.05 * rms

            voice_thresh = max(0.012, self._noise_floor * 2.8)
            if rms >= voice_thresh:
                self._speech_frames_count += 1
                self._last_voice_time = now
                if self._speech_frames_count >= 3:  # ~150-200ms of sustained voice
                    self._speech_detected = True

            # Smooth visual level meter (0.0 .. 1.0)
            norm_lvl = min(1.0, max(0.0, (rms - 0.002) / 0.12))
            self._current_level = 0.45 * self._current_level + 0.55 * norm_lvl

        except Exception as e:
            print(f"[Speech] PCM decode error: {e}")

    def _on_tick(self):
        if not self.is_recording:
            return
        self._drain_io_device()
        now = time.time()
        elapsed = now - self._start_time
        self.level_updated.emit(self._current_level, elapsed, self._speech_detected)

        # Smartphone auto-stop behavior
        if config.get("stt_auto_stop_silence", True):
            silence_limit = float(config.get("stt_silence_seconds", 1.8))
            if self._speech_detected and (now - self._last_voice_time) >= silence_limit:
                self.stop_recording(cancel=False)
                return
            # Cancel automatically if microphone was left open for 8s with zero speech
            if not self._speech_detected and elapsed >= 8.0:
                self.stop_recording(cancel=True)
                return

        # Hard safety cap: 90 seconds single dictation chunk
        if elapsed >= 90.0:
            self.stop_recording(cancel=False)

    def _on_preview_tick(self):
        if not self.is_recording or not self._speech_detected:
            return
        if not speech_engine.is_loaded:
            return
        if self._preview_worker is not None and self._preview_worker.isRunning():
            return
        # Only run preview if at least 0.5s of new audio accumulated
        if (self._total_samples_16k - self._last_preview_samples) < 8000:
            return

        # Use last 18 seconds window for fast live preview
        audio_snap = np.concatenate(self._chunks_16k, axis=0)
        if audio_snap.size > 16000 * 18:
            audio_snap = audio_snap[-16000 * 18 :]

        self._last_preview_samples = self._total_samples_16k
        self._preview_worker = _PreviewTranscribeWorker(self._session_id, audio_snap, self._src_lang)
        self._preview_worker.preview_ready.connect(self._on_preview_done)
        self._preview_worker.start()

    def _on_preview_done(self, sid: int, text: str):
        if self.is_recording and sid == self._session_id and text:
            self.partial_transcript.emit(text)

    def _on_final_done(self, sid: int, text: str, lat: float, lang: str, err: str):
        if sid != self._session_id:
            return
        if err:
            self.error_occurred.emit(err)
        else:
            self.final_transcript.emit(text, lat, lang)
