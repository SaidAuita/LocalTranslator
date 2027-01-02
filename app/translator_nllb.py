import os
import re
import time
import glob
from typing import Tuple, Optional
from app.config import config, resolve_nllb_model_dir, get_windows_drives


def init_cuda_dlls():
    """
    Discover and register CUDA 12 runtime DLL directories BEFORE importing ctranslate2
    (crucial in PyInstaller frozen builds where SetDefaultDllDirectories ignores PATH).
    """
    candidates = [
        config.get("cudnn_dll_dir", ""),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\lib\ollama\cuda_v12"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\lib\ollama"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.8\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.6\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.4\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.2\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.1\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.0\bin"),
    ]
    for py_ver in ("Python310", "Python311", "Python312", "Python313"):
        for base in (
            os.path.expandvars(rf"%ProgramFiles%\{py_ver}\Lib\site-packages\torch\lib"),
            os.path.expandvars(rf"%LOCALAPPDATA%\Programs\Python\{py_ver}\Lib\site-packages\torch\lib"),
        ):
            if os.path.isfile(os.path.join(base, "cublas64_12.dll")):
                candidates.append(base)

    lms_backends = os.path.join(os.path.expanduser("~"), ".lmstudio", "extensions", "backends")
    if os.path.isdir(lms_backends):
        try:
            cuda_dirs = [
                os.path.join(lms_backends, d)
                for d in sorted(os.listdir(lms_backends), reverse=True)
                if "cuda12" in d.lower() or "cuda" in d.lower()
            ]
            candidates.extend(cuda_dirs)
        except Exception:
            pass

    for drv in get_windows_drives():
        for pat in (
            r"SD_SwarmUI\dlbackend\comfy\python_embeded\Lib\site-packages\torch\lib",
            r"SwarmUI\dlbackend\comfy\python_embeded\Lib\site-packages\torch\lib",
            r"ComfyUI*\python_embeded\Lib\site-packages\torch\lib",
            r"ComfyUI\ComfyUI*\python_embeded\Lib\site-packages\torch\lib",
        ):
            for match in glob.glob(os.path.join(drv, pat)):
                if os.path.isfile(os.path.join(match, "cublas64_12.dll")) and not os.path.isfile(os.path.join(match, "cublas64_13.dll")):
                    candidates.append(match)

    for path in candidates:
        if path and os.path.isdir(path):
            try:
                os.add_dll_directory(path)
                if path.lower() not in os.environ.get("PATH", "").lower():
                    os.environ["PATH"] = path + ";" + os.environ.get("PATH", "")
            except Exception:
                pass


init_cuda_dlls()

import ctranslate2
import sentencepiece as spm
from app.languages_data import get_nllb_code

# Regex matching FLORES-200 language tags like 'rus_Cyrl', 'eng_Latn', 'zho_Hans'
RE_FLORES_TAG = re.compile(r"^[a-z]{3}_[A-Z][a-z]{3}$")
SPECIAL_TOKENS = {"<s>", "</s>", "<unk>", "<pad>"}


