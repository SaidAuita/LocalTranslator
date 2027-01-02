"""
Windows CoreAudio Output Device Discovery, Volume Control & Anti-Echo Recording Muter.
Uses PyQt6.QtMultimedia.QMediaDevices for device enumeration and direct Windows CoreAudio
COM (IMMDeviceEnumerator + IAudioEndpointVolume via ctypes, zero extra dependencies)
for real-time output volume adjustment and automatic muting during microphone dictation
to eliminate headphone sidetone/echo.
"""
import sys
import ctypes
from ctypes import wintypes
from typing import List, Dict, Optional, Tuple

from app.config import config


def list_audio_output_devices() -> List[Dict[str, str]]:
    """Return available audio playback (output) devices via QtMultimedia."""
    devices: List[Dict[str, str]] = []
    try:
        from PyQt6.QtMultimedia import QMediaDevices
        for dev in QMediaDevices.audioOutputs():
            dev_id = bytes(dev.id()).decode("utf-8", errors="ignore")
            devices.append({
                "id": dev_id,
                "name": dev.description(),
            })
    except Exception as e:
        print(f"[AudioOut] Error listing audio outputs: {e}")
    return devices


def find_qt_audio_output_device(device_id: Optional[str] = None):
    """Resolve QAudioDevice for playback by saved ID, falling back to system default."""
    from PyQt6.QtMultimedia import QMediaDevices
    desired = device_id if device_id is not None else config.get("audio_output_device", "")
    if desired:
        for dev in QMediaDevices.audioOutputs():
            if bytes(dev.id()).decode("utf-8", errors="ignore") == desired:
                return dev
    return QMediaDevices.defaultAudioOutput()


# --- Windows CoreAudio COM helpers (IMMDeviceEnumerator / IAudioEndpointVolume) ---

if sys.platform == "win32":
    _ole32 = ctypes.windll.ole32

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", ctypes.c_uint32),
            ("Data2", ctypes.c_uint16),
            ("Data3", ctypes.c_uint16),
            ("Data4", ctypes.c_ubyte * 8),
        ]

        @classmethod
        def from_str(cls, s: str) -> "_GUID":
            g = cls()
            _ole32.CLSIDFromString(ctypes.c_wchar_p(s), ctypes.byref(g))
            return g

    _CLSID_MMDeviceEnumerator = _GUID.from_str("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
    _IID_IMMDeviceEnumerator = _GUID.from_str("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _IID_IAudioEndpointVolume = _GUID.from_str("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _CLSCTX_ALL = 0x17
    _E_RENDER = 0
    _E_CONSOLE = 0

    def _com_release(ptr: ctypes.c_void_p):
        if ptr and ptr.value:
            try:
                vt = ctypes.cast(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                release_fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])
                release_fn(ptr)
            except Exception:
                pass

    def _acquire_endpoint_volume(device_id: str = "") -> ctypes.c_void_p:
        """Obtain IAudioEndpointVolume* for specified render device_id (or default output if empty)."""
        _ole32.CoInitialize(None)
        p_enum = ctypes.c_void_p()
        hr = _ole32.CoCreateInstance(
            ctypes.byref(_CLSID_MMDeviceEnumerator),
            None,
            _CLSCTX_ALL,
            ctypes.byref(_IID_IMMDeviceEnumerator),
            ctypes.byref(p_enum),
        )
        if hr != 0 or not p_enum.value:
            return ctypes.c_void_p()

        p_dev = ctypes.c_void_p()
        p_vol = ctypes.c_void_p()
        try:
            vt_enum = ctypes.cast(ctypes.cast(p_enum, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
            hr_dev = -1
            if device_id:
                get_dev = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)
                )(vt_enum[5])
                hr_dev = get_dev(p_enum, device_id, ctypes.byref(p_dev))
            if hr_dev != 0 or not p_dev.value:
                get_def = ctypes.WINFUNCTYPE(
                    ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
                )(vt_enum[4])
                hr_dev = get_def(p_enum, _E_RENDER, _E_CONSOLE, ctypes.byref(p_dev))

            if hr_dev == 0 and p_dev.value:
                vt_dev = ctypes.cast(ctypes.cast(p_dev, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
                activate = ctypes.WINFUNCTYPE(
                    ctypes.c_long,
                    ctypes.c_void_p,
                    ctypes.POINTER(_GUID),
                    ctypes.c_uint32,
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p),
                )(vt_dev[3])
                activate(p_dev, ctypes.byref(_IID_IAudioEndpointVolume), _CLSCTX_ALL, None, ctypes.byref(p_vol))
        finally:
            _com_release(p_dev)
            _com_release(p_enum)

        return p_vol


def get_endpoint_volume_and_mute(device_id: str = "") -> Tuple[Optional[int], Optional[bool]]:
    """Return (volume_percent 0..100, is_muted) for a Windows audio output device."""
    if sys.platform != "win32":
        return (None, None)
    p_vol = _acquire_endpoint_volume(device_id)
    if not p_vol.value:
        return (None, None)
    try:
        vt = ctypes.cast(ctypes.cast(p_vol, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        get_scalar = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float))(vt[9])
        get_mute = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL))(vt[15])
        vol = ctypes.c_float(0.0)
        muted = wintypes.BOOL(0)
        hr1 = get_scalar(p_vol, ctypes.byref(vol))
        hr2 = get_mute(p_vol, ctypes.byref(muted))
        pct = int(round(max(0.0, min(1.0, vol.value)) * 100)) if hr1 == 0 else None
        is_m = bool(muted.value) if hr2 == 0 else None
        return (pct, is_m)
    except Exception:
        return (None, None)
    finally:
        _com_release(p_vol)


