"""
Customizable Multilingual Voice Formatting Commands Parser & MS Word / Universal Executor.

Features:
- User-customizable trigger word(s) (e.g. «команда», «макрос», «command», «befehl», etc.)
- User-customizable comma-separated phrases for all 11 formatting actions
- Built-in presets for all 12 supported UI languages (RU, EN, DE, FR, ES, IT, UK, PL, PT, TR, ZH, JA)
- Resilient STT matching: tolerates periods/colons/quotes after trigger («Команда. Заголовок.» / «Команда: "список"»),
  inflected word endings in Slavic/European languages, and pause splits across live streaming chunks!
- Automatic New Line after Heading («auto_newline_after_heading»): automatically presses Enter and returns
  to Normal body text right after dictating a heading title (both single-breath and pause-after-command styles!).
"""
import re
import sys
import time
import ctypes
from ctypes import wintypes
from typing import Dict, List, Tuple, Optional, Any

from app.config import config

# Word built-in style & alignment constants (locale-independent across all versions of MS Word)
WD_STYLE_NORMAL = -1
WD_STYLE_HEADING_1 = -2
WD_STYLE_HEADING_2 = -3
WD_ALIGN_LEFT = 0
WD_ALIGN_CENTER = 1

COMMAND_ACTION_KEYS: Tuple[str, ...] = (
    "new_line",
    "new_paragraph",
    "heading_1",
    "heading_center",
    "heading_2",
    "bullet_list",
    "short_list",
    "number_list",
    "end_list",
    "align_center",
    "bold",
    "undo",
)

HEADING_COMMANDS = {"heading_1", "heading_center", "heading_2"}
SHORT_LIST_EXIT_COMMANDS = {
    "end_list",
    "normal_text",
    "new_paragraph",
    "heading_1",
    "heading_center",
    "heading_2",
    "bullet_list",
    "number_list",
}

