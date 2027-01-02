# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_all, collect_data_files

block_cipher = None

datas = []
binaries = []
hiddenimports = [
    'PyQt6.QtMultimedia',
    'numpy',
    'faster_whisper',
    'onnxruntime',
    'onnxruntime.capi._pybind_state',
    'pynput.keyboard._win32',
    'pynput.mouse._win32',
    'win32clipboard',
    'win32con',
    'win32com',
    'win32com.client',
    'pythoncom',
    'psutil',
    'requests',
    'urllib3',
    'certifi',
    'sentencepiece',
    'tokenizers',
    'winsound',
    'wave',
    'zipfile',
    'app.languages_data',
    'app.i18n',
    'app.theme',
    'app.ui_snippet',
    'app.ui_tray',
    'app.ui_popup',
    'app.ui_voice_hud',
    'app.voice_commands',
    'app.audio_devices',
    'app.tts_service',
    'app.hotkey_service',
    'app.local_models',
    'app.layout_converter',
    'app.speech_recognizer',
]

# Collect ctranslate2 package and DLLs
try:
    c2_datas, c2_binaries, c2_hidden = collect_all('ctranslate2')
    datas += c2_datas
    binaries += c2_binaries
    hiddenimports += c2_hidden
except Exception as e:
    print(f"Warning collecting ctranslate2: {e}")

# Collect faster_whisper Silero VAD ONNX assets
try:
    datas += collect_data_files('faster_whisper')
except Exception as e:
    print(f"Warning collecting faster_whisper data: {e}")

# Collect onnxruntime binaries (for fast Silero VAD speech segmentation)
try:
    ort_datas, ort_binaries, ort_hidden = collect_all('onnxruntime')
    datas += ort_datas
    binaries += ort_binaries
    hiddenimports += ort_hidden
except Exception as e:
    print(f"Warning collecting onnxruntime: {e}")

# Collect tokenizers data
try:
    datas += collect_data_files('tokenizers')
except Exception:
    pass

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'transformers', 'nltk', 'altair', 'uvicorn', 'gradio', 'fastapi', 'pandas',
        'av', 'torch', 'tensorflow', 'tensorboard', 'keras',
        'scipy', 'sklearn', 'skimage', 'bitsandbytes', 'numba', 'llvmlite', 'sympy',
        'cv2', 'PIL', 'matplotlib', 'IPython', 'notebook', 'tkinter', 'pytest'
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# Filter out heavy unneeded CUDA/Torch libraries while keeping ctranslate2, onnxruntime, and QtMultimedia
filtered_binaries = []
for b in a.binaries:
    b_dest = b[0].lower()
    b_src = b[1].lower() if len(b) > 1 and b[1] else ""
    if any(keep in b_dest or keep in b_src for keep in ('ctranslate2', 'onnxruntime', 'qt6multimedia', 'multimedia')):
        filtered_binaries.append(b)
        continue
    if any(k in b_dest or k in b_src for k in ('torch', 'c10', 'cublas', 'nvrtc', 'torchaudio', 'torchvision', 'cudnn')):
        continue
    filtered_binaries.append(b)
a.binaries = filtered_binaries

filtered_datas = []
for d in a.datas:
    d_dest = d[0].lower()
    d_src = d[1].lower() if len(d) > 1 and d[1] else ""
    if any(k in d_dest or k in d_src for k in ('torch', 'torchaudio', 'torchvision')):
        continue
    filtered_datas.append(d)
a.datas = filtered_datas

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='LocalTranslator',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(SPECPATH, 'images', 'icon.ico'),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='LocalTranslator',
)
