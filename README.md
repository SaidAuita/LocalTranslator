# 🌐 Local Translator • NLLB 1.3B & LM Studio (Vision OCR)

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-blue?logo=windows" alt="Platform" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-blue?logo=python" alt="Python" />
  <img src="https://img.shields.io/badge/GUI-PyQt6-green?logo=qt" alt="PyQt6" />
  <img src="https://img.shields.io/badge/Engine-CTranslate2%20CUDA%2FCPU-purple" alt="CTranslate2" />
  <img src="https://img.shields.io/badge/Model-Meta%20NLLB--200%201.3B%20INT8-orange" alt="NLLB" />
  <img src="https://img.shields.io/badge/LLM-LM%20Studio%20API-red" alt="LM Studio" />
  <img src="https://img.shields.io/badge/OCR-Vision%20LLM%20Snippet-teal" alt="Vision OCR" />
  <img src="https://img.shields.io/badge/Voice-Faster--Whisper%20AI-blue" alt="Voice Input" />
  <img src="https://img.shields.io/badge/Version-v1.4.3-brightgreen" alt="Version" />
  <img src="https://img.shields.io/badge/License-MIT-brightgreen" alt="License" />
</p>

<p align="center">
  <b><a href="#english">English Documentation</a></b> | <b><a href="#русский">Русская документация</a></b>
</p>

---

<a name="english"></a>
# English

**Local Translator** is a fast, 100% private, and feature-rich desktop translation tool for Windows in the spirit of the classic *QTranslate*. It seamlessly pairs high-speed offline neural machine translation (**Meta NLLB-200 1.3B INT8** via **CTranslate2**), smartphone-style offline **Voice Input** (**Faster-Whisper** Large-v3-Turbo / Small / Base), and any local Large Language Models and Vision-Language models from **LM Studio** or **Ollama** (including models moved to other drives).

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

### 2. 🎤 Smartphone-Style Offline Voice Input (Faster-Whisper AI, `Ctrl+Shift+M`)
* **Speak and Translate Instantly**: Dictate into any microphone via native Windows WASAPI (`PyQt6.QtMultimedia` with automatic resampling for any mic) — zero external audio drivers required.
* **Smartphone Experience**: Live streaming text preview while you speak, real-time volume level meter, **automatic stop on speech pause (~1.8 s)**, anti-hallucination filter, and automatic translation upon completion.
* **3 Offline Whisper Models (1-Click Download)**: Choose between **Large-v3 Turbo** (~809 MB, flagship accuracy & speed), **Small** (~465 MB), or **Base** (~145 MB). Automatically uses CUDA + cuDNN 9 when installed, or seamlessly falls back to fast multi-threaded **CPU INT8** with zero crashes on any laptop.

### 3. 🤖 Local LLMs: LM Studio, Direct CUDA `llama-server` & Ollama (Multi-Drive Auto-Discovery)
* **Multi-Drive Model Discovery**: Automatically reads custom moved model folders from `~/.lmstudio/settings.json` (`downloadsFolder`), `OLLAMA_MODELS` (env & Windows Registry), and scans all drives (`C:`–`Z:`) for NLLB, Whisper, LM Studio, and Ollama models.
* **Headless Auto-Start & Direct `llama-server` Fallback**: Automatically starts LM Studio / Ollama servers in the background, or launches `.gguf` models directly via CUDA `llama-server` (with `mmproj` Vision support) even if the LM Studio GUI app was moved or uninstalled.
* **Smart VRAM Management**: Proactively frees ComfyUI VRAM (`:8188`/`:8189`), enforces strictly 1 LLM in VRAM, disables wasted `<think>` reasoning chains (`LLAMA_ARG_REASONING=off`), and auto-unloads VRAM when idle.

