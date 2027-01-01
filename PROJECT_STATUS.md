# Project Status: Local Translator (Translate)

**Current Version:** 1.4.4  
**Last Updated:** 2027-01-01  
**Stack:** Python 3.10+, PyQt6 + QtMultimedia (WASAPI), CTranslate2 (NLLB-200 1.3B INT8), Faster-Whisper (Large-v3-Turbo / Small / Base), LM Studio / Direct CUDA `llama-server` / Ollama API, .NET 8 WinForms Setup Installer  
**Location:** `C:\_CODE\Utilites\Translate`

---

## 🛠️ Development Log

### v1.4.4 (2027-01-01) — Раздельный выбор устройства Whisper (Авто / CPU / GPU) и проверка свободной VRAM (≥ 2.5 ГБ)
- В `app/speech_recognizer.py` добавлена функция `get_free_gpu_vram_mb()` (`nvidia-smi`) и умная логика выбора устройства `stt_device`: в режиме `Авто` Whisper запускается на CUDA только если есть `cuDNN 9` **и** свободно не меньше заданного порога VRAM (по умолчанию `2500 МБ` = 2.5 ГБ); при нехватке VRAM автоматически используется CPU INT8 без выгрузки NLLB/LLM.
- В `SettingsDialog` (`app/ui_main.py`) добавлены отдельные селекторы «Устройство для распознавания речи» (`Авто` / `Только CPU INT8` / `NVIDIA CUDA GPU`) и «Минимум свободной VRAM для Авто-GPU» (`1.5 / 2.5 / 4.0 / 6.0 ГБ`).

### v1.4.3 (2027-01-01) — Защита Whisper от падения `cudnn64_9.dll` (0xc0000409) на ПК без глобального cuDNN 9
- По логам домашнего ноутбука Ryzen (`RTX 3060 Laptop GPU`, `Faulting module: cudnn64_9.dll 9.1.0.70, code 0xc0000409`) выявлено, что CTranslate2 поставляет лишь 420 КБ заглушку `cudnn64_9.dll`, которая вызывает `abort()` при первом проходе Conv1D энкодера Whisper, если на ПК не установлены `cudnn_ops64_9.dll` и `cudnn_cnn64_9.dll` (~600 МБ).
- В `app/speech_recognizer.py` добавлена предварительная проверка `check_cuda_available()`: автопоиск установленного cuDNN 9 и проверка загрузки `cudnn_ops64_9.dll` + `cudnn_cnn64_9.dll` через `ctypes.WinDLL`; при их отсутствии Whisper автоматически и безопасно работает на быстром многопоточном **CPU INT8** без падения, при этом NLLB 1.3B продолжает использовать CUDA.

### v1.4.2 (2027-01-01) — Исправление аварийного закрытия Qt6Core.dll (0xc0000409) при включении микрофона
- По системному журналу Windows Event Log (`Faulting module: Qt6Core.dll 6.12.0, code 0xc0000409`) выявлена и устранена причина падения при старте микрофона: в PyQt6 6.12 передача Python-наследника `QIODevice` (`_AudioStreamBuffer`) в `QAudioSource.start(io_device)` вызывала виртуальный C++ метод `writeData(sip.voidptr)` из реального аудио-потока драйвера WASAPI, что приводило к `qFatal()`.
- Переведён захват аудио в `app/speech_recognizer.py` на нативный C++ кольцевой буфер `io_dev = self._audio_source.start()` (без аргументов) с безопасным чтением `io_dev.readAll().data()` в основном потоке Qt по сигналу `readyRead` и таймеру.
- В `main.py` добавлен глобальный перехватчик исключений `install_crash_logger()` с записью в `local_translator.log`.

### v1.4.1 (2027-01-01) — Исправление контрастности диалоговых окон (QMessageBox / QToolTip) и кастомное окно загрузки модели речи
- Добавлены глобальные тёмные стили для системных диалогов `QMessageBox` и всплывающих подсказок `QToolTip` на уровне `QApplication` (`main.py` и `app/ui_main.py`), устраняющие нечитаемый светлый текст `#e2e8f0` на светлом системном фоне Windows.
- Стандартный `QMessageBox` подтверждения загрузки модели речи заменён на контрастный локализованный тёмный диалог `_prompt_download_voice_model` с выбором варианта модели Whisper (`Large-v3 Turbo`, `Small`, `Base`) и кнопками «⬇ Скачать сейчас» / «Отмена».

### v1.4.0 (2027-01-01) — Полный аудит, исправление порчи текста, автопоиск моделей на дисках, голосовой ввод с микрофона и установщик Setup.exe
1. **Исправлена критическая ошибка порчи вставленного текста (`main.py`, `app/ui_main.py`, `app/layout_converter.py`, `app/hotkey_service.py`)**:
   - Устранён баг проверки `if is_probably_wrong_layout(text):` без распаковки кортежа `(is_wrong, fixed, direction)` — ранее непустой кортеж `(False, text, "")` всегда оценивался как `True`, принудительно переключая раскладку любого текста.
   - Усилена эвристика `is_probably_wrong_layout`: исключены ложные срабатывания на смешанных русско-английских текстах, путях Windows/Unix (`C:\Users\...`), версиях (`v1.65`), файлах (`.exe`, `.msi`) и URL.
   - В главное окно добавлена плашка отмены автоисправления раскладки (`🔄 Исправлена раскладка ... [Вернуть оригинал]`).
   - В `hotkey_service.py` внедрён `GetClipboardSequenceNumber` для точного определения копирования выделенного текста без захвата устаревшего буфера обмена.
