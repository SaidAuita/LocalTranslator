import os
import sys
import gc
import ctypes
import shutil
import subprocess
import json
import time
import threading
import urllib.request
from typing import List, Dict, Any, Optional, Tuple
from app.config import config, is_port_listening, get_windows_drives

CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

_model_load_lock = threading.Lock()
_managed_llama_proc: Optional[subprocess.Popen] = None
_managed_llama_model_id: Optional[str] = None
_managed_llama_has_vision: bool = False
_win32_job_handle: Optional[int] = None
_vram_stats_cache: Tuple[float, Optional[Tuple[int, int, int]]] = (0.0, None)


def _ensure_win32_kill_on_close_job() -> Optional[int]:
    """
    Create a Windows Job Object configured with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (0x2000).
    Any child llama-server.exe assigned to this job is guaranteed by the Windows kernel
    to terminate immediately when LocalTranslator exits, crashes, or is force-killed!
    """
    global _win32_job_handle
    if sys.platform != "win32":
        return None
    if _win32_job_handle:
        return _win32_job_handle
    try:
        from ctypes import wintypes

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        k32 = ctypes.windll.kernel32
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.CreateJobObjectW.restype = ctypes.c_void_p
        k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.SetInformationJobObject.restype = wintypes.BOOL

        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None

        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
        if not ok:
            return None
        _win32_job_handle = int(job)
        return _win32_job_handle
    except Exception as e:
        print(f"[VRAM JobObject] Warning: {e}")
        return None


def _bind_proc_to_job_object(proc: subprocess.Popen) -> bool:
    """Attach a spawned subprocess to our kill-on-close Win32 Job Object."""
    if sys.platform != "win32" or proc is None:
        return False
    job = _ensure_win32_kill_on_close_job()
    proc_handle = getattr(proc, "_handle", None)
    if not job or not proc_handle:
        return False
    try:
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        return bool(k32.AssignProcessToJobObject(ctypes.c_void_p(job), ctypes.c_void_p(int(proc_handle))))
    except Exception as e:
        print(f"[VRAM JobObject] Assign warning: {e}")
        return False


def get_gpu_vram_stats_mb(max_age_sec: float = 1.5) -> Optional[Tuple[int, int, int]]:
    """
    Query NVIDIA GPU VRAM usage in MB: returns (used_mb, free_mb, total_mb) or None if no NVIDIA GPU.
    Cached briefly via max_age_sec so UI polling is instantaneous.
    """
    global _vram_stats_cache
    now = time.time()
    if max_age_sec > 0 and _vram_stats_cache[1] is not None and (now - _vram_stats_cache[0]) <= max_age_sec:
        return _vram_stats_cache[1]
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.free,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1.5,
            creationflags=CREATE_NO_WINDOW,
        )
        if res.returncode == 0 and res.stdout.strip():
            first_line = res.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in first_line.split(",")]
            if len(parts) >= 3:
                stats = (int(float(parts[0])), int(float(parts[1])), int(float(parts[2])))
                _vram_stats_cache = (now, stats)
                return stats
    except Exception:
        pass
    return None


def terminate_llama_server_processes(all_system: bool = False) -> int:
    """
    Find and terminate background llama-server.exe processes (including orphans from prior runs!).
    - all_system=False: kills llama-server.exe running on port 1234 or from .lmstudio\\extensions\\backends.
    - all_system=True: global force cleanup — kills ALL llama-server.exe and Ollama GPU runner processes!
    Returns count of terminated processes.
    """
    killed_count = 0
    my_pid = os.getpid()
    try:
        import psutil
        targets = []
        for p in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
            try:
                pid = p.info.get("pid")
                if not pid or pid == my_pid:
                    continue
                pname = (p.info.get("name") or "").lower()
                exe = (p.info.get("exe") or "").lower()
                cmdline_list = p.info.get("cmdline") or []
                cmd_str = " ".join(cmdline_list).lower()

                is_llama = pname in ("llama-server.exe", "llama-server")
                if is_llama:
                    if all_system or "1234" in cmd_str or ".lmstudio" in exe or "extensions\\backends" in exe:
                        targets.append(p)
                        continue

                if all_system:
                    # Also catch Ollama GPU runner children holding VRAM
                    if pname in ("ollama_llama_server.exe", "ollama_llama_server"):
                        targets.append(p)
                    elif pname in ("ollama.exe", "ollama") and "runner" in cmd_str:
                        targets.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        for p in targets:
            try:
                p.terminate()
                killed_count += 1
            except Exception:
                pass

        if targets:
            _, alive = psutil.wait_procs(targets, timeout=2.0)
            for p in alive:
                try:
                    p.kill()
                except Exception:
                    pass
    except Exception as e:
        print(f"[VRAM Cleanup] psutil scan warning: {e}")

    if all_system and sys.platform == "win32":
        # Belt-and-suspenders fallback via taskkill in case psutil missed any llama-server.exe
        for img in ("llama-server.exe", "ollama_llama_server.exe"):
            try:
                r = subprocess.run(
                    ["taskkill", "/F", "/IM", img],
                    capture_output=True,
                    timeout=3,
                    creationflags=CREATE_NO_WINDOW,
                )
                if r.returncode == 0 and killed_count == 0:
                    killed_count += 1
            except Exception:
                pass

    # Wait briefly for Windows TCP stack to release port 1234
    if killed_count > 0:
        for _ in range(15):
            if not is_port_listening("127.0.0.1", 1234, timeout=0.06):
                break
            time.sleep(0.08)

    return killed_count


