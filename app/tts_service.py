"""
Offline Windows Text-to-Speech (TTS) Service for Local Translator.
Uses Windows WinRT OneCore Voices (Irina, Pavel, Zira, David + any installed OS language pack)
with fallback to System.Speech SAPI5, playing asynchronously via standard winsound
with instant zero-latency stop on second click.
"""
import os
import re
import sys
import time
import wave
import base64
import subprocess
from typing import Optional

from PyQt6.QtCore import QObject, QThread, QTimer, QBuffer, QByteArray, QIODevice, pyqtSignal

from app.config import config, get_localappdata_dir
from app.audio_devices import find_qt_audio_output_device

RE_CYRILLIC = re.compile(r"[А-Яа-яЁёІіЇїЄєҐґ]")
RE_CJK = re.compile(r"[\u4e00-\u9fff]")
RE_KANA = re.compile(r"[\u3040-\u30ff]")


def detect_speech_lang(text: str, lang_hint: str = "auto") -> str:
    """Determine 2-letter language prefix ('ru', 'en', 'de', 'fr', etc.) for voice selection."""
    if lang_hint and lang_hint != "auto":
        code = lang_hint.lower().split("-")[0].split("_")[0]
        if len(code) == 2:
            return code

    cyr = len(RE_CYRILLIC.findall(text))
    lat = len(re.findall(r"[A-Za-z]", text))
    if RE_KANA.search(text):
        return "ja"
    if RE_CJK.search(text):
        return "zh"
    if cyr > 0 and cyr >= lat * 0.4:
        return "ru"
    return "en"


class _TtsSynthWorker(QThread):
    ready = pyqtSignal(int, str, float, str)  # req_id, wav_path, duration_sec, error

    def __init__(self, req_id: int, text: str, lang_code: str, out_wav: str):
        super().__init__()
        self.req_id = req_id
        self.text = text[:3500]
        self.lang_code = lang_code
        self.out_wav = out_wav

    def run(self):
        if sys.platform != "win32":
            self.ready.emit(self.req_id, "", 0.0, "Офлайн-озвучка поддерживается только в Windows.")
            return

        try:
            text_b64 = base64.b64encode(self.text.encode("utf-8")).decode("ascii")
            wav_escaped = self.out_wav.replace("'", "''")
            lang_escaped = self.lang_code.replace("'", "")

            ps_script = f"""
$ErrorActionPreference = 'Stop'
$txt = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{text_b64}'))
$outPath = '{wav_escaped}'
$langPref = '{lang_escaped}'
$done = $false

try {{
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
    $null = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType=WindowsRuntime]
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
    function Await($WinRtTask, $ResultType) {{
        $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
        $netTask = $asTask.Invoke($null, @($WinRtTask))
        $netTask.Wait(-1) | Out-Null
        $netTask.Result
    }}

    $synth = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
    $matched = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices | Where-Object {{ $_.Language.ToLower().StartsWith($langPref) }} | Select-Object -First 1
    if ($matched) {{ $synth.Voice = $matched }}

    $stream = Await ($synth.SynthesizeTextToStreamAsync($txt)) ([Windows.Media.SpeechSynthesis.SpeechSynthesisStream])
    $size = [uint32]$stream.Size
    $reader = New-Object Windows.Storage.Streams.DataReader($stream.GetInputStreamAt(0))
    $null = Await ($reader.LoadAsync($size)) ([uint32])
    $bytes = New-Object byte[] $size
    $reader.ReadBytes($bytes)
    [System.IO.File]::WriteAllBytes($outPath, $bytes)
    $reader.Dispose()
    $stream.Dispose()
    $synth.Dispose()
    $done = $true
}} catch {{
    $done = $false
}}

if (-not $done) {{
    Add-Type -AssemblyName System.Speech
    $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
    foreach ($gv in $s.GetInstalledVoices()) {{
        if ($gv.VoiceInfo.Culture.Name.ToLower().StartsWith($langPref)) {{
            $s.SelectVoice($gv.VoiceInfo.Name)
            break
        }}
    }}
    $s.SetOutputToWaveFile($outPath)
    $s.Speak($txt)
    $s.SetOutputToNull()
    $s.Dispose()
}}
"""
            b64_cmd = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")
            res = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", b64_cmd],
                capture_output=True,
                text=True,
                timeout=20,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if res.returncode != 0 or not os.path.isfile(self.out_wav) or os.path.getsize(self.out_wav) < 128:
                err_detail = (res.stderr or res.stdout or "Не удалось синтезировать речь.").strip()
                self.ready.emit(self.req_id, "", 0.0, err_detail[:220])
                return

            dur = 2.0
            try:
                with wave.open(self.out_wav, "rb") as wf:
                    frames = wf.getnframes()
                    rate = wf.getframerate()
                    if rate > 0:
                        dur = frames / float(rate)
            except Exception:
                dur = max(1.0, os.path.getsize(self.out_wav) / 32000.0)

            self.ready.emit(self.req_id, self.out_wav, dur, "")
        except Exception as e:
            self.ready.emit(self.req_id, "", 0.0, str(e))


