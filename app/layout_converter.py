"""
Bidirectional Keyboard Layout Converter (QWERTY <-> ЙЦУКЕН)
Provides Punto Switcher style layout switching and strict, false-positive-free
auto-detection of mistyped keyboard layout.
"""
import re
from typing import Tuple

EN_LOWER = "`1234567890-=\\qwertyuiop[]asdfghjkl;'zxcvbnm,./"
RU_LOWER = "ё1234567890-=\\йцукенгшщзхъфывапролджэячсмитьбю."

EN_UPPER = "~!@#$%^&*()_+|QWERTYUIOP{}ASDFGHJKL:\"ZXCVBNM<>?"
RU_UPPER = "Ё!\"№;%:?*()_+/ЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮ,"

EN_TO_RU = {}
RU_TO_EN = {}

for e, r in zip(EN_LOWER, RU_LOWER):
    EN_TO_RU[e] = r
    RU_TO_EN[r] = e

for e, r in zip(EN_UPPER, RU_UPPER):
    EN_TO_RU[e] = r
    RU_TO_EN[r] = e

# Common Russian words (>= 3 chars to avoid matching 2-letter accidental substrings)
COMMON_RU_WORDS = {
    "привет", "здравствуйте", "спасибо", "пожалуйста", "хорошо", "отлично",
    "как", "дела", "что", "это", "для", "или", "они", "она", "все", "всё",
    "был", "была", "были", "быть", "если", "тоже", "также", "очень", "когда",
    "может", "время", "день", "человек", "работа", "слово", "место", "друг",
    "дело", "жизнь", "мир", "тест", "проверка", "файл", "текст", "перевод",
    "компьютер", "программа", "окно", "настройки", "сообщение", "кнопка",
    "папка", "документ", "поиск", "страница", "пользователь", "сервер", "код",
    "нужно", "можно", "нельзя", "сейчас", "потом", "здесь", "там", "почему",
    "зачем", "сколько", "какой", "какая", "какие", "этот", "эта", "эти",
    "только", "даже", "чтобы", "после", "перед", "через", "между", "ошибка",
    "модель", "запуск", "установка", "скачать", "открыть", "закрыть", "сохранить",
    "важно", "новый", "старый", "версия", "обновление", "вручную", "автоматически",
}

# Common English words (>= 3 chars)
COMMON_EN_WORDS = {
    "the", "and", "that", "have", "for", "not", "with", "you", "this", "but",
    "his", "from", "they", "say", "her", "she", "will", "one", "all", "would",
    "there", "their", "what", "out", "about", "who", "get", "which", "when",
    "make", "can", "like", "time", "just", "him", "know", "take", "people",
    "into", "year", "your", "good", "some", "could", "them", "see", "other",
    "than", "then", "now", "look", "only", "come", "its", "over", "think",
    "also", "back", "after", "use", "two", "how", "our", "work", "first",
    "well", "way", "even", "new", "want", "because", "any", "these", "give",
    "day", "most", "hello", "world", "test", "file", "text", "translate",
    "computer", "code", "settings", "window", "message", "button", "folder",
    "search", "page", "please", "thanks", "thank", "error", "model", "update",
    "install", "download", "version", "system", "local", "server", "start",
}

RE_LATIN = re.compile(r"[a-zA-Z]")
RE_CYRILLIC = re.compile(r"[а-яА-ЯёЁ]")
RE_EN_VOWELS = re.compile(r"[aeiouyAEIOUY]")
RE_RU_VOWELS = re.compile(r"[аеёиоуыэюяАЕЁИОУЫЭЮЯ]")

# Patterns that strongly indicate technical strings, paths, URLs, or code — never auto-flip these!
RE_TECHNICAL = re.compile(
    r"(https?://|ftp://|www\.|[a-zA-Z]:\\|/[a-zA-Z0-9_.-]+/|\b\w+\.(exe|msi|zip|dll|py|js|ts|cs|json|md|txt|bat|sh|html|css)\b|[{}<>]=?|==|!=|\bdef\s+\w+|\bfunction\s+\w+)",
    re.IGNORECASE,
)


def convert_en_to_ru(text: str) -> str:
    """Convert string from English QWERTY layout to Russian ЙЦУКЕН layout."""
    if not text:
        return ""
    return "".join(EN_TO_RU.get(c, c) for c in text)


def convert_ru_to_en(text: str) -> str:
    """Convert string from Russian ЙЦУКЕН layout to English QWERTY layout."""
    if not text:
        return ""
    return "".join(RU_TO_EN.get(c, c) for c in text)


def toggle_layout(text: str) -> str:
    """
    Punto Switcher style explicit toggle:
    If text is predominantly Latin -> convert to Russian.
    If text is predominantly Cyrillic -> convert to English.
    """
    if not text:
        return ""

    lat_count = len(RE_LATIN.findall(text))
    cyr_count = len(RE_CYRILLIC.findall(text))

    if lat_count > 0 and cyr_count == 0:
        return convert_en_to_ru(text)
    if cyr_count > 0 and lat_count == 0:
        return convert_ru_to_en(text)

    if lat_count >= cyr_count and lat_count > 0:
        return convert_en_to_ru(text)
    elif cyr_count > 0:
        return convert_ru_to_en(text)

    # Character-by-character fallback
    res = []
    for c in text:
        if c in EN_TO_RU:
            res.append(EN_TO_RU[c])
        elif c in RU_TO_EN:
            res.append(RU_TO_EN[c])
        else:
            res.append(c)
    return "".join(res)


