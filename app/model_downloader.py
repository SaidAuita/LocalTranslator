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
        "engine_type": "whisper",
        "marker_file": "model.bin",
        "min_bin_bytes": 120_000_000,
        "files": [
            "config.json",
            "tokenizer.json",
            "vocabulary.txt",
            "model.bin",
        ],
    },
    "parakeet_v3": {
        "repo_id": "istupakov/parakeet-tdt-0.6b-v3-onnx",
        "folder": "parakeet-tdt-0.6b-v3-onnx",
        "title": "NVIDIA Parakeet TDT 0.6B v3 INT8 (~630 MB)",
        "engine_type": "parakeet_onnx",
        "marker_file": "encoder-model.int8.onnx",
        "min_bin_bytes": 580_000_000,
        "files": [
            "config.json",
            "vocab.txt",
            "nemo128.onnx",
            "decoder_joint-model.int8.onnx",
            "encoder-model.int8.onnx",
        ],
    },
}


def resolve_whisper_model_dir(size_key: Optional[str] = None) -> str:
    """Resolve local directory for speech recognition model (Whisper or Parakeet ONNX) across all drives."""
    key = size_key or config.get("stt_model_size", "turbo")
    if key not in WHISPER_CATALOG:
        key = "turbo"
    spec = WHISPER_CATALOG[key]
    folder = spec["folder"]
    marker = spec.get("marker_file", "model.bin")

    found = find_existing_model_folder(folder, marker)
    if found:
        return found

    return os.path.join(get_effective_models_root(), folder)


def is_whisper_model_complete(size_key: Optional[str] = None) -> bool:
    """Check if the selected speech model (Whisper or Parakeet ONNX) is completely downloaded on disk."""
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
    marker = spec.get("marker_file", "model.bin")
    main_bin = os.path.join(target_dir, marker)
    return os.path.isfile(main_bin) and os.path.getsize(main_bin) >= spec["min_bin_bytes"]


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
        marker_file: str = "model.bin",
    ):
        self._explicit_target = target_dir
        self.repo_id = repo_id
        self.base_url = f"https://huggingface.co/{repo_id}/resolve/main"
        self.files_list = files_list or list(MODEL_FILES)
        self.min_model_bin_bytes = min_model_bin_bytes
        self.marker_file = marker_file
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
            marker_file=spec.get("marker_file", "model.bin"),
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
        main_bin = os.path.join(tdir, self.marker_file)
        if os.path.exists(main_bin) and os.path.getsize(main_bin) < self.min_model_bin_bytes:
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


def resolve_cudnn9_dir() -> str:
    """Return local folder for standalone NVIDIA cuDNN 9 DLLs inside models root."""
    found = find_existing_model_folder("cudnn9", "cudnn_ops64_9.dll")
    if found:
        return os.path.realpath(found)
    return os.path.join(get_effective_models_root(), "cudnn9")


def is_cudnn9_downloaded() -> bool:
    """Check if standalone cuDNN 9 runtime DLLs exist inside models/cudnn9."""
    tdir = resolve_cudnn9_dir()
    return (
        os.path.isdir(tdir)
        and os.path.isfile(os.path.join(tdir, "cudnn_ops64_9.dll"))
        and os.path.isfile(os.path.join(tdir, "cudnn_cnn64_9.dll"))
    )


