# 🌐 Local Translator • NLLB 1.3B & LM Studio (Vision OCR)

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-blue?logo=windows" alt="Platform" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-blue?logo=python" alt="Python" />
  <img src="https://img.shields.io/badge/GUI-PyQt6-green?logo=qt" alt="PyQt6" />
  <img src="https://img.shields.io/badge/Engine-CTranslate2%20CUDA%2FCPU-purple" alt="CTranslate2" />
  <img src="https://img.shields.io/badge/Model-Meta%20NLLB--200%201.3B%20INT8-orange" alt="NLLB" />
  <img src="https://img.shields.io/badge/LLM-LM%20Studio%20API-red" alt="LM Studio" />
  <img src="https://img.shields.io/badge/OCR-Vision%20LLM%20Snippet-teal" alt="Vision OCR" />
  <img src="https://img.shields.io/badge/Voice-Whisper%20%2B%20Parakeet%200.6B-blue" alt="Voice Input" />
  <img src="https://img.shields.io/badge/Version-v1.5.11-brightgreen" alt="Version" />
  <img src="https://img.shields.io/badge/License-MIT-brightgreen" alt="License" />
</p>

<p align="center">
  <b><a href="#english">English Documentation</a></b> | <b><a href="#русский">Русская документация</a></b>
</p>

---

<a name="english"></a>
# English

**Local Translator** is a fast, 100% private, and feature-rich desktop translation & voice dictation suite for Windows in the spirit of the classic *QTranslate*. It seamlessly pairs high-speed offline neural machine translation (**Meta NLLB-200 1.3B INT8** via **CTranslate2** + native C++ **SentencePiece**), studio-grade offline **Voice Input & Live Document Dictation** directly into MS Word and any app (**Faster-Whisper Large-v3-Turbo** on CUDA/CPU + fast CPU backup **NVIDIA Parakeet TDT 0.6B v3 ONNX**), customizable multilingual voice formatting commands, offline **TTS read-aloud**, Light & Dark themes, and local LLMs / Vision OCR from **LM Studio** or **Ollama** with bulletproof VRAM protection.

## 📸 Screenshots

<p align="center">
  <b>Side-by-Side Dual Model Comparison (NLLB 1.3B & LM Studio with Latency Metrics) & Screen OCR</b><br>
  <img src="images/LocalTranslator.png" alt="Local Translator Main Window" width="95%" />
</p>

<p align="center">
  <img src="images/LocalTranslator_01.png" alt="Settings Dialog" width="48%" />
  &nbsp;
  <img src="images/LocalTranslator_02.png" alt="12 UI Languages" width="48%" />
  <br>
  <i>Left: Engine & Hardware Settings (CUDA / CPU / LM Studio / Hotkeys). Right: 12 Interface Languages selector.</i>
</p>

---

## 🌟 Key Features

### 1. ⚡ Ultra-Fast Offline Neural Translation (Meta NLLB-200 1.3B)
* Runs **100% locally and offline** — zero telemetry, zero cloud data transfer.
* Accelerated by **CTranslate2** with NVIDIA CUDA (GPU) or optimized CPU INT8 execution.
* Near-instant translation with typical latencies of **30–80 ms** on modern GPUs.

### 2. 🎤 Studio Voice Input, Live Document Dictation & Voice Formatting (`Ctrl+Shift+M` / `Ctrl+Shift+Space`)
* **Live Streaming Dictation Directly into MS Word & Any App (`Ctrl+Shift+Space`)**: Non-activating floating HUD (`WS_EX_NOACTIVATE`) never steals focus from MS Word, browsers, or messengers. Dictated phrases stream directly into your cursor via Win32 Unicode `SendInput` (preserving clipboard contents) with a 2-line command cheat-sheet bar and `📌 Keep Open` pin mode.
* **12 Customizable Voice Formatting Commands (All 12 Languages)**: Control MS Word natively via COM Automation (or any editor via keyboard) using your custom trigger keyword (default `Command` / `Команда`): *New line*, *New paragraph*, *Heading 1 / Centered / Subheading* (with automatic Enter after heading), *Bulleted list*, **⚡ Short list** (automatically presses Enter after every spoken phrase for rapid item-by-item lists), *Numbered list*, *End list*, *Align center*, *Bold*, and *Undo*.
* **Dual Offline Speech Engines**:
  * **Faster-Whisper AI** (`Large-v3 Turbo`, `Small`, `Base`) with 1-click **NVIDIA cuDNN 9** download, multi-drive CUDA 12 isolation, and automatic CPU ↔ GPU VRAM-aware switching.
  * **NVIDIA Parakeet TDT 0.6B v3 (ONNX INT8)** — ultra-fast CPU backup engine for laptops/PCs without an NVIDIA GPU (25 European languages with auto-punctuation, zero VRAM used).
