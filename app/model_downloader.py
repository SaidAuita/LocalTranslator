import os
import time
import urllib.parse
import requests
from typing import Callable, Optional, List, Dict, Any
from app.config import (
    config,
    is_port_listening,
    resolve_nllb_model_dir,
    get_effective_models_root,
    find_existing_model_folder,
)

REPO_ID = "JustFrederik/nllb-200-distilled-1.3B-ct2-int8"
HF_BASE_URL = f"https://huggingface.co/{REPO_ID}/resolve/main"

MODEL_FILES = [
    "config.json",
    "sentencepiece.bpe.model",
    "shared_vocabulary.txt",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "model.bin",
]

# Faster-Whisper Speech-to-Text Model Catalog (direct CTranslate2 weights — no symlink privileges required!)
WHISPER_CATALOG: Dict[str, Dict[str, Any]] = {
    "turbo": {
        "repo_id": "deepdml/faster-whisper-large-v3-turbo-ct2",
        "folder": "faster-whisper-large-v3-turbo",
        "title": "Whisper Large-v3 Turbo (~809 MB)",
        "min_bin_bytes": 700_000_000,
        "files": [
            "config.json",
            "preprocessor_config.json",
            "tokenizer.json",
            "vocabulary.json",
            "model.bin",
        ],
    },
    "small": {
        "repo_id": "Systran/faster-whisper-small",
        "folder": "faster-whisper-small",
        "title": "Whisper Small (~465 MB)",
        "min_bin_bytes": 400_000_000,
        "files": [
            "config.json",
            "tokenizer.json",
            "vocabulary.txt",
            "model.bin",
        ],
    },
    "base": {
        "repo_id": "Systran/faster-whisper-base",
        "folder": "faster-whisper-base",
        "title": "Whisper Base (~145 MB)",
        "min_bin_bytes": 120_000_000,
        "files": [
            "config.json",
            "tokenizer.json",
            "vocabulary.txt",
            "model.bin",
        ],
    },
}


def resolve_whisper_model_dir(size_key: Optional[str] = None) -> str:
    """Resolve local directory for Faster-Whisper model, auto-discovering across all drives."""
    key = size_key or config.get("stt_model_size", "turbo")
    if key not in WHISPER_CATALOG:
        key = "turbo"
    spec = WHISPER_CATALOG[key]
    folder = spec["folder"]

    found = find_existing_model_folder(folder, "model.bin")
    if found:
        return found

    return os.path.join(get_effective_models_root(), folder)


def is_whisper_model_complete(size_key: Optional[str] = None) -> bool:
    """Check if the selected Faster-Whisper model is completely downloaded on disk."""
    key = size_key or config.get("stt_model_size", "turbo")
    if key not in WHISPER_CATALOG:
        key = "turbo"
    spec = WHISPER_CATALOG[key]
    target_dir = resolve_whisper_model_dir(key)
    if not os.path.isdir(target_dir):
        return False
    for f in spec["files"]:
        p = os.path.join(target_dir, f)
        if not os.path.isfile(p) or os.path.getsize(p) == 0:
            return False
    model_bin = os.path.join(target_dir, "model.bin")
    return os.path.getsize(model_bin) >= spec["min_bin_bytes"]