2. **Автоматическое обнаружение моделей на любых дисках и умный запуск LLM (`app/local_models.py`, `app/translator_lmstudio.py`, `app/config.py`)**:
   - Чтение кастомной папки моделей LM Studio из `~/.lmstudio/settings.json` (`downloadsFolder`, например `X:\Models_LM`) и автопоиск по всем дискам (`C:`..`Z:`).
   - Прямой запуск `.gguf` моделей (включая мультимодальные `mmproj-*.gguf` для Screen OCR) через встроенный CUDA 12 `llama-server.exe` с `LLAMA_ARG_REASONING=off` и `LLAMA_ARG_THINK_BUDGET=0` (~650 мс на RTX 3090), работающий даже если само приложение LM Studio перенесено или удалено (`Z:\LMStudio`).
   - Офлайн-сканирование манифестов Ollama (`OLLAMA_MODELS`, реестр Windows, все диски `*\Models_Ollama\manifests`) с автоперезапуском зависшего демона Ollama и автоматическим кросс-бэкенд fallback между LM Studio / `llama-server` и Ollama.
   - Автовыгрузка кэша ComfyUI (`:8188`/`:8189` `/free`), правило строго одной модели в VRAM и фоновый таймер автоочистки VRAM при простое (`vram_timeout_minutes`).
   - Автопоиск папок `nllb-200-distilled-1.3B-ct2-int8` и `faster-whisper-*` на всех дисках + автоподхват CUDA 12 DLL из Ollama и LM Studio без необходимости установки 3 ГБ NVIDIA CUDA Toolkit.
3. **Голосовой ввод с микрофона «как на смартфоне» (`app/speech_recognizer.py`, `app/model_downloader.py`, `app/ui_main.py`)**:
   - Захват звука через встроенный `PyQt6.QtMultimedia` (WASAPI, авто-ресемплинг любых микрофонов в 16 кГц моно) без внешних аудиодрайверов.
   - Локальное распознавание на базе `faster-whisper` (CTranslate2 CUDA / CPU INT8) с поддержкой моделей `Large-v3 Turbo` (~809 МБ), `Small` (~465 МБ) и `Base` (~145 МБ), скачиваемых в 1 клик с докачкой и без прав администратора/симлинков.
   - Живой потоковый предпросмотр распознаваемого текста во время речи, индикатор уровня сигнала микрофона, адаптивная автоостановка при паузе (~1.8 сек тишины), фильтр галлюцинаций и мгновенный автоперевод.
   - Глобальная горячая клавиша голосового ввода `Ctrl+Shift+M` и вызов из системного трея.
4. **Интерфейс, Мастер быстрой настройки и Установщик для неподготовленных пользователей (`app/ui_main.py`, `installer/`, `build_exe.py`)**:
   - Исправлена обрезка кнопок в шапке панелей (двухстрочный адаптивный тулбар в карточке исходного текста, фиксированные кнопки `Копировать` и сокращение длинных имён моделей с полным тултипом).
   - Добавлен Мастер быстрой настройки (`🪄 SetupWizardDialog`) с выбором диска для хранения моделей (показывает свободное место на дисках), загрузкой NLLB и Whisper в 1 клик и автопереключением на режим NLLB, если на ПК нет сторонних LLM.
   - Создан графический однофайловый установщик Windows `LocalTranslator-Setup-v1.4.0.exe` (.NET 8 WinForms): установка без прав администратора в `%LOCALAPPDATA%\Programs\LocalTranslator`, выбор диска для моделей, ярлыки Рабочего стола и меню «Пуск», автозапуск и корректный `Uninstall.exe` в «Установке и удалении программ».

---

## 🚀 Key Files & Architecture
- `main.py`: Точка входа, `ApplicationManager`, таймер автоочистки VRAM, связка глобальных сигналов.
- `app/config.py`: Разделение portable / `%APPDATA%` конфигурации, мультидисковый поиск папки `models`.
- `app/layout_converter.py`: Конвертация раскладки QWERTY ↔ ЙЦУКЕН и строгий детектор ошибочной раскладки без ложных срабатываний.
- `app/local_models.py`: Автопоиск моделей LM Studio (`downloadsFolder`) и Ollama (`OLLAMA_MODELS`) на всех дисках, прямой запуск CUDA `llama-server.exe`, контроль VRAM.
- `app/speech_recognizer.py`: Голосовой ввод с микрофона (WASAPI + Faster-Whisper CUDA/CPU + живой стриминг + автостоп по паузе).
- `app/model_downloader.py`: Менеджер докачиваемой HTTP-загрузки моделей NLLB 1.3B и Whisper (`turbo` / `small` / `base`) с fallback прокси -> прямое соединение.
- `app/hotkey_service.py`: Глобальные хоткеи (`Ctrl+Q`, `Ctrl+Shift+Q`, `Pause`, `Ctrl+Shift+R`, `Ctrl+Shift+S`, `Ctrl+Shift+M`) и безопасная работа с буфером обмена.
- `app/ui_main.py`: Главное окно, `SetupWizardDialog`, `SettingsDialog`, `DownloadDialog`.
- `installer/SetupProgram.cs` & `Installer.csproj`: Графический установщик и деинсталлятор Windows (`LocalTranslator-Setup-v1.4.0.exe`).
- `build_exe.py` & `build_app.spec`: Сборка `dist\LocalTranslator\LocalTranslator.exe`, портативного `.zip` и установщика `Setup.exe`.
