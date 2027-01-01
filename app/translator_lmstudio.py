import time
import requests
import re
import urllib.parse
from typing import Tuple, List, Optional
from app.config import config, is_port_listening
from app.languages_data import get_language_info
from app.local_models import (
    ensure_model_ready,
    start_lms_server,
    pick_best_local_model,
)


class LMStudioTranslator:
    def __init__(self, base_url: Optional[str] = None):
        self.base_url = (base_url or config.get("lm_studio_url", "http://127.0.0.1:1234/v1")).rstrip("/")
        self.last_detected_model: Optional[str] = None
        self.last_activity_time: float = 0.0
        self._cache = {}

    def clear_cache(self):
        """Clear translation cache."""
        self._cache.clear()

    def get_api_url(self, endpoint: str) -> str:
        base = self.base_url.rstrip("/")
        if not base.endswith("/v1") and not endpoint.startswith("v1/"):
            base = f"{base}/v1"
        return f"{base}/{endpoint.lstrip('/')}"

    def check_connection(self) -> Tuple[bool, str, List[str]]:
        """
        Check if any local LLM server (configured URL, LM Studio :1234, or Ollama :11434)
        is currently online and fetch available models.
        """
        configured_url = config.get("lm_studio_url", "http://127.0.0.1:1234/v1").rstrip("/")
        candidate_urls = [configured_url]
        for fallback_url in ("http://127.0.0.1:1234/v1", "http://127.0.0.1:11434/v1"):
            if fallback_url not in candidate_urls:
                candidate_urls.append(fallback_url)

        configured_model = config.get("lm_studio_model", "")

        for cand_url in candidate_urls:
            try:
                parsed = urllib.parse.urlparse(cand_url)
                host = parsed.hostname or "127.0.0.1"
                port = parsed.port or (11434 if ":11434" in cand_url else 1234)
                if not is_port_listening(host, port, timeout=0.12):
                    continue

                models_ep = f"{cand_url}/models" if cand_url.endswith("/v1") else f"{cand_url}/v1/models"
                resp = requests.get(models_ep, timeout=1.5, proxies={"http": None, "https": None})
                if resp.status_code == 200:
                    data = resp.json()
                    models = [m.get("id", "") for m in data.get("data", []) if m.get("id")]
                    if models:
                        self.base_url = cand_url
                        selected = configured_model if configured_model in models else models[0]
                        self.last_detected_model = selected
                        return True, selected, models
            except Exception:
                continue

        return False, "", []

    def get_offline_ready_summary(self) -> Tuple[bool, str, str]:
        """
        Check if an offline local model (LM Studio GGUF on any drive or Ollama on any drive)
        is available and ready for automatic launch on first translation.
        Returns: (available, backend_label, model_name)
        """
        backend = config.get("local_model_backend", "auto")
        configured_model = config.get("lm_studio_model", "")
        best = pick_best_local_model(configured_model, preferred_backend=backend)
        if not best:
            return False, "", ""
        b_label = "Ollama" if best.get("backend") == "ollama" else "LM Studio"
        return True, b_label, best.get("name") or best.get("id", "")

    def start_server_via_lms(self) -> Tuple[bool, str]:
        return start_lms_server()

    def detect_lang_names(self, text: str, src: str, tgt: str) -> Tuple[str, str]:
        """Resolve human-readable language names for prompting."""
        if src == "auto" and tgt == "auto":
            if re.search(r"[\u0400-\u04FF]", text):
                return "Russian", "English"
            return "English", "Russian"
        elif src == "auto":
            is_cyrillic = bool(re.search(r"[\u0400-\u04FF]", text))
            s_name = "Russian" if is_cyrillic else "English"
            t_info = get_language_info(tgt)
            t_name = f"{t_info.get('en_name', 'Russian')} ({t_info.get('name', 'Русский')})"
            return s_name, t_name
        elif tgt == "auto":
            s_info = get_language_info(src)
            s_name = f"{s_info.get('en_name', 'English')} ({s_info.get('name', 'Английский')})"
            t_name = "Russian" if "рус" in s_name.lower() or "cyrl" in s_name.lower() else "English"
            return s_name, t_name
        else:
            s_info = get_language_info(src)
            t_info = get_language_info(tgt)
            s_name = f"{s_info.get('en_name', src)} ({s_info.get('name', src)})"
            t_name = f"{t_info.get('en_name', tgt)} ({t_info.get('name', tgt)})"
            return s_name, t_name

    @staticmethod
    def _clean_llm_output(raw_text: str, reasoning: str = "") -> str:
        text = (raw_text or "").strip()
        if not text and reasoning:
            quotes = re.findall(r'["«]([^"»\n]{2,})["»]', reasoning)
            if quotes:
                text = quotes[-1].strip()

        if "<think>" in text:
            if "</think>" in text:
                text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
            else:
                quotes = re.findall(r'["«]([^"»\n]{2,})["»]', text)
                text = quotes[-1].strip() if quotes else text.replace("<think>", "").strip()

        if text.startswith("```") and text.endswith("```"):
            lines = text.split("\n")
            if len(lines) >= 3:
                text = "\n".join(lines[1:-1]).strip()

        return text

    def translate(
        self,
        text: str,
        src_lang: str = "auto",
        tgt_lang: str = "auto",
        force_refresh: bool = False,
    ) -> Tuple[str, float, str]:
        """
        Translate text via Local LLM (LM Studio / llama-server / Ollama).
        Returns: (translated_text, latency_ms, model_name)
        """
        clean_text = text.strip() if text else ""
        if not clean_text:
            return "", 0.0, ""

        s_name, t_name = self.detect_lang_names(clean_text, src_lang, tgt_lang)
        model_to_use = config.get("lm_studio_model") or self.last_detected_model or ""

        if config.get("auto_start_local_server", True):
            backend = config.get("local_model_backend", "auto")
            ok, msg, eff_url, eff_model = ensure_model_ready(model_to_use, backend=backend, require_vision=False)
            if ok:
                if eff_url:
                    self.base_url = eff_url
                if eff_model:
                    model_to_use = eff_model
            elif not is_port_listening("127.0.0.1", 1234, 0.1) and not is_port_listening("127.0.0.1", 11434, 0.1):
                raise RuntimeError(msg)

        if not model_to_use:
            model_to_use = "local-model"

        cache_key = (clean_text, src_lang, tgt_lang, model_to_use)
        if not force_refresh and cache_key in self._cache:
            cached_res, _, cached_mod = self._cache[cache_key]
            self.last_activity_time = time.time()
            return cached_res, 0.0, cached_mod

        is_qwen3 = "qwen3" in model_to_use.lower()
        no_think_suffix = "\n/no_think" if is_qwen3 else ""

        system_prompt = (
            f"You are a professional translator. Translate the text from {s_name} to {t_name}.\n"
            "Requirements:\n"
            "- Output ONLY the direct translation.\n"
            "- Do NOT include <think> tags, explanations, notes, greetings, or conversational filler.\n"
            f"- Preserve original formatting, bullet points, file paths, and technical terms.{no_think_suffix}"
        )
        user_content = f"Translate the following text to {t_name}:\n\n{clean_text}"

        word_count = len(clean_text.split())
        estimated_max_tokens = max(512, min(8192, word_count * 6 + 512))

        payload = {
            "model": model_to_use,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": float(config.get("lm_studio_temperature", 0.2)),
            "max_tokens": estimated_max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
            "stream": False,
        }

        url = self.get_api_url("chat/completions")
        start_time = time.perf_counter()

        try:
            resp = requests.post(
                url,
                json=payload,
                timeout=90,
                proxies={"http": None, "https": None},
            )
            if resp.status_code != 200:
                err_detail = resp.text[:400]
                try:
                    err_detail = resp.json().get("error", {}).get("message", err_detail)
                except Exception:
                    pass
                raise RuntimeError(f"HTTP {resp.status_code}: {err_detail}")

            data = resp.json()
            latency_ms = (time.perf_counter() - start_time) * 1000.0
            self.last_activity_time = time.time()

            choices = data.get("choices", [])
            if not choices:
                raise RuntimeError("Локальная LLM вернула пустой ответ.")

            msg = choices[0].get("message", {})
            raw_translation = msg.get("content", "")
            reasoning = msg.get("reasoning", "") or msg.get("reasoning_content", "")
            clean_translation = self._clean_llm_output(raw_translation, reasoning)

            used_model = data.get("model", model_to_use)
            self.last_detected_model = used_model

            if len(self._cache) > 200:
                self._cache.pop(next(iter(self._cache)))
            self._cache[cache_key] = (clean_translation, latency_ms, used_model)

            return clean_translation, latency_ms, used_model

        except requests.exceptions.Timeout:
            raise RuntimeError(
                "Таймаут ответа локальной LLM (> 90 сек).\n"
                "Сервер или видеопамять (VRAM) перегружены."
            )
        except requests.exceptions.ConnectionError:
            raise RuntimeError(
                f"Не удалось подключиться к локальной LLM ({self.base_url}).\n"
                "Откройте Настройки (⚙) → выберите доступную модель LM Studio или Ollama."
            )
        except Exception as e:
            raise RuntimeError(f"Ошибка локальной LLM: {str(e)}")

    def recognize_image(self, image_base64: str, prompt: Optional[str] = None) -> Tuple[str, float, str]:
        """
        Extract text from an image via Vision-Language LLM (automatically picking a Vision-capable
        model from LM Studio or Ollama if the current text model has no vision projector).
        """
        if not image_base64:
            return "", 0.0, ""

        model_to_use = config.get("lm_studio_model") or self.last_detected_model or ""

        if config.get("auto_start_local_server", True):
            backend = config.get("local_model_backend", "auto")
            ok, msg, eff_url, eff_model = ensure_model_ready(model_to_use, backend=backend, require_vision=True)
            if ok:
                if eff_url:
                    self.base_url = eff_url
                if eff_model:
                    model_to_use = eff_model
            elif not is_port_listening("127.0.0.1", 1234, 0.1) and not is_port_listening("127.0.0.1", 11434, 0.1):
                raise RuntimeError(msg)

        if not model_to_use:
            model_to_use = "local-model"

        if not prompt:
            prompt = (
                "Transcribe all text from this image accurately and completely. "
                "Output ONLY the extracted text, exactly as shown, preserving line breaks. "
                "Do NOT add any introduction, explanations, comments, or markdown code blocks."
            )

        payload = {
            "model": model_to_use,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{image_base64}"},
                        },
                    ],
                }
            ],
            "temperature": 0.1,
            "max_tokens": 2048,
            "stream": False,
        }

        url = self.get_api_url("chat/completions")
        start_time = time.perf_counter()

        try:
            resp = requests.post(
                url,
                json=payload,
                timeout=120,
                proxies={"http": None, "https": None},
            )
            if resp.status_code != 200:
                err_detail = resp.text[:400]
                try:
                    err_detail = resp.json().get("error", {}).get("message", err_detail)
                except Exception:
                    pass
                raise RuntimeError(f"HTTP {resp.status_code}: {err_detail}")

            data = resp.json()
            latency_ms = (time.perf_counter() - start_time) * 1000.0
            self.last_activity_time = time.time()

            choices = data.get("choices", [])
            if not choices:
                raise RuntimeError("Vision LLM вернула пустой ответ для изображения.")

            msg = choices[0].get("message", {})
            clean_text = self._clean_llm_output(msg.get("content", ""), msg.get("reasoning", "") or msg.get("reasoning_content", ""))
            used_model = data.get("model", model_to_use)
            return clean_text, latency_ms, used_model

        except requests.exceptions.Timeout:
            raise RuntimeError("Таймаут распознавания изображения (> 120 сек).")
        except requests.exceptions.ConnectionError:
            raise RuntimeError(f"Не удалось подключиться к Vision LLM по адресу {self.base_url}.")
        except Exception as e:
            raise RuntimeError(f"Ошибка Vision LLM: {str(e)}")


# Global singleton instance
lmstudio_translator = LMStudioTranslator()