* **Adobe Audition-Style Waveform & Audio Controls**: Dual Peak+RMS waveform, LED VU meter, 2 dedicated start modes (*Auto-stop on pause* & *Continuous manual*), DSP 85 Hz laptop fan filter, AGC, Hotwords dictionary, playback device & volume control with **automatic headphone mute during recording** (eliminates sidetone/echo), and offline **TTS (`🔊`)** read-aloud.

### 3. 🤖 Local LLMs: LM Studio, Direct CUDA `llama-server` & Ollama (Multi-Drive + VRAM Guard)
* **Multi-Drive Model Discovery**: Automatically reads custom moved model folders from `~/.lmstudio/settings.json` (`downloadsFolder`), `OLLAMA_MODELS` (env & Windows Registry), and scans all drives (`C:`–`Z:`) for NLLB, Whisper, Parakeet, LM Studio, and Ollama models.
* **Headless Auto-Start & Direct `llama-server` Fallback**: Automatically starts LM Studio / Ollama servers in the background, or launches `.gguf` models directly via CUDA `llama-server` (with `mmproj` Vision support) even if the LM Studio GUI app was moved or uninstalled.
* **Bulletproof VRAM Protection & Global Force Purge**: Binds spawned `llama-server.exe` to a Windows **Job Object (`KILL_ON_JOB_CLOSE`)** so orphaned GPU processes can never accumulate, enforces configurable VRAM budget (`70% / 80% / 90%`) with smart `-ngl` layer capping, shows a live **`📊 VRAM X.X/Y ГБ`** badge in the top bar, and provides a 1-click **🔥 Global Force VRAM Purge** button (in Main Window, Settings, and System Tray).

### 4. ⚖️ Side-by-Side Dual Model Comparison (2 Models) & Themes (`☀️ / 🌙`)
* Translates text with both **NLLB-200** and **LM Studio / Ollama** simultaneously with millisecond latency metrics (`⚡ ms`) and instant on-the-fly **Dark / Light theme** switching, tabbed Settings (5 tabs), and configurable window close behavior (Stay in Tray vs. Exit).

### 4. 📷 Screen Snippet OCR via Vision-Language LLM (`Ctrl+Shift+S`)
* Built-in snipping overlay tool with multi-monitor and High-DPI physical coordinate support.
* Drag to select any text area on your screen (PDF, video subtitles, games, scanned documents).
* The screenshot is sent directly to LM Studio's multimodal endpoint (`/v1/chat/completions`) using vision models like **Qwen2-VL**, **MiniCPM-V**, **LLaVA**, or **Phi-3.5-Vision**.
* **Two-in-One Workflow**: recognized text is instantly placed into the **Source Text** window (available for copying/editing) and automatically translated into your target language!
* Also supports pasting screenshots directly from the clipboard.

### 5. 🎯 Floating HUD at Cursor (`Ctrl+Q`) & In-Place Replacement (`Ctrl+Shift+Q`)
* **`Ctrl+Q`**: Select text anywhere in Windows (browser, chat, document) and press `Ctrl+Q` to pop up a dark-mode floating HUD with instant translation right under your cursor.
* **`Ctrl+Shift+Q`**: Instantly replaces selected text in-place with its translation.