# Built-in localized presets for all 12 languages supported by Local Translator
VOICE_COMMAND_PRESETS: Dict[str, Dict[str, Any]] = {
    "ru": {
        "trigger": "команда",
        "phrases": {
            "new_line": "новая строка, следующая строка, перенос строки, возврат каретки, энтер",
            "new_paragraph": "новый абзац, пустая строка",
            "heading_1": "заголовок, заголовок один",
            "heading_center": "заголовок по центру",
            "heading_2": "подзаголовок, заголовок два",
            "bullet_list": "список, маркированный список, пункт списка",
            "short_list": "короткий список, быстрый список",
            "number_list": "нумерация, нумерованный список",
            "end_list": "конец списка, обычный текст, закончить список",
            "align_center": "по центру, выравнивание по центру",
            "bold": "жирный, полужирный",
            "undo": "отмена, отменить",
        },
    },
    "en": {
        "trigger": "command",
        "phrases": {
            "new_line": "new line, next line, line break, enter",
            "new_paragraph": "new paragraph, blank line",
            "heading_1": "heading, heading one, title",
            "heading_center": "centered heading, title center",
            "heading_2": "subheading, heading two",
            "bullet_list": "list, bullet list, bulleted list, next item",
            "short_list": "short list, quick list",
            "number_list": "numbered list, numbering",
            "end_list": "end list, normal text, body text",
            "align_center": "align center, center text",
            "bold": "bold, bold text",
            "undo": "undo, undo last",
        },
    },
    "de": {
        "trigger": "befehl",
        "phrases": {
            "new_line": "neue zeile, nächste zeile, zeilenumbruch",
            "new_paragraph": "neuer absatz, leerzeile",
            "heading_1": "überschrift, titel",
            "heading_center": "überschrift zentriert",
            "heading_2": "unterüberschrift, überschrift zwei",
            "bullet_list": "liste, aufzählung",
            "short_list": "kurze liste, schnellliste",
            "number_list": "nummerierung, nummerierte liste",
            "end_list": "liste beenden, normaler text",
            "align_center": "zentrieren, mittig",
            "bold": "fett",
            "undo": "rückgängig",
        },
    },
    "fr": {
        "trigger": "commande",
        "phrases": {
            "new_line": "nouvelle ligne, ligne suivante, retour à la ligne",
            "new_paragraph": "nouveau paragraphe, ligne vide",
            "heading_1": "titre, titre un",
            "heading_center": "titre centré",
            "heading_2": "sous-titre, titre deux",
            "bullet_list": "liste, liste à puces",
            "short_list": "liste courte, liste rapide",
            "number_list": "numérotation, liste numérotée",
            "end_list": "fin de liste, texte normal",
            "align_center": "centrer, aligner au centre",
            "bold": "gras",
            "undo": "annuler",
        },
    },
    "es": {
        "trigger": "comando",
        "phrases": {
            "new_line": "nueva línea, siguiente línea, salto de línea",
            "new_paragraph": "nuevo párrafo, línea vacía",
            "heading_1": "título, encabezado",
            "heading_center": "título centrado",
            "heading_2": "subtítulo, encabezado dos",
            "bullet_list": "lista, lista con viñetas",
            "short_list": "lista corta, lista rápida",
            "number_list": "numeración, lista numerada",
            "end_list": "fin de liste, texto normal" if False else "fin de lista, texto normal",
            "align_center": "centrar, alinear al centro",
            "bold": "negrita",
            "undo": "deshacer",
        },
    },
    "it": {
        "trigger": "comando",
        "phrases": {
            "new_line": "nuova riga, riga successiva, a capo",
            "new_paragraph": "nuovo paragrafo, riga vuota",
            "heading_1": "titolo, intestazione",
            "heading_center": "titolo centrato",
            "heading_2": "sottotitolo, intestazione due",
            "bullet_list": "elenco, elenco puntato, lista",
            "short_list": "elenco breve, lista breve",
            "number_list": "numerazione, elenco numerato",
            "end_list": "fine elenco, testo normale",
            "align_center": "centra, allinea al centro",
            "bold": "grassetto",
            "undo": "annulla",
        },
    },
    "uk": {
        "trigger": "команда",
        "phrases": {
            "new_line": "новий рядок, наступний рядок, перенос рядка",
            "new_paragraph": "новий абзац, порожній рядок",
            "heading_1": "заголовок, заголовок один",
            "heading_center": "заголовок по центру",
            "heading_2": "підзаголовок, заголовок два",
            "bullet_list": "список, маркований список",
            "short_list": "короткий список, швидкий список",
            "number_list": "нумерація, нумерований список",
            "end_list": "кінець списку, звичайний текст",
            "align_center": "по центру",
            "bold": "жирний, напівжирний",
            "undo": "скасувати, відміна",
        },
    },
    "pl": {
        "trigger": "komenda",
        "phrases": {
            "new_line": "nowa linia, nowy wiersz, następny wiersz",
            "new_paragraph": "nowy akapit, pusta linia",
            "heading_1": "nagłówek, tytuł",
            "heading_center": "nagłówek wyśrodkowany",
            "heading_2": "podtytuł, nagłówek dwa",
            "bullet_list": "lista, lista punktowana",
            "short_list": "krótka lista, szybka lista",
            "number_list": "numeracja, lista numerowana",
            "end_list": "koniec listy, zwykły tekst",
            "align_center": "wyśrodkuj, na środku",
            "bold": "pogrubienie",
            "undo": "cofnij",
        },
    },
    "pt": {
        "trigger": "comando",
        "phrases": {
            "new_line": "nova linha, próxima linha, quebra de linha",
            "new_paragraph": "novo parágrafo, linha em branco",
            "heading_1": "título, cabeçalho",
            "heading_center": "título centralizado",
            "heading_2": "subtítulo, cabeçalho dois",
            "bullet_list": "lista, lista com marcadores",
            "short_list": "lista curta, lista rápida",
            "number_list": "numeração, lista numerada",
            "end_list": "fim da lista, texto normal",
            "align_center": "centralizar, alinhar ao centro",
            "bold": "negrito",
            "undo": "desfazer",
        },
    },
    "tr": {
        "trigger": "komut",
        "phrases": {
            "new_line": "yeni satır, alt satır",
            "new_paragraph": "yeni paragraf, boş satır",
            "heading_1": "başlık, ana başlık",
            "heading_center": "ortalanmış başlık",
            "heading_2": "alt başlık",
            "bullet_list": "liste, madde işaretli liste",
            "short_list": "kısa liste, hızlı liste",
            "number_list": "numaralı liste, numaralandırma",
            "end_list": "liste sonu, normal metin",
            "align_center": "ortala",
            "bold": "kalın",
            "undo": "geri al",
        },
    },
    "zh": {
        "trigger": "命令",
        "phrases": {
            "new_line": "换行, 新行, 下一行",
            "new_paragraph": "新段落, 空行",
            "heading_1": "标题, 一级标题",
            "heading_center": "居中标题",
            "heading_2": "副标题, 二级标题",
            "bullet_list": "列表, 项目符号",
            "short_list": "短列表, 快速列表",
            "number_list": "编号列表, 数字列表",
            "end_list": "结束列表, 正文",
            "align_center": "居中",
            "bold": "加粗",
            "undo": "撤销",
        },
    },
    "ja": {
        "trigger": "コマンド",
        "phrases": {
            "new_line": "改行, 次の行",
            "new_paragraph": "新しい段落, 空行",
            "heading_1": "見出し, タイトル",
            "heading_center": "中央見出し",
            "heading_2": "小見出し, 見出し2",
            "bullet_list": "リスト, 箇条書き",
            "short_list": "短いリスト, クイックリスト",
            "number_list": "番号付きリスト",
            "end_list": "リスト終了, 標準テキスト",
            "align_center": "中央揃え",
            "bold": "太字",
            "undo": "元に戻す",
        },
    },
}