class NLLBTranslator:
    """
    High-speed offline Meta NLLB-200 1.3B INT8 translator using CTranslate2 + native C++ SentencePiece.
    Eliminates heavy 'transformers' dependency and PyInstaller lazy-import filesystem errors.
    """

    def __init__(self, model_path: Optional[str] = None):
        self._explicit_path = model_path
        self.model_path = model_path or resolve_nllb_model_dir()
        self.translator: Optional[ctranslate2.Translator] = None
        self.sp: Optional[spm.SentencePieceProcessor] = None
        self.device = "cpu"
        self.compute_type = "int8"
        self.is_loaded = False
        self.load_error: Optional[str] = None
        self.last_activity_time: float = 0.0
        self._cache = {}

    def refresh_model_path(self):
        if not self._explicit_path:
            new_path = resolve_nllb_model_dir()
            if new_path != self.model_path:
                self.unload_model()
                self.model_path = new_path

    def clear_cache(self):
        self._cache.clear()

    def unload_model(self):
        """Unload model from memory to free VRAM/RAM."""
        self.translator = None
        self.sp = None
        self.is_loaded = False
        self.load_error = None

    def reload_model(self) -> bool:
        """Force reload model (e.g. after changing device or folder)."""
        self.unload_model()
        self.refresh_model_path()
        return self.load_model()

    def check_cuda_available(self) -> bool:
        try:
            return ctranslate2.get_cuda_device_count() > 0
        except Exception:
            return False

    def load_model(self) -> bool:
        """Load NLLB SentencePiece model and CTranslate2 weights with automatic CPU fallback."""
        self.refresh_model_path()
        desired_device = config.get("device", "auto")

        if self.is_loaded and self.translator is not None and self.sp is not None:
            if desired_device == "cpu" and self.device == "cuda":
                self.unload_model()
            elif desired_device in ("cuda", "auto") and self.device == "cpu" and self.check_cuda_available():
                self.unload_model()
            else:
                return True

        model_bin = os.path.join(self.model_path, "model.bin")
        spm_file = os.path.join(self.model_path, "sentencepiece.bpe.model")
        if not os.path.isfile(model_bin):
            self.load_error = f"Файл модели model.bin не найден ({self.model_path}). Требуется загрузка."
            return False
        if not os.path.isfile(spm_file):
            self.load_error = f"Файл токенизатора sentencepiece.bpe.model не найден ({self.model_path})."
            return False

        try:
            sp_proc = spm.SentencePieceProcessor()
            if not sp_proc.load(spm_file):
                raise RuntimeError(f"Не удалось прочитать {spm_file}")
            self.sp = sp_proc
        except Exception as e:
            self.load_error = f"Ошибка SentencePiece токенизатора: {e}"
            print(f"[NLLB] {self.load_error}")
            return False

        should_try_cuda = desired_device == "cuda" or (desired_device == "auto" and self.check_cuda_available())

        if should_try_cuda:
            try:
                self.device = "cuda"
                self.compute_type = "int8_float16"
                self.translator = ctranslate2.Translator(
                    self.model_path,
                    device="cuda",
                    compute_type="int8_float16",
                    inter_threads=1,
                    intra_threads=4,
                )
                self.is_loaded = True
                self.load_error = None
                self.last_activity_time = time.time()
                print(f"[NLLB] Успешно загружено на CUDA из {self.model_path}")
                return True
            except Exception as cuda_err:
                print(f"[NLLB] Предупреждение: CUDA недоступна ({cuda_err}), переключение на CPU...")

        try:
            self.device = "cpu"
            self.compute_type = "int8"
            self.translator = ctranslate2.Translator(
                self.model_path,
                device="cpu",
                compute_type="int8",
                inter_threads=1,
                intra_threads=min(8, os.cpu_count() or 4),
            )
            self.is_loaded = True
            self.load_error = None
            self.last_activity_time = time.time()
            print(f"[NLLB] Успешно загружено на CPU (INT8) из {self.model_path}")
            return True
        except Exception as e:
            self.load_error = str(e)
            self.is_loaded = False
            print(f"[NLLB] Ошибка загрузки модели на CPU: {e}")
            return False

    def detect_language(self, text: str) -> Tuple[str, str]:
        if re.search(r"[\u0400-\u04FF]", text):
            return "rus_Cyrl", "eng_Latn"
        return "eng_Latn", "rus_Cyrl"

    def translate(
        self,
        text: str,
        src_lang: str = "auto",
        tgt_lang: str = "auto",
        force_refresh: bool = False,
    ) -> Tuple[str, float]:
        clean_text = text.strip() if text else ""
        if not clean_text:
            return "", 0.0

        cache_key = (clean_text, src_lang, tgt_lang)
        if not force_refresh and cache_key in self._cache:
            self.last_activity_time = time.time()
            return self._cache[cache_key][0], 0.0

        if not self.is_loaded:
            if not self.load_model():
                raise RuntimeError(self.load_error or "Модель NLLB не загружена.")

        start_time = time.perf_counter()

        if src_lang == "auto" and tgt_lang == "auto":
            src_nllb, tgt_nllb = self.detect_language(text)
        elif src_lang == "auto":
            auto_src, _ = self.detect_language(text)
            src_nllb = auto_src
            tgt_nllb = get_nllb_code(tgt_lang, "eng_Latn")
            if src_nllb == tgt_nllb:
                tgt_nllb = "rus_Cyrl" if src_nllb == "eng_Latn" else "eng_Latn"
        elif tgt_lang == "auto":
            src_nllb = get_nllb_code(src_lang, "rus_Cyrl")
            tgt_nllb = "eng_Latn" if src_nllb == "rus_Cyrl" else "rus_Cyrl"
        else:
            src_nllb = get_nllb_code(src_lang, "rus_Cyrl")
            tgt_nllb = get_nllb_code(tgt_lang, "eng_Latn")

        paragraphs = text.split("\n")
        translated_paragraphs = []

        for para in paragraphs:
            para_clean = para.strip()
            if not para_clean:
                translated_paragraphs.append("")
                continue

            # Official NLLB-200 token sequence: [src_lang_token, ...sentencepiece_tokens..., '</s>']
            pieces = self.sp.encode_as_pieces(para_clean)
            source_tokens = [src_nllb] + pieces + ["</s>"]

            results = self.translator.translate_batch(
                [source_tokens],
                target_prefix=[[tgt_nllb]],
                beam_size=4,
                max_decoding_length=1024,
                repetition_penalty=1.2,
            )

            output_tokens = results[0].hypotheses[0]
            filtered = [
                tok for tok in output_tokens
                if tok not in SPECIAL_TOKENS and tok != tgt_nllb and tok != src_nllb and not RE_FLORES_TAG.match(tok)
            ]
            para_translated = self.sp.decode_pieces(filtered).strip()
            translated_paragraphs.append(para_translated)

        final_translation = "\n".join(translated_paragraphs)
        latency_ms = (time.perf_counter() - start_time) * 1000.0
        self.last_activity_time = time.time()

        if len(self._cache) > 200:
            self._cache.pop(next(iter(self._cache)))
        self._cache[cache_key] = (final_translation, latency_ms)

        return final_translation, latency_ms


nllb_translator = NLLBTranslator()