def set_endpoint_volume(device_id: str, volume_pct: int) -> bool:
    """Set master volume (0..100) for a Windows audio output device."""
    if sys.platform != "win32":
        return False
    p_vol = _acquire_endpoint_volume(device_id)
    if not p_vol.value:
        return False
    try:
        vt = ctypes.cast(ctypes.cast(p_vol, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        set_scalar = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_float, ctypes.c_void_p
        )(vt[7])
        scalar = max(0.0, min(1.0, float(volume_pct) / 100.0))
        return set_scalar(p_vol, ctypes.c_float(scalar), None) == 0
    except Exception:
        return False
    finally:
        _com_release(p_vol)


def set_endpoint_mute(device_id: str, muted: bool) -> bool:
    """Mute or unmute a Windows audio output device."""
    if sys.platform != "win32":
        return False
    p_vol = _acquire_endpoint_volume(device_id)
    if not p_vol.value:
        return False
    try:
        vt = ctypes.cast(ctypes.cast(p_vol, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
        set_m = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p
        )(vt[14])
        return set_m(p_vol, wintypes.BOOL(1 if muted else 0), None) == 0
    except Exception:
        return False
    finally:
        _com_release(p_vol)


class RecordingOutputMuter:
    """
    Safely mutes the configured playback device while microphone recording is active
    to eliminate headphone/speaker echo, and restores the exact previous mute state on stop.
    """

    def __init__(self):
        self._active = False
        self._muted_device_id = ""
        self._was_already_muted = False

    def mute_for_recording(self):
        if self._active or not config.get("stt_mute_output_on_record", True):
            return
        dev_id = config.get("audio_output_device", "") or ""
        _, cur_muted = get_endpoint_volume_and_mute(dev_id)
        if cur_muted is None:
            return
        self._muted_device_id = dev_id
        self._was_already_muted = bool(cur_muted)
        if not self._was_already_muted:
            if set_endpoint_mute(dev_id, True):
                self._active = True

    def restore(self):
        if not self._active:
            return
        try:
            if not self._was_already_muted:
                set_endpoint_mute(self._muted_device_id, False)
        finally:
            self._active = False
            self._muted_device_id = ""
            self._was_already_muted = False


recording_output_muter = RecordingOutputMuter()