_TRAILING_VOWELS_INFLECTIONS = set("аяоеыиуюэейьs")


def get_preset_for_lang(lang_code: Optional[str] = None) -> Dict[str, object]:
    code = (lang_code or config.get("ui_language", "ru") or "ru").lower().split("-")[0]
    return VOICE_COMMAND_PRESETS.get(code, VOICE_COMMAND_PRESETS["en"])


def get_effective_trigger() -> str:
    """Return user's custom trigger string (or current UI language preset trigger if blank)."""
    saved = (config.get("voice_command_trigger", "") or "").strip()
    if saved:
        return saved
    return str(get_preset_for_lang()["trigger"])


def get_effective_phrases() -> Dict[str, str]:
    """Return dict {action_key: comma_separated_phrases} merging user overrides onto UI language preset."""
    preset_phrases = dict(get_preset_for_lang()["phrases"])  # type: ignore[arg-type]
    saved = config.get("voice_command_phrases", {})
    if isinstance(saved, dict):
        for k in COMMAND_ACTION_KEYS:
            val = saved.get(k)
            if isinstance(val, str) and val.strip():
                preset_phrases[k] = val.strip()
    return preset_phrases


def get_primary_phrase(phrases_csv: str) -> str:
    for part in (phrases_csv or "").split(","):
        p = part.strip()
        if p:
            return p
    return ""


def build_hud_cheat_sheet_summary() -> str:
    """Build complete 2-line summary of user's active trigger word & all formatting commands for the floating HUD."""
    trig = get_primary_phrase(get_effective_trigger()) or "Команда"
    ph = get_effective_phrases()
    nl = get_primary_phrase(ph.get("new_line", ""))
    np_ = get_primary_phrase(ph.get("new_paragraph", ""))
    h1 = get_primary_phrase(ph.get("heading_1", ""))
    hc = get_primary_phrase(ph.get("heading_center", ""))
    h2 = get_primary_phrase(ph.get("heading_2", ""))

    bl = get_primary_phrase(ph.get("bullet_list", ""))
    sl = get_primary_phrase(ph.get("short_list", ""))
    nlst = get_primary_phrase(ph.get("number_list", ""))
    el = get_primary_phrase(ph.get("end_list", ""))
    ac = get_primary_phrase(ph.get("align_center", ""))
    bd = get_primary_phrase(ph.get("bold", ""))
    un = get_primary_phrase(ph.get("undo", ""))

    row1 = [x for x in (f"↵ {nl}" if nl else "", np_, h1, hc, h2) if x]
    row2 = [x for x in (f"• {bl}" if bl else "", f"⚡ {sl} (авто-↵)" if sl else "", nlst, el, ac, bd, un) if x]
    line1 = f"🗣 «{trig} …»:  " + " • ".join(row1)
    line2 = "   " + " • ".join(row2)
    return f"{line1}\n{line2}"


