import os
import re
import time
import ctranslate2
from typing import Tuple, Optional, Any
from app.config import config, resolve_nllb_model_dir
from app.languages_data import get_nllb_code

try:
    from transformers.models.nllb.tokenization_nllb import NllbTokenizer as TokenizerClass
except Exception:
    try:
        from transformers import NllbTokenizer as TokenizerClass
    except Exception:
        try:
            from transformers.models.auto.tokenization_auto import AutoTokenizer as TokenizerClass
        except Exception:
            try:
                from transformers import AutoTokenizer as TokenizerClass
            except Exception:
                TokenizerClass = None


def init_cuda_dlls():
    """
    Discover and register CUDA 12 runtime DLL directories automatically from:
    - Ollama bundled CUDA 12
    - LM Studio bundled llama.cpp CUDA 12 backends (~/.lmstudio/extensions/backends/*cuda*)
    - System NVIDIA CUDA Toolkit
    So GPU acceleration works out-of-the-box without installing the 3 GB CUDA Toolkit!
    """
    candidates = [
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\lib\ollama\cuda_v12"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\lib\ollama"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.8\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.6\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.4\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.2\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.1\bin"),
        os.path.expandvars(r"%ProgramFiles%\NVIDIA GPU Computing Toolkit\CUDA\v12.0\bin"),
    ]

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

    for path in candidates:
        if os.path.isdir(path):
            try:
                os.add_dll_directory(path)
                if path not in os.environ.get("PATH", ""):
                    os.environ["PATH"] = path + ";" + os.environ.get("PATH", "")
            except Exception:
                pass


init_cuda_dlls()


class NLLBTranslator:
    def __init__(self, model_path: Optional[str] = None):
        self._explicit_path = model_path
        self.model_path = model_path or resolve_nllb_model_dir()
        self.translator: Optional[ctranslate2.Translator] = None
        self.tokenizer: Optional[Any] = None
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
        self.tokenizer = None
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
        """Load NLLB model and tokenizer into memory with automatic multi-drive discovery and CPU fallback."""
        self.refresh_model_path()
        desired_device = config.get("device", "auto")

        if self.is_loaded:
            if desired_device == "cpu" and self.device == "cuda":
                self.unload_model()
            elif desired_device == "cuda" and self.device == "cpu":
                self.unload_model()
            else:
                return True

        model_bin = os.path.join(self.model_path, "model.bin")
        if not os.path.exists(model_bin):
            self.load_error = f"Файл модели model.bin не найден ({self.model_path}). Требуется загрузка."
            return False

        should_try_cuda = desired_device == "cuda" or (desired_device == "auto" and self.check_cuda_available())

        try:
            tok_cls = TokenizerClass
            if tok_cls is None:
                from transformers.models.nllb.tokenization_nllb import NllbTokenizer
                tok_cls = NllbTokenizer

            self.tokenizer = tok_cls.from_pretrained(
                self.model_path,
                local_files_only=True,
                src_lang="rus_Cyrl",
            )
        except Exception as e:
            self.load_error = f"Ошибка токенизатора: {e}"
            print(f"[NLLB] Ошибка токенизатора: {e}")
            return False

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

            self.tokenizer.src_lang = src_nllb
            source_ids = self.tokenizer.encode(para_clean)
            source_tokens = self.tokenizer.convert_ids_to_tokens(source_ids)

            target_prefix = [tgt_nllb]
            results = self.translator.translate_batch(
                [source_tokens],
                target_prefix=[target_prefix],
                beam_size=4,
                max_decoding_length=1024,
                repetition_penalty=1.2,
            )

            output_tokens = results[0].hypotheses[0]
            if output_tokens and output_tokens[0] == tgt_nllb:
                output_tokens = output_tokens[1:]

            output_ids = self.tokenizer.convert_tokens_to_ids(output_tokens)
            para_translated = self.tokenizer.decode(output_ids, skip_special_tokens=True).strip()
            translated_paragraphs.append(para_translated)

        final_translation = "\n".join(translated_paragraphs)
        latency_ms = (time.perf_counter() - start_time) * 1000.0
        self.last_activity_time = time.time()

        if len(self._cache) > 200:
            self._cache.pop(next(iter(self._cache)))
        self._cache[cache_key] = (final_translation, latency_ms)

        return final_translation, latency_ms


nllb_translator = NLLBTranslator()