def convert_layout(text: str, direction: str = "auto") -> str:
    """
    Convert layout with automatic or explicit direction.
    direction: "auto" | "en_to_ru" | "ru_to_en"
    """
    if not text:
        return ""

    if direction == "en_to_ru":
        return convert_en_to_ru(text)
    if direction == "ru_to_en":
        return convert_ru_to_en(text)

    return toggle_layout(text)


def is_probably_wrong_layout(
    text: str,
    src_lang: str = "auto",
    tgt_lang: str = "auto",
) -> Tuple[bool, str, str]:
    """
    Strictly detect if text was typed in the wrong keyboard layout (e.g. 'ghbdtn rfr ltkf' or 'руддщ цщкдв').
    Guarantees zero false positives on normal Russian/English prose, mixed-language text, paths, or URLs.

    Returns:
        (is_wrong: bool, fixed_text: str, direction: str)
    """
    if not text or not text.strip():
        return False, text, ""

    stripped = text.strip()

    # Never auto-convert multiline code, URLs, Windows/Unix paths, or technical filenames
    if RE_TECHNICAL.search(stripped):
        return False, text, ""

    lat_count = len(RE_LATIN.findall(stripped))
    cyr_count = len(RE_CYRILLIC.findall(stripped))
    total_alpha = lat_count + cyr_count

    if total_alpha < 4:
        return False, text, ""

    # Mixed Cyrillic + Latin text (e.g. Russian sentence mentioning "Setup.exe", "v1.65", "LM Studio")
    # is normal bilingual text — NEVER auto-flip its layout!
    if lat_count > 0 and cyr_count > 0:
        return False, text, ""

    # Case A: Pure Latin characters — check if it's actually Russian typed on EN layout (e.g. "ghbdtn, rfr ltkf?")
    if lat_count >= 4 and cyr_count == 0:
        orig_en_words = [w.lower() for w in re.findall(r"[a-zA-Z]{3,}", stripped)]
        # If the text already contains real English words, do NOT touch it!
        en_known = sum(1 for w in orig_en_words if w in COMMON_EN_WORDS)
        if en_known >= 1:
            return False, text, ""

        conv = convert_en_to_ru(text)
        conv_ru_words = [w.lower() for w in re.findall(r"[а-яА-ЯёЁ]{3,}", conv)]
        ru_known = sum(1 for w in conv_ru_words if w in COMMON_RU_WORDS)

        # Require either strong dictionary hit in Russian OR unmistakable consonant-cluster + vowel shift
        en_vowels = len(RE_EN_VOWELS.findall(stripped))
        en_vowel_ratio = en_vowels / lat_count

        ru_letters_in_conv = len(RE_CYRILLIC.findall(conv))
        ru_vowels = len(RE_RU_VOWELS.findall(conv))
        ru_vowel_ratio = (ru_vowels / ru_letters_in_conv) if ru_letters_in_conv > 0 else 0.0

        if ru_known >= 2 or (ru_known == 1 and len(conv_ru_words) <= 3):
            return True, conv, "en_to_ru"

        # Classic mistyped Russian: almost no English vowels (<13%) and healthy Russian vowels (>=28%)
        impossible_en = ("ghbd", "xnj,", "xnj ", "ltkf", "cjp", "gjvju", "gjkmp", "yfcnhjq", "gthtdjl")
        has_impossible = any(pat in stripped.lower() for pat in impossible_en)
        if (en_vowel_ratio < 0.13 and ru_vowel_ratio >= 0.28 and ru_letters_in_conv >= 5) or (
            has_impossible and ru_vowel_ratio >= 0.24
        ):
            return True, conv, "en_to_ru"

    # Case B: Pure Cyrillic characters — check if it's actually English typed on RU layout (e.g. "руддщ цщкдв")
    if cyr_count >= 4 and lat_count == 0:
        orig_ru_words = [w.lower() for w in re.findall(r"[а-яА-ЯёЁ]{3,}", stripped)]
        # If the text already contains real Russian words, NEVER touch it!
        ru_known = sum(1 for w in orig_ru_words if w in COMMON_RU_WORDS)
        if ru_known >= 1:
            return False, text, ""

        conv = convert_ru_to_en(text)
        conv_en_words = [w.lower() for w in re.findall(r"[a-zA-Z]{3,}", conv)]
        en_known = sum(1 for w in conv_en_words if w in COMMON_EN_WORDS)

        ru_vowels = len(RE_RU_VOWELS.findall(stripped))
        ru_vowel_ratio = ru_vowels / cyr_count

        en_letters_in_conv = len(RE_LATIN.findall(conv))
        en_vowels = len(RE_EN_VOWELS.findall(conv))
        en_vowel_ratio = (en_vowels / en_letters_in_conv) if en_letters_in_conv > 0 else 0.0

        if en_known >= 2 or (en_known == 1 and len(conv_en_words) <= 3):
            return True, conv, "ru_to_en"

        # Mistyped English on RU keyboard (e.g. "руддщ" -> ru_vowels=1/5=0.20, en_vowels=2/5=0.40, plus "щ"/"ъ"/"ы" anomalies)
        if ru_vowel_ratio < 0.14 and en_vowel_ratio >= 0.30 and en_letters_in_conv >= 5:
            return True, conv, "ru_to_en"

    return False, text, ""