### 6. 🔄 Punto Switcher Layout Correction & Hotkey (`Pause` / `Ctrl+Shift+R` / `Ctrl+R`)
* **In-Place Layout Switching (<kbd>Pause</kbd>)**: Works just like classic Punto Switcher! Select any text typed in the wrong layout (`ghbdtn` or `руддщ`) and press <kbd>Pause</kbd> — it immediately flips the layout in-place in any Windows app.
* **Auto-Correction on Translate**: When translating text typed in the wrong layout (e.g., `ghbdtn, rfr ltkf?`), Local Translator intelligently recognizes the mistake, fixes it to `Привет, как дела?`, and translates it to `Hello, how are you?`.
* **Quick HUD & Main UI Controls**: Click the `[🔄]` button or press <kbd>Ctrl+R</kbd> / <kbd>Pause</kbd> to toggle the layout of the source text at any moment.
* **Full Customization**: Both hotkeys (<kbd>Pause</kbd> for layout switch, <kbd>Ctrl+Shift+R</kbd> for layout+translate) and the auto-correction toggle are configurable in Settings.

### 7. 🌍 200+ Languages with Intelligent Search
* Full FLORES-200 language coverage (202 languages).
* Smart substring autocompletion and recent language history pinning.
* **Locale-Aware Display**: Shows English names first (`German / Deutsch (Немецкий) [de]`, sorted A–Z) when using an international UI language, and Russian first (`Немецкий / Deutsch (German) [de]`, sorted А–Я) in Russian mode.
* Dedicated quick-switch buttons for **RU**, **EN**, and **Auto**.

### 7. 🌐 12 User Interface Languages
* Fully localized GUI with on-the-fly switching in Settings:
  English (default), Русский, Deutsch, Français, Español, Italiano, 中文 (Simplified), 日本語, Українська, Türkçe, Polski, Português.

### 8. 🖥️ Windows Tray & Silent Background Mode
* Minimizes to the system tray on close or starts minimized on Windows boot.
* Right-click tray menu provides quick access to Translator, Screen OCR, Settings, and Cache clearing.

---

## ⌨️ Global Shortcuts

| Shortcut | Action | Description |
|---|---|---|
| <kbd>Ctrl</kbd> + <kbd>Q</kbd> | **Popup Translation** | Shows floating translation window near cursor for selected text |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>Q</kbd> | **Replace In-Place** | Translates and replaces selected text directly in the active app |
| <kbd>Pause</kbd> | **Layout Switch (Punto)** | Converts keyboard layout of selected text in-place (RU ↔ EN) |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>R</kbd> | **Layout + Translate** | Converts layout of selected text and opens translation popup |
| <kbd>Ctrl</kbd> + <kbd>R</kbd> | **Toggle Layout in UI** | Toggles layout of source text in main window or popup |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>S</kbd> | **Screen Snippet OCR** | Dims screen, captures selected rectangle, extracts text via Vision LLM & translates |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>M</kbd> | **Voice Input (Translator)** | Starts/stops offline Whisper / Parakeet dictation in the translator window |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>Space</kbd> | **Global Dictation HUD** | Opens floating bar for live streaming dictation & voice formatting commands directly into MS Word / any app |
| <kbd>Ctrl</kbd> + <kbd>Enter</kbd> | **Translate** | Triggers translation in the main window |
| <kbd>Esc</kbd> | **Dismiss / Cancel** | Closes popup, settings dialog, or cancels screen snipping |

---

## 🔌 How to Connect Local Models (LM Studio & Ollama)

Local Translator automatically detects and connects to your locally installed AI models:

### 1. LM Studio Models
* **Automatic Detection**: Scans your LM Studio models directory (`~/.lmstudio/models`) and queries the LM Studio CLI (`lms ls`).
* **Model Selection**: Open **Settings** (⚙️) -> in the **LM Studio / Ollama** section, click the **Selected Model** dropdown. All downloaded models are listed with their exact size on disk (e.g. `[LM Studio] Gemma 4 E2B (4.11 GB)`, `[LM Studio] Qwen 3.8 27B (16.52 GB)`).
* **Headless Background Launch**: You don't need to manually keep the heavy LM Studio application open! If the server is offline, Local Translator automatically starts the headless server (`lms server start`) and loads the selected model into GPU/CPU memory (`lms load -y <model>`).
* **Direct Pre-Loading**: Click **▶ Load into Memory** in Settings to preheat the model into VRAM immediately.