class Cudnn9Downloader:
    """
    One-click downloader & extractor for official NVIDIA cuDNN 9 runtime (nvidia-cudnn-cu12 on PyPI).
    Enables Whisper CUDA GPU acceleration on laptops/PCs that have an NVIDIA GPU driver
    without requiring manual installation of NVIDIA CUDA / cuDNN Developer Toolkits.
    """

    # Pin to cuDNN 9.7.1.26 (CUDA 12 ABI compatible with CTranslate2 4.x; avoids cuDNN 9.20+ CUDA 13 ABI split)
    PYPI_JSON_URL = "https://pypi.org/pypi/nvidia-cudnn-cu12/9.7.1.26/json"

    def __init__(self, proxy: Optional[str] = None):
        self.proxy = proxy if proxy is not None else config.get("proxy", "")
        self.is_cancelled = False
        self.target_dir = os.path.join(get_effective_models_root(), "cudnn9")

    def cancel(self):
        self.is_cancelled = True

    def _get_proxies(self) -> Optional[dict]:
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

    def _request(self, method: str, url: str, **kwargs) -> requests.Response:
        proxies = self._get_proxies()
        if proxies:
            try:
                return requests.request(method, url, proxies=proxies, **kwargs)
            except Exception:
                pass
        return requests.request(method, url, proxies=None, **kwargs)

    def download_all(
        self,
        progress_callback: Optional[Callable[[int, int, float, float, str], None]] = None,
    ) -> bool:
        import zipfile
        self.is_cancelled = False
        os.makedirs(self.target_dir, exist_ok=True)

        if is_cudnn9_downloaded():
            return True

        if progress_callback:
            progress_callback(0, 100, 0.0, 0.0, "Поиск пакета NVIDIA cuDNN 9 на PyPI...")

        meta = self._request("GET", self.PYPI_JSON_URL, timeout=15).json()
        whl_url = ""
        whl_size = 0
        whl_name = "nvidia_cudnn_cu12.whl"
        for u in meta.get("urls", []):
            fname = u.get("filename", "")
            if "win_amd64" in fname and fname.endswith(".whl"):
                whl_url = u.get("url", "")
                whl_size = int(u.get("size", 0) or 0)
                whl_name = fname
                break

        if not whl_url:
            raise RuntimeError("Не удалось найти пакет nvidia-cudnn-cu12 (win_amd64) на PyPI.")

        part_path = os.path.join(self.target_dir, f"_{whl_name}.part")
        existing = os.path.getsize(part_path) if os.path.exists(part_path) else 0
        headers = {}
        if 0 < existing < whl_size:
            headers["Range"] = f"bytes={existing}-"
            mode = "ab"
            downloaded = existing
        elif whl_size > 0 and existing >= whl_size:
            mode = None
            downloaded = existing
        else:
            mode = "wb"
            downloaded = 0

        if mode is not None:
            resp = self._request("GET", whl_url, headers=headers, stream=True, timeout=30, allow_redirects=True)
            if resp.status_code == 200 and mode == "ab":
                mode = "wb"
                downloaded = 0
            resp.raise_for_status()
            clen = int(resp.headers.get("content-length", 0) or 0)
            total_bytes = (downloaded + clen) if mode == "ab" else (clen or whl_size)

            start_t = time.time()
            last_ui = 0.0
            since_start = 0

            with open(part_path, mode) as fp:
                for chunk in resp.iter_content(chunk_size=1024 * 512):
                    if self.is_cancelled:
                        return False
                    if chunk:
                        fp.write(chunk)
                        downloaded += len(chunk)
                        since_start += len(chunk)
                        now = time.time()
                        el = now - start_t
                        if el > 0.25 and (now - last_ui) >= 0.15:
                            last_ui = now
                            spd = (since_start / (1024 * 1024)) / el
                            rem = max(0, total_bytes - downloaded)
                            eta = (rem / (spd * 1024 * 1024)) if spd > 0 else 0
                            if progress_callback:
                                progress_callback(downloaded, total_bytes, spd, eta, "Загрузка библиотек NVIDIA cuDNN 9...")

        if self.is_cancelled:
            return False

        if progress_callback:
            progress_callback(whl_size or 100, whl_size or 100, 0.0, 0.0, "Распаковка DLL ускорения GPU (cuDNN 9)...")

        extracted = 0
        with zipfile.ZipFile(part_path, "r") as zf:
            for member in zf.namelist():
                low = member.lower()
                if low.endswith(".dll") and "/bin/cudnn" in low.replace("\\", "/"):
                    base_dll = os.path.basename(member)
                    dest_dll = os.path.join(self.target_dir, base_dll)
                    with zf.open(member) as src_f, open(dest_dll, "wb") as dst_f:
                        while True:
                            if self.is_cancelled:
                                return False
                            buf = src_f.read(1024 * 1024)
                            if not buf:
                                break
                            dst_f.write(buf)
                    extracted += 1

        try:
            os.remove(part_path)
        except Exception:
            pass

        if extracted > 0 and os.path.isfile(os.path.join(self.target_dir, "cudnn_ops64_9.dll")):
            config.set("cudnn_dll_dir", self.target_dir)
            return True
        raise RuntimeError("В архиве nvidia-cudnn-cu12 не найдены файлы cudnn_ops64_9.dll.")