def build_hud_commands_tooltip() -> str:
    """Build detailed multiline tooltip reflecting user's current configured trigger & phrases."""
    trig = get_primary_phrase(get_effective_trigger()) or "Команда"
    ph = get_effective_phrases()
    auto_nl = bool(config.get("auto_newline_after_heading", True))
    h_note = " (+ авто-Enter на новую строку)" if auto_nl else ""
    return (
        f"Голосовые команды форматирования (ключевое слово: «{trig}»):\n"
        f"• «{trig} {get_primary_phrase(ph['new_line'])}» — Enter (перенос строки)\n"
        f"• «{trig} {get_primary_phrase(ph['new_paragraph'])}» — пустая строка (Enter × 2)\n"
        f"• «{trig} {get_primary_phrase(ph['heading_1'])}» — Заголовок 1{h_note}\n"
        f"• «{trig} {get_primary_phrase(ph['heading_center'])}» — Заголовок по центру{h_note}\n"
        f"• «{trig} {get_primary_phrase(ph['heading_2'])}» — Подзаголовок{h_note}\n"
        f"• «{trig} {get_primary_phrase(ph['bullet_list'])}» — Маркированный список (•)\n"
        f"• «{trig} {get_primary_phrase(ph['short_list'])}» — Короткий список (после каждой фразы авто-Enter на новый пункт!)\n"
        f"• «{trig} {get_primary_phrase(ph['number_list'])}» — Нумерованный список (1. 2. 3.)\n"
        f"• «{trig} {get_primary_phrase(ph['end_list'])}» — Выход из списка / обычный текст\n"
        f"• «{trig} {get_primary_phrase(ph['align_center'])}» — Выравнивание по центру\n"
        f"• «{trig} {get_primary_phrase(ph['bold'])}» — Жирный  •  «{trig} {get_primary_phrase(ph['undo'])}» — Отмена\n"
        f"(Слово-активатор и все фразы можно изменить под себя в ⚙ Настройках → Диктовка и команды)"
    )


def get_voice_command_hotwords() -> str:
    """Return comma-separated hotwords string to boost Whisper recognition of command phrases."""
    if not config.get("voice_commands_enabled", True):
        return ""
    trig = get_primary_phrase(get_effective_trigger())
    ph = get_effective_phrases()
    words = [trig] if trig else []
    for k in ("new_line", "heading_1", "bullet_list", "short_list", "number_list", "end_list", "undo"):
        p = get_primary_phrase(ph.get(k, ""))
        if p:
            words.append(p)
    return ", ".join(words)


def _word_to_flexible_regex(word: str) -> str:
    """
    Convert a single word into an inflection-tolerant regex pattern.
    For Cyrillic/Latin words >= 5 chars (e.g. 'команда', 'строка', 'список', 'заголовок'),
    strips 1-2 trailing inflection letters and allows \\w{0,3} so STT case endings still match!
    """
    w = word.strip().lower()
    if not w:
        return ""
    # CJK / non-alphabetic or short words -> exact match
    if len(w) < 5 or not w.isalpha() or any("\u3000" <= ch <= "\u9fff" for ch in w):
        return re.escape(w)

    stem = w
    stripped = 0
    while len(stem) > 3 and stripped < 2 and stem[-1] in _TRAILING_VOWELS_INFLECTIONS:
        stem = stem[:-1]
        stripped += 1
    if len(stem) >= 3:
        return re.escape(stem) + r"\w{0,4}"
    return re.escape(w)


def _phrase_to_regex(phrase: str) -> str:
    words = [w for w in re.split(r"\s+", phrase.strip()) if w]
    if not words:
        return ""
    if len(words) == 1 and any("\u3000" <= ch <= "\u9fff" for ch in words[0]):
        return re.escape(words[0])
    return r"[\s\-]+".join(_word_to_flexible_regex(w) for w in words)


class _CompiledCommandGrammar:
    """Cached compiled regex grammar rebuilt automatically whenever trigger/phrases change."""

    def __init__(self):
        self._cache_key: Optional[tuple] = None
        self.trigger_only_re: Optional[re.Pattern] = None
        self.inline_re: Optional[re.Pattern] = None
        self.group_to_action: Dict[str, str] = {}

    def ensure_compiled(self):
        trig_csv = get_effective_trigger()
        phrases_map = get_effective_phrases()
        # Also include English 'command' fallback if user is on non-EN preset, or RU 'команда' if on RU/UK
        key = (trig_csv, tuple(sorted(phrases_map.items())))
        if self._cache_key == key and self.inline_re is not None:
            return

        trig_variants = [t.strip() for t in trig_csv.split(",") if t.strip()]
        if not trig_variants:
            trig_variants = ["команда", "command"]

        trig_pats = [p for p in (_phrase_to_regex(t) for t in trig_variants) if p]
        trig_union = "|".join(trig_pats)

        # Collect all (phrase_len, action_key, phrase_regex) sorted longest-first!
        specs: List[Tuple[int, str, str]] = []
        for act_key in COMMAND_ACTION_KEYS:
            csv_val = phrases_map.get(act_key, "")
            for raw_ph in csv_val.split(","):
                clean_ph = raw_ph.strip()
                if not clean_ph:
                    continue
                p_re = _phrase_to_regex(clean_ph)
                if p_re:
                    specs.append((len(clean_ph), act_key, p_re))

        specs.sort(key=lambda item: item[0], reverse=True)

        self.group_to_action.clear()
        named_groups = []
        for idx, (_, act_key, p_re) in enumerate(specs):
            gname = f"cmd{idx}"
            self.group_to_action[gname] = act_key
            named_groups.append(f"(?P<{gname}>{p_re})")

        actions_union = "|".join(named_groups)

        # Trigger-only utterance detector (e.g. user said "Команда." and paused!)
        self.trigger_only_re = re.compile(
            rf"^[\s,.:;!?…\-—«»\"'“”„()]*?(?:{trig_union})[\s,.:;!?…\-—«»\"'“”„()]*$",
            re.IGNORECASE,
        )

        # Inline command detector: strictly requires trigger keyword before ANY command action!
        # Tolerates punctuation, periods, colons, quotes between trigger & action, plus CJK scripts.
        self.inline_re = re.compile(
            rf"(?:^|(?<=[\s,.:;!?…\-—«»\"'“”„()])|(?<=[\u3000-\u9fff]))"
            rf"(?:{trig_union})"
            rf"[\s,.:;!?…\-—«»\"'“”„()]*"
            rf"(?:{actions_union})"
            rf"(?=$|[\s,.:;!?…\-—«»\"'“”„()]|[\u3000-\u9fff])"
            rf"[\s,.:;!?…\-—»\"'”)]*",
            re.IGNORECASE,
        )

        self._cache_key = key