def cleanup_orphan_llama_servers_on_startup() -> int:
    """
    Detect stacked duplicate or oversized orphaned llama-server.exe processes on port 1234 at startup
    (caused by Windows SO_REUSEADDR port stacking from abnormal exits) and clean them automatically.
    """
    try:
        import psutil
        port_1234_procs = []
        vram = get_gpu_vram_stats_mb(max_age_sec=0.0)
        vram_overloaded = bool(vram and vram[2] > 0 and (vram[0] / vram[2]) >= 0.88)

        for p in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
            try:
                pname = (p.info.get("name") or "").lower()
                if pname not in ("llama-server.exe", "llama-server"):
                    continue
                cmd_str = " ".join(p.info.get("cmdline") or []).lower()
                exe = (p.info.get("exe") or "").lower()
                if "1234" in cmd_str or ".lmstudio" in exe:
                    port_1234_procs.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        # If 2+ llama-server processes are stacked on port 1234, or VRAM is >=88% choked by an orphan:
        if len(port_1234_procs) > 1 or (len(port_1234_procs) == 1 and vram_overloaded):
            print(f"[VRAM Guard] Обнаружено зависших процессов llama-server ({len(port_1234_procs)} шт.) — автоочистка...")
            return terminate_llama_server_processes(all_system=False)
    except Exception:
        pass
    return 0


def _read_windows_env_var(name: str) -> str:
    """Read environment variable from current process or Windows Registry (User/Machine)."""
    val = os.environ.get(name, "").strip()
    if val:
        return val
    if sys.platform == "win32":
        try:
            import winreg
            for hive, subkey in (
                (winreg.HKEY_CURRENT_USER, r"Environment"),
                (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
            ):
                try:
                    with winreg.OpenKey(hive, subkey) as key:
                        v, _ = winreg.QueryValueEx(key, name)
                        if v and str(v).strip():
                            return os.path.expandvars(str(v).strip())
                except OSError:
                    pass
        except Exception:
            pass
    return ""


def format_size(size_bytes: int) -> str:
    """Format bytes into readable MB or GB string."""
    if size_bytes >= 1024 ** 3:
        return f"{size_bytes / (1024 ** 3):.2f} GB"
    elif size_bytes >= 1024 ** 2:
        return f"{size_bytes / (1024 ** 2):.1f} MB"
    elif size_bytes > 0:
        return f"{size_bytes / 1024:.0f} KB"
    return ""


def find_lmstudio_app_exe() -> Optional[str]:
    """Check if LM Studio desktop application itself is actually present on disk."""
    home = os.path.expanduser("~")
    app_loc_json = os.path.join(home, ".lmstudio", ".internal", "app-install-location.json")
    if os.path.isfile(app_loc_json):
        try:
            with open(app_loc_json, "r", encoding="utf-8") as f:
                data = json.load(f)
                p = data.get("path", "")
                if p and os.path.isfile(p):
                    return p
        except Exception:
            pass

    candidates = [
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\LM Studio\LM Studio.exe"),
        os.path.expandvars(r"%PROGRAMFILES%\LM Studio\LM Studio.exe"),
    ]
    for drive in get_windows_drives():
        candidates.append(os.path.join(drive, "LMStudio", "LM Studio", "LM Studio.exe"))
        candidates.append(os.path.join(drive, "LM Studio", "LM Studio.exe"))
        candidates.append(os.path.join(drive, "Programs", "LM Studio", "LM Studio.exe"))

    for cand in candidates:
        if os.path.isfile(cand):
            return cand
    return None


def find_lms_cli() -> Optional[str]:
    """Find LM Studio CLI executable (lms / lms.exe)."""
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, ".lmstudio", "bin", "lms.exe"),
        os.path.join(home, ".lmstudio", "bin", "lms"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\LM Studio\resources\app\.webpack\bin\lms.exe"),
        os.path.expandvars(r"%PROGRAMFILES%\LM Studio\resources\app\.webpack\bin\lms.exe"),
    ]
    lms_app = find_lmstudio_app_exe()
    if lms_app:
        app_dir = os.path.dirname(lms_app)
        candidates.insert(0, os.path.join(app_dir, "resources", "app", ".webpack", "bin", "lms.exe"))

    for cand in candidates:
        if os.path.isfile(cand):
            return cand

    w = shutil.which("lms") or shutil.which("lms.exe")
    if w and os.path.isfile(w):
        return w
    return None


def find_llama_server_exe() -> Optional[str]:
    """
    Find standalone llama-server.exe inside ~/.lmstudio/extensions/backends/
    so we can serve GGUF models directly even when LM Studio app was moved or uninstalled!
    """
    home = os.path.expanduser("~")
    backends_dir = os.path.join(home, ".lmstudio", "extensions", "backends")
    if not os.path.isdir(backends_dir):
        return None

    found: List[Tuple[int, str, str]] = []
    try:
        for entry in os.listdir(backends_dir):
            full_dir = os.path.join(backends_dir, entry)
            exe_path = os.path.join(full_dir, "llama-server.exe")
            if os.path.isfile(exe_path):
                low = entry.lower()
                # Score priority: CUDA 12 > CUDA > Vulkan > AVX2
                if "cuda12" in low:
                    prio = 40
                elif "cuda" in low:
                    prio = 30
                elif "vulkan" in low:
                    prio = 20
                else:
                    prio = 10
                found.append((prio, entry, exe_path))
    except Exception:
        pass

    if not found:
        return None
    # Sort by priority descending, then version name descending
    found.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return found[0][2]


def find_ollama_cli() -> Optional[str]:
    """Find Ollama CLI executable (ollama / ollama.exe)."""
    candidates = [
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"),
        os.path.expandvars(r"%PROGRAMFILES%\Ollama\ollama.exe"),
    ]
    for drive in get_windows_drives():
        candidates.append(os.path.join(drive, "Ollama", "ollama.exe"))
        candidates.append(os.path.join(drive, "Programs", "Ollama", "ollama.exe"))

    for cand in candidates:
        if os.path.isfile(cand):
            return cand

    w = shutil.which("ollama") or shutil.which("ollama.exe")
    if w and os.path.isfile(w):
        return w
    return None