### 3. ⚖️ Side-by-Side Dual Model Comparison (2 Models)
* Translates text with both **NLLB-200** and **LM Studio** simultaneously.
* Displays both outputs side-by-side with real-time response latency metrics in milliseconds (`⚡ ms`) and one-click copy buttons.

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
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>M</kbd> | **Voice Input (Mic)** | Starts/stops offline Whisper voice dictation with live preview & auto-translate |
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
1. Download **[LocalTranslator-Setup-v1.4.3.exe](https://github.com/SaidAuita/LocalTranslator/releases/latest)** (graphical Windows installer, no admin rights needed, choose any drive for AI models) **or** the Portable ZIP **[LocalTranslator-v1.4.3-windows-x64.zip](https://github.com/SaidAuita/LocalTranslator/releases/latest)** (~228 MB).
2. Launch `LocalTranslator` — the built-in **Quick Setup Wizard (`🪄`)** automatically discovers existing models on any drive or lets you download NLLB 1.3B and Whisper Voice models in 1 click.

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

**Local Translator** — быстрый, полностью автономный и конфиденциальный десктопный переводчик для Windows в стиле легендарного *QTranslate*. Сочетает сверхбыструю локальную нейросеть (**Meta NLLB-200 1.3B INT8** на движке **CTranslate2**), офлайн **голосовой ввод с микрофона «как на смартфоне»** (**Faster-Whisper** Large-v3-Turbo / Small / Base) и любые локальные LLM и Vision-модели из **LM Studio** или **Ollama** (включая модели, перенесённые на другие диски).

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

### 2. 🎤 Офлайн голосовой ввод с микрофона «как в телефоне» (Faster-Whisper AI, `Ctrl+Shift+M`)
* **Диктовка и автоперевод в 1 клик**: Захват с любого микрофона через нативный Windows WASAPI (`PyQt6.QtMultimedia` с авто-ресемплингом) — внешние аудиодрайверы не требуются.
* **Механика смартфона**: Живой потоковый показ распознаваемого текста прямо во время речи, индикатор уровня громкости, **автоматическая остановка при паузе (~1.8 сек тишины)**, фильтр галлюцинаций и мгновенный перевод результата.
* **3 локальные модели Whisper (загрузка в 1 клик)**: **Large-v3 Turbo** (~809 МБ — максимальная точность и скорость), **Small** (~465 МБ) или **Base** (~145 МБ). Автоматически использует CUDA + cuDNN 9 при наличии или безопасно переключается на быстрый многопоточный **CPU INT8** на любом ноутбуке.

### 3. 🤖 Локальные LLM: LM Studio, прямой CUDA `llama-server` и Ollama (автопоиск на всех дисках)
* **Автопоиск перенесённых моделей**: Читает кастомную папку из `~/.lmstudio/settings.json` (`downloadsFolder`), переменную `OLLAMA_MODELS` из окружения и реестра Windows, а также сканирует все диски (`C:`–`Z:`) для моделей NLLB, Whisper, LM Studio и Ollama.
* **Умный автозапуск и прямой `llama-server`**: Запускает сервер LM Studio или Ollama в фоне, либо напрямую поднимает `.gguf`-модель (с поддержкой `mmproj` для OCR) через CUDA `llama-server` даже без открытого/установленного GUI LM Studio.
* **Контроль видеопамяти (VRAM)**: Автоматически освобождает кэш ComfyUI (`:8188`/`:8189`), держит строго одну LLM в VRAM, отключает лишние размышления (`LLAMA_ARG_REASONING=off`) и выгружает модели по таймеру простоя.

### 3. ⚖️ Сравнение двух моделей Side-by-Side (2 Models)
* Одновременный параллельный перевод текста в **NLLB 1.3B** и **LM Studio**.
* Наглядное сравнение формулировок и времени ответа в миллисекундах (`⚡ ms`) с кнопками быстрого копирования.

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
| <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>M</kbd> | **Голосовой ввод** | Запускает/останавливает офлайн-диктовку с микрофона (Whisper AI) с живым текстом и автопереводом |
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
1. Скачайте **[LocalTranslator-Setup-v1.4.3.exe](https://github.com/SaidAuita/LocalTranslator/releases/latest)** (установщик для Windows без прав администратора, с выбором любого диска для моделей, ярлыками и деинсталлятором) **или** портативный архив **[LocalTranslator-v1.4.3-windows-x64.zip](https://github.com/SaidAuita/LocalTranslator/releases/latest)** (~228 МБ).
2. Запустите `LocalTranslator` — встроенный **Мастер настройки (`🪄`)** сам найдёт модели на всех дисках или скачает NLLB 1.3B и модель распознавания речи Whisper в 1 клик.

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
│   ├── config.py              # Менеджер настроек (JSON)
│   ├── languages_data.py      # 202 языка FLORES, адаптивные имена и сортировка
│   ├── i18n.py                # Локализация на 12 языков и функция tr()
│   ├── translator_nllb.py     # Локальный движок NLLB 1.3B (CTranslate2 + CUDA/CPU)
│   ├── translator_lmstudio.py # Клиент LM Studio (текст и Vision OCR)
│   ├── model_downloader.py    # Загрузчик с HuggingFace с поддержкой докачки и прокси
│   ├── hotkey_service.py      # Глобальный перехват хоткеев и буфер обмена Windows
│   ├── ui_snippet.py          # Виджет выделения части экрана (High-DPI OCR)
│   ├── ui_popup.py            # Всплывающее окно у курсора (HUD)
│   ├── ui_main.py             # Главное окно (Single, 2 Models, OCR)
│   └── ui_tray.py             # Иконка и меню в трее Windows
├── images/                    # Скриншоты для документации
├── models/                    # Локальная модель NLLB (~1.38 ГБ, не коммитится)
├── build_app.spec             # Спецификация PyInstaller
├── build_exe.py               # Скрипт сборки .EXE
├── requirements.txt           # Зависимости Python
├── config.example.json        # Пример конфигурации
├── LICENSE                    # Лицензия MIT
└── main.py                    # Главная точка входа
```

---

## 📄 Лицензия

Проект распространяется под открытой лицензией [MIT License](LICENSE).