_GRAMMAR = _CompiledCommandGrammar()


class VoiceCommandSessionState:
    """
    Tracks cross-pause state during continuous live dictation:
    1) pending_trigger_until: user said «Команда.» right before a breath pause -> applies to next phrase!
    2) pending_heading_newline: user said «Команда заголовок» right before a pause -> after next phrase
       is typed as the heading title, automatically inserts Enter (new Normal line)!
    3) short_list_active: user said «Команда короткий список» -> after every dictated phrase,
       automatically presses Enter to jump to the next bullet list item until «Команда конец списка»!
    """

    def __init__(self):
        self.pending_trigger_until: float = 0.0
        self.pending_heading_newline: bool = False
        self.short_list_active: bool = False

    def reset(self):
        self.pending_trigger_until = 0.0
        self.pending_heading_newline = False
        self.short_list_active = False


def _inject_auto_heading_newlines(
    tokens: List[Tuple[str, str]],
    auto_heading_nl: bool,
    session_state: Optional[VoiceCommandSessionState] = None,
) -> List[Tuple[str, str]]:
    """
    Post-process parsed tokens for:
    1) Automatic Enter after Heading title ('end_heading_newline') when auto_heading_nl is enabled.
    2) Short List mode ('short_list' -> 'short_list_next'): automatically appends Enter (next list item)
       at the end of every spoken phrase while short_list_active is True!
    """
    result: List[Tuple[str, str]] = []
    awaiting_heading_txt = (
        bool(session_state.pending_heading_newline) if (session_state and auto_heading_nl) else False
    )
    in_short_list = bool(session_state.short_list_active) if session_state else False

    n = len(tokens)
    for idx, (kind, val) in enumerate(tokens):
        if kind == "cmd":
            if val == "short_list":
                in_short_list = True
                awaiting_heading_txt = False
                result.append((kind, val))
            elif val in HEADING_COMMANDS:
                in_short_list = False
                result.append((kind, val))
                awaiting_heading_txt = bool(auto_heading_nl)
            else:
                if val in SHORT_LIST_EXIT_COMMANDS:
                    in_short_list = False
                if val in ("new_line", "new_paragraph", "bullet_list", "short_list", "number_list", "end_list", "normal_text"):
                    awaiting_heading_txt = False
                result.append((kind, val))
        elif kind == "text":
            clean_val = val.strip()
            if not clean_val:
                continue
            if awaiting_heading_txt:
                clean_title = re.sub(r"\.\s*$", "", clean_val)
                result.append(("text", clean_title))
                result.append(("cmd", "end_heading_newline"))
                awaiting_heading_txt = False
            elif in_short_list:
                result.append(("text", clean_val))
                next_is_structural_cmd = (
                    (idx + 1 < n)
                    and tokens[idx + 1][0] == "cmd"
                    and (
                        tokens[idx + 1][1] in SHORT_LIST_EXIT_COMMANDS
                        or tokens[idx + 1][1] in ("new_line", "short_list", "short_list_next")
                    )
                )
                if not next_is_structural_cmd:
                    result.append(("cmd", "short_list_next"))
            else:
                result.append((kind, val))

    if session_state is not None:
        session_state.pending_heading_newline = awaiting_heading_txt if auto_heading_nl else False
        session_state.short_list_active = in_short_list

    return result