def get_lmstudio_model_dirs() -> List[str]:
    """
    Discover all directories where LM Studio models are stored, including custom moved
    folders from ~/.lmstudio/settings.json ('downloadsFolder', e.g. 'X:\\Models_LM')
    and common directories across drives.
    """
    dirs: List[str] = []

    def _add(p: Optional[str]):
        if p and os.path.isdir(p):
            norm = os.path.normpath(p)
            if norm not in dirs:
                dirs.append(norm)

    home = os.path.expanduser("~")
    settings_path = os.path.join(home, ".lmstudio", "settings.json")
    if os.path.isfile(settings_path):
        try:
            with open(settings_path, "r", encoding="utf-8") as f:
                st = json.load(f)
                for key in ("downloadsFolder", "modelsDirectory", "modelsFolder"):
                    val = st.get(key)
                    if isinstance(val, str) and val.strip():
                        _add(val.strip())
        except Exception:
            pass

    _add(os.path.join(home, ".lmstudio", "models"))

    for drive in get_windows_drives():
        for rel in ("Models_LM", os.path.join("LMStudio", "models"), os.path.join("Models", "LMStudio")):
            _add(os.path.join(drive, rel))

    return dirs


def get_ollama_manifest_dirs() -> List[str]:
    """
    Discover all Ollama 'manifests' directories across environment variables,
    Windows Registry ('OLLAMA_MODELS'), standard paths, and drives (e.g. 'X:\\Models_Ollama').
    """
    dirs: List[str] = []

    def _add_models_root(p: Optional[str]):
        if p and os.path.isdir(p):
            mf = os.path.join(p, "manifests")
            if os.path.isdir(mf):
                norm = os.path.normpath(mf)
                if norm not in dirs:
                    dirs.append(norm)

    env_ollama = _read_windows_env_var("OLLAMA_MODELS")
    if env_ollama:
        _add_models_root(env_ollama)

    home = os.path.expanduser("~")
    _add_models_root(os.path.join(home, ".ollama", "models"))
    _add_models_root(os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\models"))

    for drive in get_windows_drives():
        for rel in ("Models_Ollama", os.path.join("Ollama", "models"), os.path.join("Models", "Ollama")):
            _add_models_root(os.path.join(drive, rel))

    return dirs


def _is_vision_model_name(name: str) -> bool:
    low = name.lower()
    return any(k in low for k in ("-vl", "_vl", "vl:", "vision", "llava", "minicpm-v", "pixtral", "moondream", "gemma4", "gemma-4"))


def get_lmstudio_models() -> List[Dict[str, Any]]:
    """
    List all local models from LM Studio (works 100% offline even if models were moved to another drive
    or LM Studio app itself was moved/uninstalled).
    """
    models: List[Dict[str, Any]] = []
    seen_ids = set()

    # 1. Scan all LM Studio model directories directly on disk (fast, works offline, gives exact gguf + mmproj paths!)
    for models_dir in get_lmstudio_model_dirs():
        try:
            for root, _, files in os.walk(models_dir):
                gguf_files = [f for f in files if f.lower().endswith(".gguf")]
                if not gguf_files:
                    continue

                # Check if this directory has a multimodal vision projector (mmproj-*.gguf)
                mmproj_path = None
                for f in gguf_files:
                    fl = f.lower()
                    if fl.startswith("mmproj-") or ".mmproj" in fl:
                        mmproj_path = os.path.join(root, f)
                        break

                for f in gguf_files:
                    f_lower = f.lower()
                    if f_lower.startswith("mmproj-") or ".mmproj" in f_lower or f_lower.startswith("mtp-") or "embed" in f_lower:
                        continue

                    full_path = os.path.join(root, f)
                    try:
                        sz = os.path.getsize(full_path)
                    except Exception:
                        sz = 0
                    if sz < 50 * 1024 * 1024:  # skip tiny non-model shards < 50 MB
                        continue

                    rel_path = os.path.relpath(full_path, models_dir).replace("\\", "/")
                    if rel_path in seen_ids:
                        continue
                    seen_ids.add(rel_path)

                    name = os.path.splitext(f)[0]
                    clean_name = name.replace("-GGUF", "")
                    is_vision = bool(mmproj_path) or _is_vision_model_name(name)

                    models.append({
                        "id": rel_path,
                        "name": clean_name,
                        "size_str": format_size(sz),
                        "size_bytes": sz,
                        "backend": "lmstudio",
                        "gguf_path": full_path,
                        "mmproj_path": mmproj_path,
                        "is_vision": is_vision,
                        "params": "",
                        "quant": "",
                        "url": "http://127.0.0.1:1234/v1",
                    })
        except Exception as e:
            print(f"[LocalModels] Error scanning {models_dir}: {e}")

    # 2. If LM Studio server is currently online or CLI works and disk scan found nothing
    if not models:
        lms_bin = find_lms_cli()
        lms_app = find_lmstudio_app_exe()
        if lms_bin and (lms_app or is_port_listening("127.0.0.1", 1234, timeout=0.1)):
            try:
                res = subprocess.run(
                    [lms_bin, "ls", "--json"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=3,
                    creationflags=CREATE_NO_WINDOW,
                )
                if res.returncode == 0 and res.stdout.strip().startswith("["):
                    data = json.loads(res.stdout)
                    for item in data:
                        if item.get("type", "llm") == "embedding":
                            continue
                        model_key = item.get("modelKey") or item.get("path") or ""
                        if not model_key or model_key in seen_ids:
                            continue
                        seen_ids.add(model_key)
                        sz = item.get("sizeBytes", 0)
                        disp = item.get("displayName") or model_key
                        models.append({
                            "id": model_key,
                            "name": disp,
                            "size_str": format_size(sz),
                            "size_bytes": sz,
                            "backend": "lmstudio",
                            "gguf_path": item.get("path", ""),
                            "mmproj_path": None,
                            "is_vision": item.get("vision", False) or _is_vision_model_name(model_key),
                            "params": item.get("paramsString", ""),
                            "quant": "",
                            "url": "http://127.0.0.1:1234/v1",
                        })
            except Exception:
                pass

    return models


def get_ollama_models() -> List[Dict[str, Any]]:
    """
    List all local models from Ollama.
    Checks REST API -> CLI -> 100% offline manifest scan across custom OLLAMA_MODELS drives.
    """
    models: List[Dict[str, Any]] = []
    seen = set()

    # 1. REST API if server is running
    if is_port_listening("127.0.0.1", 11434, timeout=0.12):
        try:
            req = urllib.request.Request("http://127.0.0.1:11434/api/tags")
            with urllib.request.urlopen(req, timeout=1.2) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    for m in data.get("models", []):
                        name = m.get("name") or m.get("model", "")
                        if not name or name in seen:
                            continue
                        seen.add(name)
                        sz = m.get("size", 0)
                        models.append({
                            "id": name,
                            "name": name,
                            "size_str": format_size(sz),
                            "size_bytes": sz,
                            "backend": "ollama",
                            "is_vision": _is_vision_model_name(name),
                            "params": m.get("details", {}).get("parameter_size", ""),
                            "quant": m.get("details", {}).get("quantization_level", ""),
                            "url": "http://127.0.0.1:11434/v1",
                        })
                    if models:
                        return models
        except Exception:
            pass

    # 2. Direct disk scan of Ollama manifests (instant, works offline without starting daemon, finds X:\Models_Ollama)
    for mf_root in get_ollama_manifest_dirs():
        try:
            for root, _, files in os.walk(mf_root):
                for f in files:
                    full_path = os.path.join(root, f)
                    rel = os.path.relpath(full_path, mf_root).replace("\\", "/")
                    parts = rel.split("/")
                    # Format: registry.ollama.ai/<org_or_library>/<model>/<tag>
                    if len(parts) >= 3:
                        org = parts[1]
                        mname = parts[2]
                        tag = parts[3] if len(parts) >= 4 else "latest"
                        model_id = f"{mname}:{tag}" if org.lower() == "library" else f"{org}/{mname}:{tag}"
                        if model_id in seen:
                            continue
                        seen.add(model_id)

                        # Estimate blob total size from manifest JSON
                        sz_total = 0
                        has_projector = False
                        try:
                            with open(full_path, "r", encoding="utf-8") as mf_fp:
                                mf_json = json.load(mf_fp)
                                for layer in mf_json.get("layers", []):
                                    sz_total += int(layer.get("size", 0))
                                    mt = layer.get("mediaType", "")
                                    if "projector" in mt:
                                        has_projector = True
                        except Exception:
                            pass

                        models.append({
                            "id": model_id,
                            "name": model_id,
                            "size_str": format_size(sz_total),
                            "size_bytes": sz_total,
                            "backend": "ollama",
                            "is_vision": has_projector or _is_vision_model_name(model_id),
                            "params": "",
                            "quant": "",
                            "url": "http://127.0.0.1:11434/v1",
                        })
        except Exception as e:
            print(f"[LocalModels] Error scanning Ollama manifests {mf_root}: {e}")

    if models:
        return models

    # 3. CLI fallback
    ollama_bin = find_ollama_cli()
    if ollama_bin:
        try:
            env = os.environ.copy()
            env_om = _read_windows_env_var("OLLAMA_MODELS")
            if env_om:
                env["OLLAMA_MODELS"] = env_om
            res = subprocess.run(
                [ollama_bin, "list"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
                env=env,
                creationflags=CREATE_NO_WINDOW,
            )
            if res.returncode == 0 and res.stdout.strip():
                lines = [l.strip() for l in res.stdout.strip().split("\n") if l.strip()]
                for l in lines[1:]:
                    parts = l.split()
                    if len(parts) >= 4:
                        name = parts[0]
                        if name not in seen:
                            seen.add(name)
                            models.append({
                                "id": name,
                                "name": name,
                                "size_str": f"{parts[2]} {parts[3]}",
                                "size_bytes": 0,
                                "backend": "ollama",
                                "is_vision": _is_vision_model_name(name),
                                "params": "",
                                "quant": "",
                                "url": "http://127.0.0.1:11434/v1",
                            })
        except Exception:
            pass

    return models


def get_all_local_models() -> List[Dict[str, Any]]:
    """
    Return combined list of models from Ollama and LM Studio, ordered so models with
    available runtime engines appear first.
    """
    ollama_models = get_ollama_models()
    lms_models = get_lmstudio_models()

    has_lms_engine = bool(find_lmstudio_app_exe() or find_llama_server_exe() or is_port_listening("127.0.0.1", 1234, 0.08))
    has_ollama_engine = bool(find_ollama_cli() or is_port_listening("127.0.0.1", 11434, 0.08))

    if has_ollama_engine and not has_lms_engine:
        return ollama_models + lms_models
    return lms_models + ollama_models


def is_model_match(loaded: str, requested: str) -> bool:
    """Flexible model ID matching across LM Studio, llama-server, and Ollama naming conventions."""
    if not loaded or not requested:
        return False
    l_low = loaded.lower().strip()
    r_low = requested.lower().strip()
    if l_low == r_low or r_low in l_low or l_low in r_low:
        return True

    def _norm(s: str) -> str:
        base = s.replace("\\", "/").split("/")[-1]
        if base.endswith(".gguf"):
            base = base[:-5]
        if ":" in base:
            base = base.split(":")[0]
        for suf in ("-q4_k_m", "-q8_0", "-q4_0", "-q5_k_m", "-q6_k", "-it", "-instruct", "-gguf", "-qat"):
            base = base.replace(suf, "")
        return base.replace("-", "").replace("_", "").replace(".", "")

    nl, nr = _norm(l_low), _norm(r_low)
    return bool(nl and nr and (nl == nr or nr in nl or nl in nr))


def pick_best_local_model(
    requested_id: str = "",
    preferred_backend: str = "auto",
    require_vision: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Find exact/fuzzy match for requested_id among discovered local models,
    or automatically select the fastest high-quality translation/vision model available!
    """
    all_models = get_all_local_models()
    if not all_models:
        return None

    has_lms_runtime = bool(find_lmstudio_app_exe() or find_llama_server_exe() or is_port_listening("127.0.0.1", 1234, 0.08))
    has_ollama_runtime = bool(find_ollama_cli() or is_port_listening("127.0.0.1", 11434, 0.08))

    usable = []
    for m in all_models:
        b = m.get("backend")
        if b == "lmstudio" and not has_lms_runtime:
            continue
        if b == "ollama" and not has_ollama_runtime:
            continue
        if require_vision and not m.get("is_vision", False):
            continue
        usable.append(m)

    if not usable:
        if require_vision:
            # If no explicitly tagged vision model, allow all usable models as fallback
            return pick_best_local_model(requested_id, preferred_backend, require_vision=False)
        return None

    # 1. Exact or fuzzy match in preferred backend first
    if requested_id and requested_id not in ("default", "local-model"):
        if preferred_backend in ("lmstudio", "ollama"):
            for m in usable:
                if m.get("backend") == preferred_backend and is_model_match(m["id"], requested_id):
                    return m
        for m in usable:
            if is_model_match(m["id"], requested_id):
                return m

    # 2. Score models for fast, accurate translation (prefer 2B-12B models that load fast and fit comfortably in VRAM)
    vram_stats = get_gpu_vram_stats_mb(max_age_sec=5.0)
    max_pct = int(config.get("llm_max_vram_pct", 80) or 0)
    safe_vram_bytes = 0
    hard_vram_bytes = 0
    if vram_stats and vram_stats[2] > 0:
        total_mb = vram_stats[2]
        eff_pct = (max_pct / 100.0) if max_pct > 0 else 0.85
        safe_vram_bytes = int(max(1200, total_mb * eff_pct - 1400) * 1024 * 1024)
        hard_vram_bytes = int(max(1500, total_mb * 0.88) * 1024 * 1024)

    def _score(m: Dict[str, Any]) -> Tuple[int, int]:
        mid = m["id"].lower()
        b = m.get("backend", "")
        score = 0
        if preferred_backend != "auto" and b == preferred_backend:
            score += 25
        # Prefer active server backend so latency is 0s startup!
        if b == "ollama" and is_port_listening("127.0.0.1", 11434, 0.05) and _query_running_ollama_models():
            score += 30
        if b == "lmstudio" and is_port_listening("127.0.0.1", 1234, 0.05):
            score += 35
        # Prefer direct CUDA llama-server GGUF when Ollama daemon has empty /api/tags
        if b == "lmstudio" and m.get("gguf_path") and find_llama_server_exe():
            score += 15
        # Model family quality & speed balance for instant translation
        if any(k in mid for k in ("gemma-4-e2b", "qwen3-4b-instruct-2507", "gemma-4-e4b", "gemma4:latest", "qwen3.5-4b", "qwen3:4b", "qwen3:8b", "gemma-4-12b", "qwen3-vl:4b", "qwen3-vl-8b")):
            score += 40
        sz = m.get("size_bytes", 0)
        if safe_vram_bytes > 0 and sz > 0:
            if sz <= safe_vram_bytes:
                score += 30
            elif sz > hard_vram_bytes:
                score -= 120  # Never auto-pick gigantic 27B/70B Q8 models that exceed GPU VRAM!
            else:
                score -= 35
        elif 1_500_000_000 <= sz <= 10_000_000_000:
            score += 20
        elif sz > 16_000_000_000:
            score -= 40
        return (score, -sz)

    usable.sort(key=_score, reverse=True)
    return usable[0]


def free_comfyui_vram() -> bool:
    """Proactively tell ComfyUI (ports 8188/8189) to release cached models from VRAM before loading LLM."""
    freed = False
    for port in (8188, 8189):
        if is_port_listening("127.0.0.1", port, timeout=0.06):
            try:
                payload = json.dumps({"unload_models": True, "free_memory": True}).encode("utf-8")
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/free",
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=2.5) as resp:
                    if resp.status == 200:
                        freed = True
            except Exception:
                pass
    return freed


def get_active_lms_model() -> Optional[str]:
    """Check currently loaded model on port 1234 (LM Studio or managed llama-server)."""
    global _managed_llama_proc, _managed_llama_model_id
    if _managed_llama_proc is not None and _managed_llama_proc.poll() is None and _managed_llama_model_id:
        if is_port_listening("127.0.0.1", 1234, timeout=0.1):
            return _managed_llama_model_id

    if is_port_listening("127.0.0.1", 1234, timeout=0.12):
        # Try LM Studio v0 endpoint (checks actual 'loaded' state, not just catalog)
        try:
            req = urllib.request.Request("http://127.0.0.1:1234/api/v0/models")
            with urllib.request.urlopen(req, timeout=1.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                for item in data.get("data", []):
                    if str(item.get("state", "")).lower() == "loaded" and item.get("id"):
                        return item["id"]
        except Exception:
            pass

        # Fallback to standard OpenAI /v1/models (works for llama-server.exe and LM Studio)
        try:
            req = urllib.request.Request("http://127.0.0.1:1234/v1/models")
            with urllib.request.urlopen(req, timeout=1.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                items = data.get("data", [])
                if items:
                    return items[0].get("id")
        except Exception:
            pass
    return None


def _stop_managed_llama_server(kill_port_orphans: bool = True):
    """Stop our background llama-server.exe process AND any orphaned port-1234 llama-server instances."""
    global _managed_llama_proc, _managed_llama_model_id, _managed_llama_has_vision
    if _managed_llama_proc is not None:
        try:
            if _managed_llama_proc.poll() is None:
                _managed_llama_proc.terminate()
                try:
                    _managed_llama_proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    _managed_llama_proc.kill()
        except Exception:
            pass
    _managed_llama_proc = None
    _managed_llama_model_id = None
    _managed_llama_has_vision = False

    if kill_port_orphans and not find_lmstudio_app_exe():
        terminate_llama_server_processes(all_system=False)


def _compute_safe_llama_ngl_and_ctx(model_info: Dict[str, Any], wants_vision: bool) -> Tuple[int, int]:
    """
    Calculate safe GPU layers (-ngl) and context size (-c) so llama-server NEVER chokes GPU VRAM.
    Respects config['llm_max_vram_pct'] (default 80%).
    """
    ctx_size = 4096 if wants_vision else 2048
    max_pct = int(config.get("llm_max_vram_pct", 80) or 0)
    sz_bytes = int(model_info.get("size_bytes", 0) or 0)
    if max_pct <= 0 or sz_bytes <= 0:
        return 99, ctx_size

    # Query fresh (uncached) VRAM right after terminating any previous servers
    stats = get_gpu_vram_stats_mb(max_age_sec=0.0)
    if not stats or stats[2] <= 0:
        return 99, ctx_size

    used_mb, free_mb, total_mb = stats
    sz_mb = sz_bytes / (1024.0 * 1024.0)
    kv_overhead_mb = 1300.0 if wants_vision else 750.0
    cap_total_mb = total_mb * (max_pct / 100.0)
    budget_mb = min(float(free_mb), max(0.0, cap_total_mb - float(used_mb))) - kv_overhead_mb

    if sz_mb <= budget_mb:
        return 99, ctx_size

    if budget_mb <= 350.0:
        return 0, ctx_size

    # Proportional partial GPU offload so VRAM stays strictly within budget!
    fit_ratio = max(0.0, min(0.95, budget_mb / max(sz_mb, 1.0)))
    name_low = model_info.get("id", "").lower()
    if any(k in name_low for k in ("70b", "72b")):
        est_layers = 80
    elif any(k in name_low for k in ("27b", "30b", "32b", "34b")):
        est_layers = 64
    elif any(k in name_low for k in ("12b", "13b", "14b")):
        est_layers = 48
    else:
        est_layers = 36
    safe_ngl = max(1, min(est_layers - 1, int(est_layers * fit_ratio)))
    print(
        f"[VRAM Guard] Модель {sz_mb:.0f} МБ превышает бюджет VRAM ({budget_mb:.0f} МБ при лимите {max_pct}%). "
        f"Частичная выгрузка на GPU: -ngl {safe_ngl}/{est_layers}."
    )
    return safe_ngl, ctx_size


def start_direct_llama_server(model_info: Dict[str, Any]) -> Tuple[bool, str]:
    """
    Launch GGUF model directly via llama-server.exe on port 1234!
    Enforces strictly 1 llama-server instance on port 1234, attaches a Win32 kill-on-close Job Object,
    and respects the configured GPU VRAM percentage limit.
    """
    global _managed_llama_proc, _managed_llama_model_id, _managed_llama_has_vision

    llama_exe = find_llama_server_exe()
    gguf_path = model_info.get("gguf_path", "")
    if not llama_exe or not gguf_path or not os.path.isfile(gguf_path):
        return False, "Движок llama-server или GGUF файл модели не найден."

    # If already running this exact model (and vision requirement matches), reuse immediately!
    mmproj_path = model_info.get("mmproj_path")
    wants_vision = bool(mmproj_path and os.path.isfile(mmproj_path))
    if (
        _managed_llama_proc is not None
        and _managed_llama_proc.poll() is None
        and _managed_llama_model_id == model_info["id"]
        and (not wants_vision or _managed_llama_has_vision)
        and is_port_listening("127.0.0.1", 1234, timeout=0.1)
    ):
        return True, f"Модель '{model_info['name']}' активна."

    # Enforce strictly 1 model in VRAM: kill managed proc AND any orphaned llama-server.exe on port 1234!
    _stop_managed_llama_server(kill_port_orphans=False)
    killed_prev = terminate_llama_server_processes(all_system=False)
    freed_comfy = free_comfyui_vram()
    if killed_prev > 0 or freed_comfy:
        time.sleep(0.35)  # Allow WDDM GPU driver to update free VRAM stats before calculating -ngl

    safe_ngl, ctx_size = _compute_safe_llama_ngl_and_ctx(model_info, wants_vision)

    cmd = [
        llama_exe,
        "-m", gguf_path,
        "--host", "127.0.0.1",
        "--port", "1234",
        "-ngl", str(safe_ngl),
        "-c", str(ctx_size),
        "--parallel", "1",
    ]
    if wants_vision:
        cmd.extend(["--mmproj", mmproj_path])

    llama_env = os.environ.copy()
    llama_env["LLAMA_ARG_REASONING"] = "off"
    llama_env["LLAMA_ARG_THINK_BUDGET"] = "0"

    try:
        _managed_llama_proc = subprocess.Popen(
            cmd,
            cwd=os.path.dirname(llama_exe),
            env=llama_env,
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        _bind_proc_to_job_object(_managed_llama_proc)
        _managed_llama_model_id = model_info["id"]
        _managed_llama_has_vision = wants_vision

        # Poll /health or /v1/models until model finishes loading into VRAM (up to 35s)
        for _ in range(140):
            if _managed_llama_proc.poll() is not None:
                code = _managed_llama_proc.returncode
                _stop_managed_llama_server(kill_port_orphans=False)
                return False, f"llama-server завершился с кодом {code} (проверьте свободную память VRAM)."
            if is_port_listening("127.0.0.1", 1234, timeout=0.15):
                try:
                    req = urllib.request.Request("http://127.0.0.1:1234/health")
                    with urllib.request.urlopen(req, timeout=0.8) as resp:
                        if resp.status == 200:
                            ngl_note = "" if safe_ngl >= 99 else f" [-ngl {safe_ngl}]"
                            return True, f"Модель '{model_info['name']}' запущена{ngl_note}."
                except urllib.error.HTTPError as he:
                    # 503 means still loading weights into VRAM
                    if he.code != 503:
                        pass
                except Exception:
                    pass
            time.sleep(0.25)

        return is_port_listening("127.0.0.1", 1234, timeout=0.2), "Сервер llama-server запущен."
    except Exception as e:
        _stop_managed_llama_server(kill_port_orphans=False)
        return False, f"Ошибка запуска llama-server: {e}"


def start_lms_server() -> Tuple[bool, str]:
    """Start LM Studio server (or direct llama-server fallback if LM Studio app was moved)."""
    if is_port_listening("127.0.0.1", 1234, timeout=0.15):
        return True, "Локальный сервер (порт 1234) уже активен."

    lms_bin = find_lms_cli()
    lms_app = find_lmstudio_app_exe()
    if lms_bin and lms_app:
        try:
            res = subprocess.run(
                [lms_bin, "server", "start"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                creationflags=CREATE_NO_WINDOW,
            )
            out = (res.stdout + " " + res.stderr).lower()
            if res.returncode == 0 or "already running" in out or "port 1234" in out:
                for _ in range(25):
                    if is_port_listening("127.0.0.1", 1234, timeout=0.2):
                        return True, "Сервер LM Studio запущен (порт 1234)."
                    time.sleep(0.2)
        except Exception:
            pass

    # Fallback: launch direct llama-server with best discovered GGUF model!
    best_lms = pick_best_local_model(config.get("lm_studio_model", ""), preferred_backend="lmstudio")
    if best_lms and best_lms.get("backend") == "lmstudio" and best_lms.get("gguf_path"):
        return start_direct_llama_server(best_lms)

    # Second fallback: start Ollama if available!
    if find_ollama_cli():
        return start_ollama_server()

    return False, "Не найдено установленного приложения LM Studio или Ollama."


def load_lms_model(model_key: str, require_vision: bool = False) -> Tuple[bool, str]:
    """Load a specific model on port 1234 via LM Studio CLI or direct llama-server."""
    lms_models = get_lmstudio_models()
    matched_info = None
    for m in lms_models:
        if is_model_match(m["id"], model_key):
            matched_info = m
            break

    lms_bin = find_lms_cli()
    lms_app = find_lmstudio_app_exe()

    if lms_bin and lms_app:
        if not is_port_listening("127.0.0.1", 1234, timeout=0.15):
            start_lms_server()
        try:
            free_comfyui_vram()
            # Unload previous models to guarantee strictly 1 model in VRAM
            subprocess.run(
                [lms_bin, "unload", "--all"],
                capture_output=True,
                timeout=10,
                creationflags=CREATE_NO_WINDOW,
            )
            res = subprocess.run(
                [lms_bin, "load", "-y", model_key],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
                creationflags=CREATE_NO_WINDOW,
            )
            out = (res.stdout + "\n" + res.stderr).lower()
            if res.returncode == 0 or "loaded" in out or "successfully" in out:
                return True, f"Модель '{model_key}' загружена в LM Studio."
        except Exception:
            pass

    # Fallback: launch via embedded CUDA llama-server.exe directly from custom drive!
    if matched_info and matched_info.get("gguf_path"):
        return start_direct_llama_server(matched_info)

    best = pick_best_local_model(model_key, preferred_backend="lmstudio", require_vision=require_vision)
    if best and best.get("backend") == "lmstudio" and best.get("gguf_path"):
        return start_direct_llama_server(best)

    return False, f"Не удалось загрузить модель '{model_key}'."


def _query_running_ollama_models() -> List[str]:
    """Query currently running Ollama server for models it actually sees."""
    if not is_port_listening("127.0.0.1", 11434, timeout=0.12):
        return []
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/tags")
        with urllib.request.urlopen(req, timeout=1.2) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                return [m.get("name") or m.get("model", "") for m in data.get("models", []) if (m.get("name") or m.get("model"))]
    except Exception:
        pass
    return []


def start_ollama_server(required_model: str = "") -> Tuple[bool, str]:
    """
    Start Ollama server in background, preserving custom OLLAMA_MODELS drive path.
    If an existing Ollama daemon started at boot before the external models drive (e.g. X:\\Models_Ollama)
    mounted — so /api/tags is empty while manifests exist on disk — automatically restarts Ollama with OLLAMA_MODELS!
    """
    env = os.environ.copy()
    env_om = _read_windows_env_var("OLLAMA_MODELS")
    mf_dirs = get_ollama_manifest_dirs()
    if env_om and os.path.isdir(env_om):
        env["OLLAMA_MODELS"] = env_om
    elif mf_dirs:
        env["OLLAMA_MODELS"] = os.path.dirname(mf_dirs[0])

    if is_port_listening("127.0.0.1", 11434, timeout=0.15):
        live_models = _query_running_ollama_models()
        has_req = (not required_model) or any(is_model_match(m, required_model) for m in live_models)
        if live_models and has_req:
            return True, "Сервер Ollama уже запущен (порт 11434)."
        # Stale Ollama daemon without OLLAMA_MODELS mounted! Restart it cleanly if we have manifests on disk:
        if mf_dirs and find_ollama_cli():
            print("[LocalModels] Перезапуск Ollama с подключением папки моделей на другом диске:", env.get("OLLAMA_MODELS"))
            subprocess.call(["taskkill", "/F", "/IM", "ollama app.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            subprocess.call(["taskkill", "/F", "/IM", "ollama.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            time.sleep(0.6)
        elif live_models:
            return True, "Сервер Ollama активен."

    ollama_bin = find_ollama_cli()
    if not ollama_bin:
        return False, "Утилита 'ollama' не найдена. Установите Ollama или LM Studio."

    try:
        subprocess.Popen(
            [ollama_bin, "serve"],
            env=env,
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(30):
            if is_port_listening("127.0.0.1", 11434, timeout=0.2):
                return True, "Сервер Ollama успешно запущен (порт 11434)."
            time.sleep(0.2)
        return is_port_listening("127.0.0.1", 11434, timeout=0.2), "Сервер Ollama запускается..."
    except Exception as e:
        return False, f"Ошибка запуска Ollama: {e}"


def _ensure_single_ollama_model(target_model: str):
    """Unload any other loaded models in Ollama so VRAM never overflows (RyzenQuietPro pattern)."""
    if not is_port_listening("127.0.0.1", 11434, timeout=0.1):
        return
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/ps")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            for m in data.get("models", []):
                mname = m.get("name") or m.get("model") or ""
                if mname and not is_model_match(mname, target_model):
                    payload = json.dumps({"model": mname, "keep_alive": 0}).encode("utf-8")
                    ureq = urllib.request.Request(
                        "http://127.0.0.1:11434/api/generate",
                        data=payload,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    try:
                        urllib.request.urlopen(ureq, timeout=2.0).close()
                    except Exception:
                        pass
    except Exception:
        pass


def free_all_vram(global_force: bool = False) -> Tuple[bool, str]:
    """
    Free GPU VRAM:
    - global_force=False: unloads managed/port-1234 llama-server, LM Studio models, active Ollama models, and ComfyUI cache.
    - global_force=True: forceful system-wide AI VRAM purge — kills ALL llama-server.exe instances (including orphans on any port),
      all Ollama GPU runner processes, LM Studio loaded models, and ComfyUI VRAM cache, reporting exact GB freed!
    """
    before = get_gpu_vram_stats_mb(max_age_sec=0.0)
    details = []

    was_managed = _managed_llama_proc is not None
    _stop_managed_llama_server(kill_port_orphans=False)
    killed_procs = terminate_llama_server_processes(all_system=global_force)
    if was_managed or killed_procs > 0:
        cnt_txt = f" ({killed_procs} проц.)" if killed_procs > 0 else ""
        details.append(f"llama-server завершён{cnt_txt}")

    lms_bin = find_lms_cli()
    if lms_bin and (find_lmstudio_app_exe() or global_force):
        try:
            r = subprocess.run([lms_bin, "unload", "--all"], capture_output=True, timeout=5, creationflags=CREATE_NO_WINDOW)
            if r.returncode == 0:
                details.append("LM Studio очищена")
        except Exception:
            pass

    if is_port_listening("127.0.0.1", 11434, timeout=0.1):
        try:
            req = urllib.request.Request("http://127.0.0.1:11434/api/ps")
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                for m in data.get("models", []):
                    mname = m.get("name") or m.get("model") or ""
                    if mname:
                        payload = json.dumps({"model": mname, "keep_alive": 0}).encode("utf-8")
                        ureq = urllib.request.Request(
                            "http://127.0.0.1:11434/api/generate",
                            data=payload,
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        urllib.request.urlopen(ureq, timeout=2.0).close()
                        details.append(f"Ollama ({mname}) выгружена")
        except Exception:
            pass

    if free_comfyui_vram():
        details.append("ComfyUI очищен")

    gc.collect()
    if details or global_force:
        time.sleep(0.55)

    after = get_gpu_vram_stats_mb(max_age_sec=0.0)
    prefix = "🔥 Глобальная очистка VRAM" if global_force else "🧹 Очистка VRAM"
    if before and after and after[2] > 0:
        freed_mb = max(0, before[0] - after[0])
        used_gb = after[0] / 1024.0
        tot_gb = after[2] / 1024.0
        if freed_mb >= 100:
            freed_str = f"освобождено {freed_mb / 1024.0:.2f} ГБ"
        elif details:
            freed_str = ", ".join(details)
        else:
            freed_str = "зависших LLM-процессов нет"
        return True, f"{prefix}: {freed_str} • Занято {used_gb:.1f} / {tot_gb:.1f} ГБ"

    msg = f"{prefix}: " + (", ".join(details) if details else "видеопамять свободна.")
    return True, msg


def ensure_model_ready(
    model_id: str,
    backend: str = "auto",
    require_vision: bool = False,
) -> Tuple[bool, str, str, str]:
    """
    Ensure a local LLM backend server is running and a valid model is ready.
    Automatically resolves moved model folders, starts llama-server or Ollama,
    and falls back across backends if the primary backend is unavailable!

    Returns:
        (success: bool, message: str, effective_url: str, effective_model_id: str)
    """
    with _model_load_lock:
        # 1. If custom external URL is explicitly configured (not 1234 / 11434), leave it intact
        cfg_url = config.get("lm_studio_url", "http://127.0.0.1:1234/v1").rstrip("/")
        if backend == "custom" and ":1234" not in cfg_url and ":11434" not in cfg_url:
            return True, "Custom API endpoint", cfg_url, model_id or "default"

        # 2. Pick best matching or available model on disk
        chosen = pick_best_local_model(model_id, preferred_backend=backend, require_vision=require_vision)

        if chosen:
            eff_backend = chosen["backend"]
            eff_model = chosen["id"]
        else:
            # Determine fallback backend from URL/model syntax
            if backend == "auto":
                eff_backend = "ollama" if (":11434" in cfg_url or (":" in (model_id or "") and "/" not in (model_id or ""))) else "lmstudio"
            else:
                eff_backend = backend
            eff_model = model_id or "local-model"

        # --- Attempt Primary Backend ---
        if eff_backend == "ollama":
            ok, msg = start_ollama_server(required_model=eff_model)
            if ok:
                live = _query_running_ollama_models()
                if not live or any(is_model_match(m, eff_model) for m in live):
                    # Use exact canonical model tag reported by Ollama if matched
                    for m in live:
                        if is_model_match(m, eff_model):
                            eff_model = m
                            break
                    free_comfyui_vram()
                    _ensure_single_ollama_model(eff_model)
                    return True, msg, "http://127.0.0.1:11434/v1", eff_model

            # Fallback to LM Studio / llama-server if Ollama failed or didn't have the model blobs
            alt = pick_best_local_model("", preferred_backend="lmstudio", require_vision=require_vision)
            if alt and alt.get("backend") == "lmstudio":
                ok2, msg2 = load_lms_model(alt["id"], require_vision=require_vision)
                if ok2:
                    return True, msg2, "http://127.0.0.1:1234/v1", alt["id"]
            return False, msg, "http://127.0.0.1:11434/v1", eff_model

        else:  # lmstudio / llama-server
            # Check if port 1234 already serves this model
            active = get_active_lms_model()
            if active and is_model_match(active, eff_model) and (not require_vision or _managed_llama_has_vision or find_lmstudio_app_exe()):
                return True, f"Модель '{active}' готова.", "http://127.0.0.1:1234/v1", active

            ok, msg = load_lms_model(eff_model, require_vision=require_vision)
            if ok:
                new_active = get_active_lms_model() or eff_model
                return True, msg, "http://127.0.0.1:1234/v1", new_active

            # Automatic Fallback to Ollama if LM Studio / llama-server couldn't start!
            alt_ollama = pick_best_local_model("", preferred_backend="ollama", require_vision=require_vision)
            if alt_ollama and alt_ollama.get("backend") == "ollama":
                ok2, msg2 = start_ollama_server(required_model=alt_ollama["id"])
                if ok2:
                    free_comfyui_vram()
                    _ensure_single_ollama_model(alt_ollama["id"])
                    return True, f"Автопереключение на Ollama ({alt_ollama['id']})", "http://127.0.0.1:11434/v1", alt_ollama["id"]

            return False, msg, "http://127.0.0.1:1234/v1", eff_model