class TtsService(QObject):
    """Non-blocking singleton offline speech synthesizer with instant stop."""

    state_changed = pyqtSignal(bool, str)  # (is_playing, active_tag)
    error_occurred = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._req_id = 0
        self._is_playing = False
        self._active_tag = ""
        self._worker: Optional[_TtsSynthWorker] = None
        self._slot_toggle = 0
        self._audio_sink = None
        self._audio_buf: Optional[QBuffer] = None
        self._audio_qba: Optional[QByteArray] = None

        self._finish_timer = QTimer(self)
        self._finish_timer.setSingleShot(True)
        self._finish_timer.timeout.connect(self._on_playback_ended)

    @property
    def is_playing(self) -> bool:
        return self._is_playing

    @property
    def active_tag(self) -> str:
        return self._active_tag

    def _stop_qt_sink(self):
        if self._audio_sink is not None:
            try:
                self._audio_sink.stop()
                self._audio_sink.deleteLater()
            except Exception:
                pass
            self._audio_sink = None
        if self._audio_buf is not None:
            try:
                self._audio_buf.close()
                self._audio_buf.deleteLater()
            except Exception:
                pass
            self._audio_buf = None
        self._audio_qba = None

    def stop(self):
        self._req_id += 1
        self._finish_timer.stop()
        self._stop_qt_sink()
        if sys.platform == "win32":
            try:
                import winsound
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass
        if self._is_playing or self._active_tag:
            self._is_playing = False
            self._active_tag = ""
            self.state_changed.emit(False, "")

    def toggle_speak(self, text: str, lang_hint: str = "auto", tag: str = "main"):
        clean = (text or "").strip()
        if not clean or clean.startswith("⏳") or clean.startswith("❌"):
            return

        if self._is_playing and self._active_tag == tag:
            self.stop()
            return

        self.stop()
        self._req_id += 1
        rid = self._req_id
        self._is_playing = True
        self._active_tag = tag
        self.state_changed.emit(True, tag)

        lang_code = detect_speech_lang(clean, lang_hint)
        self._slot_toggle = 1 - self._slot_toggle
        wav_path = os.path.join(get_localappdata_dir(), f"tts_out_{self._slot_toggle}.wav")

        self._worker = _TtsSynthWorker(rid, clean, lang_code, wav_path)
        self._worker.ready.connect(self._on_synth_ready)
        self._worker.start()

    def _play_wav_qt(self, wav_path: str) -> bool:
        """Play WAV directly on the user's selected playback device with configured volume via QAudioSink."""
        try:
            from PyQt6.QtMultimedia import QAudioFormat, QAudioSink
            with wave.open(wav_path, "rb") as wf:
                channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                rate = wf.getframerate()
                pcm_bytes = wf.readframes(wf.getnframes())
            if not pcm_bytes:
                return False

            fmt = QAudioFormat()
            fmt.setSampleRate(rate)
            fmt.setChannelCount(channels)
            if sampwidth == 2:
                fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            elif sampwidth == 1:
                fmt.setSampleFormat(QAudioFormat.SampleFormat.UInt8)
            elif sampwidth == 4:
                fmt.setSampleFormat(QAudioFormat.SampleFormat.Int32)
            else:
                return False

            out_dev = find_qt_audio_output_device()
            if out_dev.isNull() or not out_dev.isFormatSupported(fmt):
                return False

            self._stop_qt_sink()
            self._audio_qba = QByteArray(pcm_bytes)
            self._audio_buf = QBuffer(self)
            self._audio_buf.setBuffer(self._audio_qba)
            self._audio_buf.open(QIODevice.OpenModeFlag.ReadOnly)

            self._audio_sink = QAudioSink(out_dev, fmt, self)
            vol_pct = int(config.get("audio_output_volume", 80) or 0)
            self._audio_sink.setVolume(max(0.0, min(1.0, vol_pct / 100.0)))
            self._audio_sink.start(self._audio_buf)
            return True
        except Exception as e:
            print(f"[TTS] QAudioSink playback fallback: {e}")
            self._stop_qt_sink()
            return False

    def _on_synth_ready(self, rid: int, wav_path: str, duration_sec: float, err: str):
        if rid != self._req_id:
            return
        if err or not wav_path:
            self._is_playing = False
            self._active_tag = ""
            self.state_changed.emit(False, "")
            if err:
                self.error_occurred.emit(err)
            return

        if self._play_wav_qt(wav_path):
            self._finish_timer.start(max(300, int(duration_sec * 1000) + 200))
            return

        try:
            import winsound
            winsound.PlaySound(
                wav_path,
                winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
            )
            self._finish_timer.start(max(300, int(duration_sec * 1000) + 150))
        except Exception as e:
            self._is_playing = False
            self._active_tag = ""
            self.state_changed.emit(False, "")
            self.error_occurred.emit(str(e))

    def _on_playback_ended(self):
        self._stop_qt_sink()
        self._is_playing = False
        self._active_tag = ""
        self.state_changed.emit(False, "")


tts_service = TtsService()