def parse_voice_commands(
    raw_text: str,
    enabled: bool = True,
    session_state: Optional[VoiceCommandSessionState] = None,
    auto_newline_after_heading: Optional[bool] = None,
) -> List[Tuple[str, str]]:
    """
    Parse recognized speech into an ordered list of ('text', '...') and ('cmd', '<command_id>') tokens.
    """
    if not raw_text or not raw_text.strip():
        return []
    if not enabled:
        clean = raw_text.strip()
        return [("text", clean)] if clean else []

    _GRAMMAR.ensure_compiled()
    auto_h_nl = (
        bool(config.get("auto_newline_after_heading", True))
        if auto_newline_after_heading is None
        else bool(auto_newline_after_heading)
    )
    now = time.time()

    working_text = raw_text.strip()

    # 1. If previous chunk ended with standalone trigger word («Команда.»), prepend it to this chunk!
    if session_state is not None and session_state.pending_trigger_until > now:
        session_state.pending_trigger_until = 0.0
        trig_word = get_primary_phrase(get_effective_trigger()) or "команда"
        # Only prepend if user didn't repeat the trigger word again
        if not (_GRAMMAR.inline_re and _GRAMMAR.inline_re.match(working_text)):
            working_text = f"{trig_word} {working_text}"

    # 2. Check if this entire chunk is ONLY the trigger word (user paused right after saying «Команда»)
    if session_state is not None and _GRAMMAR.trigger_only_re and _GRAMMAR.trigger_only_re.match(working_text):
        session_state.pending_trigger_until = now + 8.0
        return []

    # 3. Scan commands strictly preceded by the trigger keyword («Команда новая строка» etc.)
    tokens: List[Tuple[str, str]] = []
    pos = 0
    if _GRAMMAR.inline_re:
        for m in _GRAMMAR.inline_re.finditer(working_text):
            start, end = m.span()
            if start > pos:
                chunk = working_text[pos:start].strip()
                chunk = re.sub(r"[,\-—:«\"'“„]+\s*$", "", chunk).strip()
                if chunk:
                    tokens.append(("text", chunk))

            matched_cmd = ""
            for gname, gval in m.groupdict().items():
                if gval is not None:
                    matched_cmd = _GRAMMAR.group_to_action[gname]
                    break
            if matched_cmd:
                tokens.append(("cmd", matched_cmd))
            pos = end

    if pos < len(working_text):
        tail = working_text[pos:].strip()
        # Check if trailing word at the very end of chunk is a dangling trigger word («... текст. Команда.»)
        if session_state is not None and _GRAMMAR.trigger_only_re:
            # Split off last word/clause after final punctuation/space
            trail_m = re.search(r"(?:^|[\s.!?…]+)(\S+)[\s,.:;!?…\-—]*$", tail)
            if trail_m and _GRAMMAR.trigger_only_re.match(trail_m.group(1)):
                tail = tail[: trail_m.start()].strip()
                session_state.pending_trigger_until = now + 8.0

        tail = re.sub(r"^[,.:;!\-—»\"'”)]+\s*", "", tail).strip()
        if tail:
            tokens.append(("text", tail))

    return _inject_auto_heading_newlines(tokens, auto_h_nl, session_state)


def render_tokens_for_plain_editor(tokens: List[Tuple[str, str]]) -> str:
    """Convert parsed voice tokens into plain formatted text for Local Translator's QTextEdit."""
    parts: List[str] = []
    for kind, val in tokens:
        if kind == "text":
            if parts and not parts[-1].endswith(("\n", " ", "• ", ". ")):
                parts.append(" ")
            parts.append(val)
        elif kind == "cmd":
            if val in ("new_line", "end_heading_newline"):
                parts.append("\n")
            elif val == "new_paragraph":
                parts.append("\n\n")
            elif val in ("heading_1", "heading_center", "heading_2"):
                if parts and not parts[-1].endswith("\n"):
                    parts.append("\n")
            elif val in ("bullet_list", "short_list"):
                if parts and not parts[-1].endswith("\n"):
                    parts.append("\n")
                parts.append("• ")
            elif val == "short_list_next":
                parts.append("\n• ")
            elif val == "number_list":
                if parts and not parts[-1].endswith("\n"):
                    parts.append("\n")
                parts.append("1. ")
            elif val in ("end_list", "normal_text"):
                parts.append("\n\n")
    return "".join(parts)