### 2. Ollama Models
* **Automatic Detection**: Detects all installed Ollama models via `ollama list` and the local Ollama API (e.g. `[Ollama] qwen3:4b (2.33 GB)`).
* **Auto-Port Switching**: Selecting an Ollama model automatically routes requests to Ollama's OpenAI-compatible port (`http://127.0.0.1:11434/v1`).
* **Auto-Start**: If the Ollama service is stopped, Local Translator automatically initiates `ollama serve` in the background.

### 3. Reasoning Models Support
* When using modern thinking models such as **Qwen 3**, **Gemma 4**, or **DeepSeek-R1**, Local Translator automatically expands the token context window and filters out internal reasoning blocks (`<think>...</think>`), delivering only the clean, final translation.

---

## 🚀 Quick Start

### Option A: One-Click Windows Setup Installer or Portable ZIP (Recommended)
1. Download **[LocalTranslator-Setup-v1.5.11.exe](https://github.com/SaidAuita/LocalTranslator/releases/latest)** (graphical Windows installer, no admin rights needed, choose any drive for AI models) **or** the Portable ZIP **[LocalTranslator-v1.5.11-windows-x64.zip](https://github.com/SaidAuita/LocalTranslator/releases/latest)** (~129 MB).
2. Launch `LocalTranslator` — the built-in **Quick Setup Wizard (`🪄`)** automatically discovers existing models on any drive or lets you download NLLB 1.3B, Whisper / Parakeet Voice models, and NVIDIA cuDNN 9 in 1 click.

### Option B: Run from Python Source

```bash
# 1. Clone repository
git clone https://github.com/SaidAuita/LocalTranslator.git
cd LocalTranslator

# 2. Create virtual environment
python -m venv .venv
.venv\Scripts\activate

# 3. Install requirements
pip install -r requirements.txt

# 4. Launch
python main.py
```

---

## 🤖 Configuring LM Studio & Vision LLM OCR

### Text Translation via LM Studio
1. Launch **[LM Studio](https://lmstudio.ai/)**.
2. Download any text model (e.g. `Qwen2.5-7B-Instruct`, `Llama-3.1-8B-Instruct`, `Mistral-7B`, etc.).
3. Go to the **Developer / Local Server** tab in LM Studio and click **Start Server** (default: `http://localhost:1234`).
4. In Local Translator, choose the `LM Studio` or `2 Models` tab.

### Screen OCR with Vision Models
To use the **Screen Snippet OCR (`Ctrl+Shift+S`)** feature:
1. In LM Studio, load a multimodal Vision model:
   * **Qwen2-VL** (e.g. `Qwen2-VL-7B-Instruct-GGUF`) — *Highly recommended, outstanding multilingual OCR*
   * **MiniCPM-V 2.6**
   * **LLaVA 1.6 / LLaVA-NeXT**
   * **Phi-3.5-Vision**
2. Ensure the local server is running.
3. Press `Ctrl+Shift+S` anywhere in Windows, select any text area on your screen, and release the mouse!

---

## 📦 Building Standalone .EXE with PyInstaller

To build the self-contained portable Windows executable:

```bash
python build_exe.py
```
Or run `build_exe.bat`. The output will be generated in `dist/LocalTranslator/LocalTranslator.exe`.

---

<a name="русский"></a>
# Русский

**Local Translator** — быстрый, полностью автономный и конфиденциальный десктопный переводчик и студийный голосовой диктофон для Windows в стиле легендарного *QTranslate*. Объединяет сверхбыструю локальную нейросеть (**Meta NLLB-200 1.3B INT8** на **CTranslate2** + нативном C++ **SentencePiece**), офлайн **голосовой ввод и живую потоковую диктовку прямо в MS Word** (**Faster-Whisper Large-v3-Turbo** + быстрый CPU-резерв **NVIDIA Parakeet TDT 0.6B v3 ONNX**), 12 настраиваемых голосовых команд форматирования, офлайн-озвучку текста (**TTS**), Тёмную/Светлую темы и локальные LLM / Vision OCR из **LM Studio** или **Ollama** с надёжным контролем VRAM.

## 📸 Скриншоты

<p align="center">
  <b>Параллельный перевод двумя моделями (NLLB 1.3B и LM Studio с замером миллисекунд) и кнопка распознавания экрана</b><br>
  <img src="images/LocalTranslator.png" alt="Главное окно Local Translator" width="95%" />
</p>

<p align="center">
  <img src="images/LocalTranslator_01.png" alt="Окно настроек" width="48%" />
  &nbsp;
  <img src="images/LocalTranslator_02.png" alt="12 языков интерфейса" width="48%" />
  <br>
  <i>Слева: Настройки движков и ускорения (CUDA / CPU / LM Studio / Хоткеи). Справа: Выбор из 12 языков интерфейса.</i>
</p>

---

## 🌟 Основные возможности

### 1. ⚡ Мгновенный локальный перевод (Meta NLLB-200 1.3B)
* Работает **на 100% локально без интернета** — нулевая телеметрия, полная приватность данных.
* Аппаратное ускорение **CTranslate2** через NVIDIA CUDA (RTX / GTX) или оптимизированный CPU INT8.
* Время отклика: всего **30–80 мс** на современных видеокартах.

### 2. 🎤 Голосовой ввод, живая диктовка прямо в MS Word и голосовые команды (`Ctrl+Shift+M` / `Ctrl+Shift+Space`)
* **Живая потоковая диктовка прямо в открытый документ (`Ctrl+Shift+Space`)**: Плавающая панель HUD (`WS_EX_NOACTIVATE`) не перехватывает фокус у MS Word, браузера или мессенджера. Фразы печатаются на лету прямо в курсор через Win32 Unicode `SendInput` (не затирая буфер обмена), вверху отображается 2-строчная шпаргалка команд, есть режим закрепления `📌 Не закрывать`.
* **12 настраиваемых голосовых команд форматирования (для 12 языков)**: Управляйте стилями **MS Word** напрямую через COM Automation (или в любом редакторе) по настраиваемому ключевому слову (по умолчанию `Команда`): *новая строка*, *новый абзац*, *заголовок / по центру / подзаголовок* (с авто-Enter после заголовка), *список*, **⚡ короткий список** (автоматически нажимает `Enter` после каждой фразы для быстрого ввода пунктов), *нумерация*, *конец списка*, *по центру*, *жирный* и *отмена*.
* **Два офлайн-движка распознавания речи**:
  * **Faster-Whisper AI** (`Large-v3 Turbo`, `Small`, `Base`) с автопоиском и докачкой **NVIDIA cuDNN 9** в 1 клик, изоляцией CUDA 12 и автоматическим переключением CPU ↔ GPU по свободной VRAM.
  * **NVIDIA Parakeet TDT 0.6B v3 (ONNX INT8)** — сверхбыстрый CPU-движок для ноутбуков и ПК без видеокарты NVIDIA (25 языков с автопунктуацией, без расхода VRAM).
* **Звуковая волна в стиле Adobe Audition и аудио-комфорт**: Двухслойная волна Peak+RMS, светодиодный VU-метр, 2 отдельные кнопки записи (*автостоп* и *ручной*), DSP-фильтр шума кулера ноутбука (85 Гц), AGC, словарь терминов Hotwords, выбор устройства воспроизведения и **автоприглушение наушников во время записи** (убирает эхо), а также офлайн-озвучка текста **TTS (`🔊`)**.

### 3. 🤖 Локальные LLM: LM Studio, прямой CUDA `llama-server` и Ollama (автопоиск + защита VRAM)
* **Автопоиск перенесённых моделей**: Читает кастомную папку из `~/.lmstudio/settings.json` (`downloadsFolder`), переменную `OLLAMA_MODELS` из окружения и реестра Windows, а также сканирует все диски (`C:`–`Z:`) для NLLB, Whisper, Parakeet, LM Studio и Ollama.
* **Умный автозапуск и прямой `llama-server`**: Запускает сервер LM Studio или Ollama в фоне, либо напрямую поднимает `.gguf`-модель (с поддержкой `mmproj` для OCR) через CUDA `llama-server` даже без открытого GUI LM Studio.
* **Непробиваемый контроль видеопамяти (VRAM)**: Привязывает `llama-server.exe` к системному **Windows Job Object (`KILL_ON_JOB_CLOSE`)** (исключает процессы-сироты), соблюдает настраиваемый лимит VRAM (`70% / 80% / 90%`) с автоподбором слоёв `-ngl`, показывает живой индикатор **`📊 VRAM X.X/Y ГБ`** в шапке и даёт кнопку **🔥 Глобальной очистки VRAM** в 1 клик (в шапке окна, Настройках и системном трее).

### 4. ⚖️ Сравнение двух моделей (2 Models), 2 темы (`☀️ / 🌙`) и Настройки по вкладкам
* Параллельный перевод в **NLLB 1.3B** и локальной LLM с замером задержки (`⚡ ms`), мгновенное переключение **Тёмной и Светлой тем**, компактное 5-вкладочное окно Настроек и выбор действия при закрытии (`✕`).

### 4. 📷 Выделение части экрана и распознавание текста (Vision LLM OCR)
* Инструмент скриншотов с плавным затемнением экрана, поддержкой нескольких мониторов и High-DPI масштабирования Windows.
* Выделенный фрагмент отправляется в Vision-модель в LM Studio (**Qwen2-VL**, **MiniCPM-V**, **LLaVA**, **Phi-3.5-Vision**).
* **Сценарий 2-в-1**: распознанный текст помещается в окно оригинала (можно скопировать или отредактировать) и сразу автоматически переводится на целевой язык!
* Поддерживается также вставка скриншота напрямую из буфера обмена.

### 5. 🎯 Всплывающее окно у курсора (`Ctrl+Q`) и замена на месте (`Ctrl+Shift+Q`)
* **`Ctrl+Q`**: выделите текст в любом приложении Windows (браузер, Telegram, PDF, IDE) — у курсора мыши появится темное всплывающее окно с переводом.
* **`Ctrl+Shift+Q`**: автоматически заменяет выделенный текст его переводом прямо в исходной программе.

### 6. 🔄 Исправление неверной раскладки клавиатуры и хоткей Punto Switcher (`Pause` / `Ctrl+Shift+R` / `Ctrl+R`)
* **Смена раскладки на месте (<kbd>Pause</kbd>)**: Работает как в классическом Punto Switcher! Выделите текст, случайно набранный не в той раскладке (`ghbdtn` или `руддщ`), и нажмите <kbd>Pause</kbd> — текст будет мгновенно заменен на месте на правильный (`привет` или `hello`) в любом приложении Windows.
* **Автоматическое исправление при переводе**: При переводе текста с ошибочной раскладкой (например, `ghbdtn, rfr ltkf?`) программа автоматически определяет опечатку, исправляет её на `Привет, как дела?` и переводит на нужный язык (`Hello, how are you?`).
* **Кнопки переключения в интерфейсе**: Кнопка `[🔄 Раскладка]` и горячие клавиши <kbd>Ctrl+R</kbd> / <kbd>Pause</kbd> в основном окне и всплывающем окне позволяют в один клик сменить раскладку исходного текста.
* **Полная кастомизация**: Клавиша смены раскладки (<kbd>Pause</kbd>), сочетание для перевода со сменой раскладки (<kbd>Ctrl+Shift+R</kbd>) и тумблер автоисправления настраиваются в меню «Настройки».

### 7. 🌍 200+ языков с умным поиском
* Полная поддержка 202 языков стандарта FLORES-200.
* Автопоиск по подстроке и закрепление недавних языков (⭐).
* **Адаптация под локаль**: при английском интерфейсе первым отображается английское название (`German / Deutsch (Немецкий) [de]`, сортировка A–Z), при русском — русское (`Немецкий / Deutsch (German) [de]`, сортировка А–Я).
* Быстрые кнопки переключения: **RU**, **EN**, **Авто**.

### 7. 🌐 12 языков интерфейса
* Английский (по умолчанию), Русский, Немецкий, Французский, Испанский, Итальянский, Китайский, Японский, Украинский, Турецкий, Польский, Португальский.

### 8. 🖥️ Работа в системном трее Windows
* Сворачивание в трей при закрытии, автозапуск с Windows, меню быстрого доступа к OCR и очистке кэша.

---

## ⌨️ Таблица горячих клавиш

| Сочетание клавиш | Действие | Описание |
|---|---|---|
| <kbd>Ctrl</kbd> + <kbd>Q</kbd> | **Всплывающий перевод** | Показывает всплывающее окно перевода у курсора для выделенного текста |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>Q</kbd> | **Замена текста на месте** | Переводит и заменяет выделенный текст прямо в активном приложении |
| <kbd>Pause</kbd> | **Смена раскладки (Punto)** | Меняет раскладку выделенного текста на месте (RU ↔ EN) как в Punto Switcher |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>R</kbd> | **Раскладка + Перевод** | Меняет раскладку выделенного текста и открывает окно перевода |
| <kbd>Ctrl</kbd> + <kbd>R</kbd> | **Смена раскладки в UI** | Меняет раскладку текста в поле оригинала (в окне или попапе) |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>S</kbd> | **Скриншот OCR** | Затемняет экран, делает снимок выделенной области, распознает текст через Vision LLM и переводит |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>M</kbd> | **Голосовой ввод (окно)** | Запускает/останавливает офлайн-диктовку (Whisper / Parakeet) в окне переводчика |
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>Space</kbd> | **Диктовка в документ (HUD)** | Открывает плавающую панель живой диктовки и голосовых команд прямо в MS Word или любое окно |
| <kbd>Ctrl</kbd> + <kbd>Enter</kbd> | **Перевести** | Запускает перевод в основном окне |
| <kbd>Esc</kbd> | **Закрыть / Отмена** | Закрывает всплывающее окно или отменяет выделение фрагмента экрана |

---

## 🔌 Подключение локальных моделей (LM Studio и Ollama)

Local Translator автоматически определяет и управляет локальными моделями искусственного интеллекта на вашем компьютере:

### 1. Модели LM Studio
* **Автоматическое обнаружение**: Переводчик самостоятельно сканирует каталог моделей LM Studio (`~/.lmstudio/models`) и опрашивает консольную утилиту `lms ls`.
* **Выбор модели**: Откройте **Настройки** (⚙️) -> в блоке **LM Studio / Ollama** выберите модель из выпадающего списка. Для каждой модели отображается её источник и точный размер на диске в гигабайтах (например: `[LM Studio] Gemma 4 E2B (4.11 GB)`, `[LM Studio] Qwen 3.8 27B (16.52 GB)`).
* **Фоновый Headless-автозапуск**: Вам не нужно держать открытым тяжелое графическое окно LM Studio! Если сервер выключен, Local Translator в фоновом режиме запускает службу (`lms server start`) и загружает выбранную модель в память (`lms load -y <модель>`).
* **Предзагрузка в память**: Кнопка **▶ Загрузить в память** в настройках позволяет заранее отправить модель в VRAM видеокарты.

### 2. Модели Ollama
* **Автоматическое определение**: Переводчик определяет все скачанные модели Ollama через `ollama list` и локальный API (например: `[Ollama] qwen3:4b (2.33 GB)`).
* **Автоподстановка порта**: При выборе модели Ollama адрес запросов автоматически переключается на порт `http://127.0.0.1:11434/v1`.
* **Фоновый старт**: Если сервис Ollama не был запущен, переводчик самостоятельно поднимает `ollama serve` в фоне.

### 3. Поддержка Reasoning-моделей
* При работе с моделями рассуждений нового поколения (**Qwen 3**, **Gemma 4**, **DeepSeek-R1**) программа автоматически расширяет лимит токенов и вырезает скрытые блоки мыслей `<think>...</think>`, выводя в окно перевода только чистый результат.

---

## 🚀 Быстрый старт

### Вариант A: Графический установщик Setup или портативный архив (Рекомендуется)
1. Скачайте **[LocalTranslator-Setup-v1.5.11.exe](https://github.com/SaidAuita/LocalTranslator/releases/latest)** (установщик для Windows без прав администратора, с выбором любого диска для моделей, ярлыками и деинсталлятором) **или** портативный архив **[LocalTranslator-v1.5.11-windows-x64.zip](https://github.com/SaidAuita/LocalTranslator/releases/latest)** (~129 МБ).
2. Запустите `LocalTranslator` — встроенный **Мастер настройки (`🪄`)** сам найдёт модели на всех дисках или скачает NLLB 1.3B, модели речи Whisper / Parakeet и NVIDIA cuDNN 9 в 1 клик.

### Вариант B: Запуск из исходного кода Python

```bash
# 1. Клонировать репозиторий
git clone https://github.com/SaidAuita/LocalTranslator.git
cd LocalTranslator

# 2. Создать виртуальное окружение
python -m venv .venv
.venv\Scripts\activate

# 3. Установить зависимости
pip install -r requirements.txt

# 4. Запустить
python main.py
```

---

## 🤖 Настройка LM Studio и Vision OCR

1. Установите и запустите **[LM Studio](https://lmstudio.ai/)**.
2. Для текстового перевода загрузите любую модель (например, `Qwen2.5-7B-Instruct`, `Llama-3.1-8B-Instruct`).
3. Для распознавания скриншотов (**Ctrl+Shift+S**) загрузите Vision-модель:
   * **Qwen2-VL** (`Qwen2-VL-7B-Instruct-GGUF`) — *лучшее качество мультиязычного OCR*
   * **MiniCPM-V 2.6**
   * **LLaVA 1.6**
4. Во вкладке **Local Server** запустите сервер (кнопка *Start Server*, порт `1234`).

---

## 📦 Сборка в автономный .EXE через PyInstaller

```bash
python build_exe.py
```
Или запустите `build_exe.bat`. Готовая сборка находится в `dist/LocalTranslator/LocalTranslator.exe`.

---

## 📁 Структура проекта

```
LocalTranslator/
├── app/
│   ├── config.py              # Менеджер настроек (JSON) и автопоиск дисков/моделей
│   ├── languages_data.py      # 202 языка FLORES, адаптивные имена и сортировка
│   ├── i18n.py                # Локализация на 12 языков и функция tr()
│   ├── theme.py               # Тёмная и Светлая темы (Fusion) + волна Adobe Audition и VU-метр
│   ├── translator_nllb.py     # Локальный движок NLLB 1.3B (CTranslate2 + нативный SentencePiece)
│   ├── translator_lmstudio.py # Клиент LM Studio / Ollama (текст и Vision OCR)
│   ├── local_models.py        # Автопоиск LLM, Job Object, контроль бюджета VRAM и глобальная очистка
│   ├── speech_recognizer.py   # Faster-Whisper (CUDA/CPU) + Parakeet TDT 0.6B ONNX + DSP/AGC
│   ├── voice_commands.py      # 12 настраиваемых голосовых команд (включая «Короткий список») + MS Word COM
│   ├── audio_devices.py       # Windows CoreAudio: громкость вывода и автоприглушение при записи
│   ├── tts_service.py         # Офлайн-озвучка текста Windows WinRT / SAPI5 через QAudioSink
│   ├── model_downloader.py    # Загрузчик NLLB, Whisper, Parakeet и cuDNN 9 с докачкой
│   ├── hotkey_service.py      # Глобальные хоткеи, SendInput Unicode и буфер обмена Windows
│   ├── ui_snippet.py          # Виджет выделения части экрана (High-DPI OCR)
│   ├── ui_popup.py            # Всплывающее окно у курсора (HUD)
│   ├── ui_voice_hud.py        # Плавающая панель живой диктовки в документ (WS_EX_NOACTIVATE)
│   ├── ui_main.py             # Главное окно, 5-вкладочные Настройки и Мастер настройки
│   └── ui_tray.py             # Иконка и меню в трее Windows
├── installer/                 # Графический однофайловый установщик .NET 8 WinForms
├── images/                    # Скриншоты для документации
├── models/                    # Локальные модели NLLB / Whisper / Parakeet (не коммитятся)
├── build_app.spec             # Спецификация PyInstaller
├── build_exe.py               # Скрипт сборки EXE, Portable ZIP и Setup.exe
├── requirements.txt           # Зависимости Python
├── config.example.json        # Пример конфигурации
├── LICENSE                    # Лицензия MIT
└── main.py                    # Главная точка входа
```

---

## 📄 Лицензия

Проект распространяется под открытой лицензией [MIT License](LICENSE).