class ModelDownloader:
    """
    Resumable HTTP file downloader for both NLLB-200 1.3B and Faster-Whisper speech models.
    Works without Windows symlink permissions and automatically falls back from dead proxies to direct connection.
    """

    def __init__(
        self,
        target_dir: Optional[str] = None,
        proxy: Optional[str] = None,
        repo_id: str = REPO_ID,
        files_list: Optional[List[str]] = None,
        min_model_bin_bytes: int = 1_000_000_000,
    ):
        self._explicit_target = target_dir
        self.repo_id = repo_id
        self.base_url = f"https://huggingface.co/{repo_id}/resolve/main"
        self.files_list = files_list or list(MODEL_FILES)
        self.min_model_bin_bytes = min_model_bin_bytes
        self.proxy = proxy if proxy is not None else config.get("proxy", "")
        self.is_cancelled = False

    @property
    def target_dir(self) -> str:
        if self._explicit_target:
            return os.path.abspath(self._explicit_target)
        return resolve_nllb_model_dir()

    @classmethod
    def for_whisper(cls, size_key: Optional[str] = None, proxy: Optional[str] = None) -> "ModelDownloader":
        key = size_key or config.get("stt_model_size", "turbo")
        if key not in WHISPER_CATALOG:
            key = "turbo"
        spec = WHISPER_CATALOG[key]
        target = os.path.join(get_effective_models_root(), spec["folder"])
        # If already partially/fully present on another drive, resume there
        existing = resolve_whisper_model_dir(key)
        if os.path.isdir(existing):
            target = existing
        return cls(
            target_dir=target,
            proxy=proxy,
            repo_id=spec["repo_id"],
            files_list=spec["files"],
            min_model_bin_bytes=spec["min_bin_bytes"],
        )

    def get_proxies(self) -> Optional[dict]:
        if self.proxy:
            try:
                parsed = urllib.parse.urlparse(self.proxy)
                host = parsed.hostname or "127.0.0.1"
                port = parsed.port or 10808
                if is_port_listening(host, port, timeout=0.15):
                    return {"http": self.proxy, "https": self.proxy}
            except Exception:
                pass
        return None

    def is_model_complete(self) -> bool:
        tdir = self.target_dir
        if not os.path.isdir(tdir):
            return False
        for f in self.files_list:
            path = os.path.join(tdir, f)
            if not os.path.exists(path) or os.path.getsize(path) == 0:
                return False
        model_bin = os.path.join(tdir, "model.bin")
        if os.path.exists(model_bin) and os.path.getsize(model_bin) < self.min_model_bin_bytes:
            return False
        return True

    def cancel(self):
        self.is_cancelled = True

    def _request_with_fallback(self, method: str, url: str, **kwargs) -> requests.Response:
        """Try with configured proxy first (if active), then automatically fallback to direct internet."""
        proxies = self.get_proxies()
        if proxies:
            try:
                return requests.request(method, url, proxies=proxies, **kwargs)
            except Exception:
                pass
        return requests.request(method, url, proxies=None, **kwargs)

    def download_file(
        self,
        filename: str,
        progress_callback: Optional[Callable[[int, int, float, float, str], None]] = None,
    ) -> bool:
        tdir = self.target_dir
        os.makedirs(tdir, exist_ok=True)
        file_path = os.path.join(tdir, filename)
        url = f"{self.base_url}/{filename}"

        headers = {}
        existing_size = os.path.getsize(file_path) if os.path.exists(file_path) else 0

        total_size = 0
        try:
            head_resp = self._request_with_fallback(
                "HEAD",
                url,
                headers={"Accept-Encoding": "identity"},
                timeout=15,
                allow_redirects=True,
            )
            total_size = int(head_resp.headers.get("content-length", 0))
        except Exception:
            total_size = 0

        if total_size > 0 and existing_size >= total_size:
            if progress_callback:
                progress_callback(total_size, total_size, 0.0, 0.0, f"{filename} готов")
            return True

        if existing_size > 0:
            headers["Range"] = f"bytes={existing_size}-"
            mode = "ab"
            downloaded = existing_size
        else:
            mode = "wb"
            downloaded = 0

        try:
            resp = self._request_with_fallback(
                "GET",
                url,
                headers=headers,
                stream=True,
                timeout=30,
                allow_redirects=True,
            )
            if resp.status_code not in (200, 206):
                resp = self._request_with_fallback("GET", url, stream=True, timeout=30, allow_redirects=True)
                resp.raise_for_status()
                mode = "wb"
                downloaded = 0
            elif resp.status_code == 200 and mode == "ab":
                # Server ignored Range header; write from scratch to avoid corrupting file
                mode = "wb"
                downloaded = 0

            content_length = int(resp.headers.get("content-length", 0))
            total_bytes = (downloaded + content_length) if mode == "ab" else (content_length or total_size)

            start_time = time.time()
            last_ui_update = 0.0
            bytes_since_start = 0

            with open(file_path, mode) as fp:
                for chunk in resp.iter_content(chunk_size=1024 * 512):
                    if self.is_cancelled:
                        return False
                    if chunk:
                        fp.write(chunk)
                        downloaded += len(chunk)
                        bytes_since_start += len(chunk)

                        now = time.time()
                        elapsed = now - start_time
                        if elapsed > 0.25 and (now - last_ui_update) >= 0.15:
                            last_ui_update = now
                            speed_mb = (bytes_since_start / (1024 * 1024)) / elapsed
                            remaining = max(0, total_bytes - downloaded)
                            eta = (remaining / (speed_mb * 1024 * 1024)) if speed_mb > 0 else 0
                            if progress_callback:
                                progress_callback(downloaded, total_bytes, speed_mb, eta, f"Загрузка {filename}")

            if progress_callback:
                progress_callback(total_bytes or downloaded, total_bytes or downloaded, 0.0, 0.0, f"{filename} готов!")
            return True

        except Exception as e:
            if progress_callback:
                progress_callback(downloaded, total_size or downloaded, 0.0, 0.0, f"Ошибка: {str(e)}")
            raise e

    def download_all(
        self,
        progress_callback: Optional[Callable[[int, int, float, float, str], None]] = None,
    ) -> bool:
        self.is_cancelled = False
        for f in self.files_list:
            if self.is_cancelled:
                return False
            if not self.download_file(f, progress_callback):
                return False
        return self.is_model_complete()