_winword_hwnd_cache: Tuple[int, bool] = (0, False)


def _is_winword_hwnd(target_hwnd: int) -> bool:
    global _winword_hwnd_cache
    if sys.platform != "win32" or not target_hwnd:
        return False
    if _winword_hwnd_cache[0] == target_hwnd:
        return _winword_hwnd_cache[1]
    try:
        import psutil
        pid = wintypes.DWORD(0)
        ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(target_hwnd), ctypes.byref(pid))
        if pid.value:
            is_word = psutil.Process(int(pid.value)).name().lower() == "winword.exe"
            _winword_hwnd_cache = (target_hwnd, is_word)
            return is_word
    except Exception:
        pass
    return False


def _execute_in_ms_word_com(tokens: List[Tuple[str, str]]) -> bool:
    """
    Drive Microsoft Word directly via COM Automation (Word.Application.Selection).
    Headings automatically step down to a new Normal body line when followed by 'end_heading_newline'.
    """
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
    except Exception:
        return False

    try:
        word = win32com.client.GetActiveObject("Word.Application")
        sel = word.Selection
        if sel is None:
            return False

        def _is_current_para_non_empty() -> bool:
            try:
                p_txt = sel.Paragraphs(1).Range.Text or ""
                return len(p_txt.strip("\r\n\x07 ")) > 0
            except Exception:
                return False

        for i, (kind, val) in enumerate(tokens):
            if kind == "text":
                clean = val.strip()
                if not clean:
                    continue
                next_is_break = (
                    (i + 1 < len(tokens))
                    and tokens[i + 1][0] == "cmd"
                    and tokens[i + 1][1] in (
                        "new_line",
                        "end_heading_newline",
                        "short_list_next",
                        "new_paragraph",
                        "heading_1",
                        "heading_center",
                        "heading_2",
                        "bullet_list",
                        "short_list",
                        "number_list",
                        "end_list",
                    )
                )
                sel.TypeText(clean + ("" if next_is_break else " "))

            elif kind == "cmd":
                if val in ("new_line", "short_list_next"):
                    sel.TypeParagraph()
                elif val == "end_heading_newline":
                    # Press Enter after Heading -> Word naturally resets to Normal, and we also ensure Left/Normal!
                    sel.TypeParagraph()
                    try:
                        sel.Style = WD_STYLE_NORMAL
                        sel.ParagraphFormat.Alignment = WD_ALIGN_LEFT
                        sel.Font.Bold = 0
                    except Exception:
                        pass
                elif val == "new_paragraph":
                    sel.TypeParagraph()
                    try:
                        sel.Range.ListFormat.RemoveNumbers()
                        sel.Style = WD_STYLE_NORMAL
                        sel.ParagraphFormat.Alignment = WD_ALIGN_LEFT
                    except Exception:
                        pass
                    sel.TypeParagraph()
                elif val in ("heading_1", "heading_center"):
                    if _is_current_para_non_empty():
                        sel.TypeParagraph()
                    try:
                        sel.Range.ListFormat.RemoveNumbers()
                    except Exception:
                        pass
                    try:
                        sel.Style = WD_STYLE_HEADING_1
                    except Exception:
                        sel.Font.Size = 16
                        sel.Font.Bold = -1
                    if val == "heading_center":
                        try:
                            sel.ParagraphFormat.Alignment = WD_ALIGN_CENTER
                        except Exception:
                            pass
                elif val == "heading_2":
                    if _is_current_para_non_empty():
                        sel.TypeParagraph()
                    try:
                        sel.Range.ListFormat.RemoveNumbers()
                        sel.Style = WD_STYLE_HEADING_2
                    except Exception:
                        sel.Font.Size = 14
                        sel.Font.Bold = -1
                elif val in ("bullet_list", "short_list"):
                    in_list = False
                    try:
                        in_list = int(sel.Range.ListFormat.ListType) != 0
                    except Exception:
                        in_list = False
                    if in_list:
                        if _is_current_para_non_empty():
                            sel.TypeParagraph()
                    else:
                        if _is_current_para_non_empty():
                            sel.TypeParagraph()
                        sel.Range.ListFormat.ApplyBulletDefault()
                elif val == "number_list":
                    in_list = False
                    try:
                        in_list = int(sel.Range.ListFormat.ListType) != 0
                    except Exception:
                        in_list = False
                    if in_list:
                        if _is_current_para_non_empty():
                            sel.TypeParagraph()
                    else:
                        if _is_current_para_non_empty():
                            sel.TypeParagraph()
                        sel.Range.ListFormat.ApplyNumberDefault()
                elif val in ("end_list", "normal_text"):
                    if _is_current_para_non_empty():
                        sel.TypeParagraph()
                    try:
                        sel.Range.ListFormat.RemoveNumbers()
                    except Exception:
                        pass
                    try:
                        sel.Style = WD_STYLE_NORMAL
                        sel.ParagraphFormat.Alignment = WD_ALIGN_LEFT
                        sel.Font.Bold = 0
                    except Exception:
                        pass
                elif val == "align_center":
                    try:
                        sel.ParagraphFormat.Alignment = WD_ALIGN_CENTER
                    except Exception:
                        pass
                elif val == "align_left":
                    try:
                        sel.ParagraphFormat.Alignment = WD_ALIGN_LEFT
                    except Exception:
                        pass
                elif val == "bold":
                    try:
                        sel.Font.Bold = 0 if sel.Font.Bold else -1
                    except Exception:
                        pass
                elif val == "undo":
                    try:
                        word.ActiveDocument.Undo()
                    except Exception:
                        pass
        return True
    except Exception as e:
        print(f"[VoiceCmd] Word COM fallback to keyboard: {e}")
        return False


def execute_tokens_in_external_app(tokens: List[Tuple[str, str]], target_hwnd: int, hotkey_service) -> None:
    if not tokens:
        return

    has_commands = any(k == "cmd" for k, _ in tokens)

    if target_hwnd and sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32
            cur_fg = int(user32.GetForegroundWindow() or 0)
            if cur_fg != target_hwnd and user32.IsWindow(target_hwnd):
                user32.SetForegroundWindow(target_hwnd)
                time.sleep(0.04)
        except Exception:
            pass

    if not has_commands:
        joined = " ".join(v.strip() for k, v in tokens if k == "text" and v.strip())
        if joined:
            hotkey_service.insert_dictated_text(joined + " ", target_hwnd)
        return

    if _is_winword_hwnd(target_hwnd):
        if _execute_in_ms_word_com(tokens):
            return

    from pynput.keyboard import Key
    kb = hotkey_service.keyboard_controller
    is_word = _is_winword_hwnd(target_hwnd)

    for i, (kind, val) in enumerate(tokens):
        if kind == "text":
            clean = val.strip()
            if clean:
                next_is_break = (
                    (i + 1 < len(tokens))
                    and tokens[i + 1][0] == "cmd"
                    and tokens[i + 1][1] in ("new_line", "end_heading_newline", "short_list_next", "new_paragraph")
                )
                hotkey_service.insert_dictated_text(clean + ("" if next_is_break else " "), 0)
                time.sleep(0.02)
        elif kind == "cmd":
            if val in ("new_line", "end_heading_newline"):
                hotkey_service.insert_dictated_text("\n", 0)
                if val == "end_heading_newline" and is_word:
                    hotkey_service._simulate_ctrl_key("l")
            elif val == "short_list_next":
                hotkey_service.insert_dictated_text("\n• ", 0)
            elif val == "new_paragraph":
                hotkey_service.insert_dictated_text("\n\n", 0)
            elif val in ("heading_1", "heading_center"):
                hotkey_service.insert_dictated_text("\n", 0)
                if is_word:
                    kb.press(Key.ctrl)
                    kb.press(Key.alt)
                    kb.press("1")
                    time.sleep(0.025)
                    kb.release("1")
                    kb.release(Key.alt)
                    kb.release(Key.ctrl)
                    if val == "heading_center":
                        hotkey_service._simulate_ctrl_key("e")
            elif val == "heading_2":
                hotkey_service.insert_dictated_text("\n", 0)
                if is_word:
                    kb.press(Key.ctrl)
                    kb.press(Key.alt)
                    kb.press("2")
                    time.sleep(0.025)
                    kb.release("2")
                    kb.release(Key.alt)
                    kb.release(Key.ctrl)
            elif val in ("bullet_list", "short_list"):
                hotkey_service.insert_dictated_text("\n• ", 0)
            elif val == "number_list":
                hotkey_service.insert_dictated_text("\n1. ", 0)
            elif val in ("end_list", "normal_text"):
                hotkey_service.insert_dictated_text("\n\n", 0)
            elif val == "align_center":
                hotkey_service._simulate_ctrl_key("e")
            elif val == "align_left":
                hotkey_service._simulate_ctrl_key("l")
            elif val == "bold":
                hotkey_service._simulate_ctrl_key("b")
            elif val == "undo":
                hotkey_service._simulate_ctrl_key("z")
            time.sleep(0.025)
