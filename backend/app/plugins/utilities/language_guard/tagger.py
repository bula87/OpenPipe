"""Hybrid A+B Language Classifier & Voice Tagger for multilingual TTS synthesis.

Stage A (Local, <5 ms, zero LLM):
  Structure-aware Markdown span splitter that uses visual cues (table cells, **bold**, *italic*,
  quoted spans, dash/colon translation pairs, sentence boundaries) BEFORE stripping Markdown
  formatting, then scores each span across the configured allowed languages.

Stage B (Fast Small-LLM, ~1–1.8 s, optional):
  When mixed languages or foreign spans are present and a fast tagger LLM is configured, wraps
  every fragment of the stripped speech copy in strict ISO language tags (<pl>, <es>, <en>, ...),
  verified with a word-preservation sanity check and automatic fallback to Stage A.
"""
from __future__ import annotations

import logging
import re
from typing import Iterable, List, Optional, Sequence, Set, Tuple

from app.core.llm_prompt import LANGUAGE_NAMES
from app.engine.llm_helper import call_llm_batch
from app.plugins.providers.openai_tts.plugin import strip_markdown_for_speech
from app.plugins.utilities.user_settings.plugin import language_name_to_code

logger = logging.getLogger(__name__)

SUPPORTED_TAG_LANGS = ("en", "pl", "es", "de", "fr", "it", "pt", "ru", "ja", "ko", "zh")
_NAME_TO_CODE = {v.lower(): k.lower() for k, v in LANGUAGE_NAMES.items()}
_NAME_TO_CODE.update(
    {
        "english": "en",
        "polish": "pl",
        "polski": "pl",
        "spanish": "es",
        "español": "es",
        "espanol": "es",
        "hiszpański": "es",
        "hiszpanski": "es",
        "german": "de",
        "deutsch": "de",
        "french": "fr",
        "français": "fr",
        "italian": "it",
        "italiano": "it",
        "portuguese": "pt",
        "português": "pt",
        "russian": "ru",
        "japanese": "ja",
        "korean": "ko",
        "chinese": "zh",
    }
)
_TAG_LANGS_PATTERN = "|".join(SUPPORTED_TAG_LANGS)
_VALID_TAG_RE = re.compile(rf"</?(?:lang:(?:{_TAG_LANGS_PATTERN})|lang|(?:{_TAG_LANGS_PATTERN}))>", re.IGNORECASE)

_TABLE_SEP_LINE_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
# Match explicit inline formatting cues (bold, italic, quotes) before stripping markdown
_VISUAL_SPAN_RE = re.compile(
    r"(\*\*[^*\n]{1,140}\*\*|\*[^*\n]{1,120}\*|„[^„”\n]{1,140}”|\"[^\"\n]{1,140}\"|«[^«»\n]{1,140}»)"
)
_CLAUSE_DIVIDER_RE = re.compile(r"(\n+|\s+[–—]\s+|\s+=\s+|:\s+(?=[¿¡A-ZÀ-ÖØ-ÞĄĆĘŁŃÓŚŹŻ])|(?<=[.!?])\s+)")
_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźżА-Яа-яЁё]+")

_UNIQUE_CHARS: dict[str, set[str]] = {
    "pl": set("ąćęłńśźżĄĆĘŁŃŚŹŻ"),
    "es": set("¿¡ñÑ"),
    "de": set("ßäöüÄÖÜ"),
    "fr": set("çœæàâêîôûùÇŒÆ"),
    "pt": set("ãõçÃÕÇ"),
    "it": set("àèìòùÀÈÌÒÙ"),
}

_SHARED_ACCENTS: dict[str, set[str]] = {
    "es": set("áéíóúüÁÉÍÓÚÜ"),
    "pl": set("óÓ"),
    "fr": set("éèëïÉÈ"),
    "pt": set("áâéêíóôúÁÂÉÊÍÓÔÚ"),
    "it": set("éóÉÓ"),
}

_STOPWORDS: dict[str, set[str]] = {
    "pl": {
        "cześć", "czesc", "dzień", "dzien", "dobry", "dziękuję", "dziekuje", "proszę", "prosze",
        "jestem", "jesteś", "jest", "są", "nazywam", "nazywasz", "się", "sie", "jak", "leci",
        "co", "słychać", "slychac", "po", "hiszpańsku", "hiszpansku", "polsku", "angielsku",
        "zaczynamy", "zacznijmy", "podstaw", "oto", "przedstawić", "przedstawic", "miło", "milo",
        "mi", "poznać", "poznac", "cię", "cie", "mała", "mala", "zasada", "dosłownie", "doslownie",
        "oznacza", "wymawia", "więcej", "wiecej", "brzmi", "zanim", "zaczniemy", "mam", "jedno",
        "pytanie", "czy", "chcesz", "zrobić", "zrobic", "krótki", "krotki", "pomoże", "pomoze",
        "sprawdzić", "sprawdzic", "twój", "twoj", "poziom", "albo", "lub", "też", "tez", "dla",
        "nie", "tak", "bardzo", "że", "ze", "na", "od", "do", "przez", "napisz", "prostu",
        "odpowiedź", "odpowiedz", "nauki", "nauczycielką", "nauczycielka", "madrytu", "świetnie",
        "swietnie", "dobrze", "tutaj", "teraz", "możemy", "mozemy", "czasowniki", "powitania",
        "twoim", "twoja", "moje", "mój", "chcę", "chce", "uczyć", "uczyc", "krok", "kroki",
        "słowo", "slowo", "dom", "rano", "wieczór", "dobranoc", "zwroty", "przykład", "przykłady",
        "mówimy", "mowimy", "znaczy", "znaczenie", "polski", "hiszpański", "tabela", "lekcja",
        "początkujący", "test", "plan", "uwaga", "gramatyczna", "zdanie", "rozmowa", "pytania",
        "i", "w", "z", "oraz", "lub", "rodzaju", "gramatycznego", "liczby", "liczb", "podstawowych",
        "pytań", "czasowników", "czasownik", "alfabetu", "wymowy", "litery", "forma", "formalna",
        "nieformalna", "końcówce", "rozróżnienia", "regularnych", "nieregularnych", "słownictwo",
    },
    "es": {
        "hola", "buenos", "buenas", "días", "dias", "tardes", "noches", "gracias", "favor",
        "llamo", "llamas", "llamarse", "qué", "que", "tal", "cómo", "como", "estás", "estas",
        "estoy", "mucho", "gusto", "encantado", "encantada", "soy", "eres", "somos", "tengo",
        "tienes", "quiero", "hablar", "español", "espanol", "bien", "muy", "pero", "para",
        "con", "sin", "una", "uno", "unos", "unas", "los", "las", "del", "por", "esta", "este",
        "esto", "todo", "aquí", "aqui", "ahora", "bienvenido", "bienvenida", "perfecto",
        "claro", "vamos", "empezar", "empecemos", "adiós", "adios", "hasta", "luego", "mañana",
        "manana", "sí", "perdón", "perdon", "disculpa", "dónde", "donde", "cuándo", "cuando",
        "quién", "quien", "porque", "también", "tambien", "siempre", "nunca", "casa", "amigo",
        "amiga", "agua", "comida", "tiempo", "hoy", "ayer", "yo", "tú", "nosotros", "usted",
        "me", "te", "nos", "mi", "tu", "su", "el", "la", "de", "en", "es", "un", "y",
        "ser", "estar", "tener", "hacer", "ir", "venir", "comer", "beber", "vivir", "hablo",
        "saludos", "presentaciones", "personales", "perro", "gato", "libro", "mesa", "café",
        "leche", "pan", "calle", "ciudad", "grande", "pequeño", "pequeña", "nuevo", "nueva",
        "bonito", "bonita", "bueno", "buena", "malo", "mala", "dos", "tres", "cuatro", "cinco",
        "conocer", "conocerte", "ver", "dar", "saber", "poder", "querer", "dormir", "leer",
    },
    "en": {
        "the", "and", "you", "your", "are", "is", "this", "that", "with", "for", "from", "have",
        "hello", "hi", "thanks", "thank", "please", "welcome", "let", "lets", "start", "begin",
        "what", "where", "when", "how", "why", "who", "would", "could", "should", "can", "will",
        "about", "into", "more", "some", "here", "there", "good", "great", "nice", "meet",
        "means", "literally", "pronounce", "pronounced", "like", "just", "write", "type", "level",
        "placement", "questions", "want", "learn", "spanish", "polish", "english", "practice",
    },
    "de": {
        "hallo", "guten", "tag", "morgen", "abend", "danke", "bitte", "ich", "bin", "bist",
        "ist", "wir", "sind", "und", "oder", "aber", "nicht", "sehr", "gut", "wie", "geht",
        "heißt", "heiße", "sprechen", "deutsch", "lernen", "möchte", "kann", "das", "der", "die",
        "ein", "eine", "mit", "für", "von", "auf", "auch", "noch", "schon", "hier",
    },
    "fr": {
        "bonjour", "bonsoir", "salut", "merci", "beaucoup", "je", "suis", "tu", "es", "nous",
        "sommes", "vous", "êtes", "avec", "pour", "dans", "mais", "très", "bien", "comment",
        "ça", "va", "appelle", "français", "parler", "apprendre", "oui", "non", "une", "les",
        "des", "est", "qui", "que", "pas", "plus", "ici", "aujourd", "hui",
    },
    "it": {
        "ciao", "buongiorno", "buonasera", "grazie", "prego", "sono", "sei", "siamo", "chiamo",
        "come", "stai", "molto", "bene", "piacere", "parlare", "italiano", "imparare", "voglio",
        "con", "per", "una", "gli", "delle", "questo", "questa", "anche", "sempre", "qui",
    },
    "pt": {
        "olá", "ola", "bom", "dia", "boa", "tarde", "noite", "obrigado", "obrigada", "por",
        "favor", "sou", "estou", "como", "vai", "tudo", "bem", "muito", "prazer", "chamo",
        "falar", "português", "portugues", "aprender", "quero", "com", "para", "uma", "isso",
        "não", "nao", "sim", "também", "tambem", "aqui",
    },
}

_PL_DIGRAPH_RE = re.compile(r"(cz|sz|rz|dz|dż|dź|ch)", re.IGNORECASE)
_ES_PATTERN_RE = re.compile(r"(ll|rr|ción|sión|ando|iendo|mente)\b", re.IGNORECASE)
_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
_KANA_RE = re.compile(r"[\u3040-\u30FF]")
_HANGUL_RE = re.compile(r"[\uAC00-\uD7AF]")
_CJK_RE = re.compile(r"[\u4E00-\u9FFF]")

_LLM_TAGGER_PROMPT = (
    "You are a strict multilingual voice language tagger for Text-to-Speech.\n"
    "Allowed language tags: {allowed_tags}.\n"
    "Default/primary explanation language: <{primary_lang}>.\n"
    "RULES:\n"
    "1. Wrap EVERY word/fragment of the input text in its exact language tag (e.g. <{primary_lang}>...</{primary_lang}> or <{example_secondary}>...</{example_secondary}>).\n"
    "2. Preserve EVERY word, number, and meaning of the input text VERBATIM — do NOT translate, rewrite, summarize, add, or drop words.\n"
    "3. Never nest tags (close <{primary_lang}> before opening <{example_secondary}>, then reopen <{primary_lang}>).\n"
    "4. Output ONLY the tagged text with zero commentary, markdown, or code fences."
)


def normalize_lang_code(raw: Optional[str]) -> str:
    val = (raw or "").strip()
    if not val:
        return ""
    low = val.lower()
    if low in _NAME_TO_CODE:
        return _NAME_TO_CODE[low]
    primary = low.replace("_", "-").split("-", 1)[0]
    if primary in SUPPORTED_TAG_LANGS:
        return primary
    code = language_name_to_code(val)
    if code and code.lower() in SUPPORTED_TAG_LANGS:
        return code.lower()
    return ""


def _score_span(span: str, cands: Sequence[str], fallback: str) -> Tuple[str, float]:
    if not cands:
        return fallback, 0.0
    if len(cands) == 1:
        return cands[0], 1.0

    if "ru" in cands and _CYRILLIC_RE.search(span):
        return "ru", 10.0
    if "ja" in cands and _KANA_RE.search(span):
        return "ja", 10.0
    if "ko" in cands and _HANGUL_RE.search(span):
        return "ko", 10.0
    if "zh" in cands and _CJK_RE.search(span) and not _KANA_RE.search(span):
        return "zh", 10.0

    words = [w.lower() for w in _WORD_RE.findall(span)]
    if not words:
        return fallback, 0.0

    scores = {c: 0.0 for c in cands}
    for lang in cands:
        uniq = _UNIQUE_CHARS.get(lang)
        if uniq:
            scores[lang] += sum(1 for ch in span if ch in uniq) * 4.0
        shared = _SHARED_ACCENTS.get(lang)
        if shared:
            scores[lang] += sum(1 for ch in span if ch in shared) * 1.2
        sw = _STOPWORDS.get(lang)
        if sw:
            for w in words:
                if w in sw:
                    scores[lang] += 2.8 if len(w) >= 3 else 1.2

    if "pl" in scores:
        scores["pl"] += len(_PL_DIGRAPH_RE.findall(span)) * 1.4
    if "es" in scores:
        scores["es"] += len(_ES_PATTERN_RE.findall(span)) * 1.3
        low = span.lower()
        for phrase in ("me llamo", "qué tal", "que tal", "mucho gusto", "por favor", "buenos días", "buenos dias", "buenas tardes", "buenas noches", "cómo estás", "como estas", "hasta luego"):
            if phrase in low:
                scores["es"] += 6.0

    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    best_lang, best_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0.0
    margin = best_score - second_score
    if best_score < 1.2 or margin < 0.6:
        return fallback, 0.0
    return best_lang, margin


def _extract_structure_spans(raw_markdown: str) -> Tuple[List[str], bool]:
    """Extract ordered speech spans from raw Markdown using tables, bold, italic, quotes & dividers.

    Returns `(spans, had_visual_foreign_cues)`.
    """
    text = (raw_markdown or "").replace("\r\n", "\n")
    text = re.sub(r"```[\s\S]*?```", " ", text)
    raw_lines = text.split("\n")

    spans: List[str] = []
    had_visual_cues = False

    for idx, line in enumerate(raw_lines):
        if _TABLE_SEP_LINE_RE.match(line):
            continue
        if "|" in line:
            if idx + 1 < len(raw_lines) and _TABLE_SEP_LINE_RE.match(raw_lines[idx + 1]):
                continue  # skip header row
            had_visual_cues = True
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            for cell in cells:
                cleaned = strip_markdown_for_speech(cell)
                if cleaned:
                    spans.append(cleaned)
            continue

        # Split non-table line around **bold**, *italic*, and quoted spans before stripping markdown
        for part in _VISUAL_SPAN_RE.split(line):
            if not part or not part.strip():
                continue
            is_cue = bool(_VISUAL_SPAN_RE.fullmatch(part))
            if is_cue:
                had_visual_cues = True
                cleaned = strip_markdown_for_speech(part).strip("„”«»\"' ").strip()
                if cleaned:
                    spans.append(cleaned)
            else:
                cleaned_block = strip_markdown_for_speech(part)
                for sub in _CLAUSE_DIVIDER_RE.split(cleaned_block):
                    sub_clean = sub.strip("„”«»\"'–—= \t\n").strip()
                    if sub_clean:
                        spans.append(sub_clean)

    return spans, had_visual_cues


def tag_text_local(
    raw_markdown: str,
    *,
    primary_lang: str = "pl",
    secondary_langs: Iterable[str] = (),
) -> Tuple[str, Set[str], bool]:
    """Stage A local structure-aware tagger (<5 ms).

    Returns `(tagged_speech_text, detected_langs, has_mixed_or_visual_cues)`.
    """
    # If caller/LLM already embedded valid <pl>/<es> tags, strip markdown while preserving them!
    if _VALID_TAG_RE.search(raw_markdown or ""):
        clean_existing = strip_markdown_for_speech(raw_markdown)
        found = {
            m.lower().strip("</>").replace("lang:", "")
            for m in _VALID_TAG_RE.findall(clean_existing)
            if not m.startswith("</")
        }
        return clean_existing, found or {primary_lang}, False

    base = normalize_lang_code(primary_lang) or "en"
    cands: List[str] = [base]
    for s in secondary_langs:
        c = normalize_lang_code(s)
        if c and c not in cands:
            cands.append(c)

    spans, had_visual_cues = _extract_structure_spans(raw_markdown)
    if not spans:
        clean = strip_markdown_for_speech(raw_markdown)
        return (f"<{base}>{clean}</{base}>" if clean else ""), {base}, False

    runs: List[Tuple[str, str]] = []
    prev_lang = base
    for sp in spans:
        if not re.search(r"[A-Za-z0-9À-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźżА-Яа-яЁё\u3040-\u9FFF\uAC00-\uD7AF]", sp):
            continue
        lang, margin = _score_span(sp, cands, fallback=base)
        if margin == 0.0:
            lang = prev_lang if len(sp.split()) <= 2 else base
        else:
            prev_lang = lang
        if runs and runs[-1][0] == lang:
            p_lang, p_txt = runs[-1]
            sep = " " if p_txt[-1] in ".!?:;," else " "
            runs[-1] = (p_lang, f"{p_txt}{sep}{sp}")
        else:
            runs.append((lang, sp))

    detected = {lang for lang, _ in runs} or {base}
    tagged = " ".join(f"<{lang}>{txt}</{lang}>" for lang, txt in runs)
    needs_llm_refinement = len(cands) > 1 and (len(detected) > 1 or had_visual_cues)
    return tagged, detected, needs_llm_refinement


def _verify_llm_tagged_output(clean_input: str, llm_output: str, allowed_langs: Sequence[str]) -> Optional[str]:
    """Ensure Stage B LLM output has valid tags and preserved original words without hallucination."""
    out = (llm_output or "").strip()
    if not out:
        return None
    # Strip accidental code fences around LLM response
    out = re.sub(r"^```[a-zA-Z]*\s*", "", out)
    out = re.sub(r"\s*```$", "", out).strip()
    if not _VALID_TAG_RE.search(out):
        return None

    stripped_out = _VALID_TAG_RE.sub(" ", out)
    in_words = [w.lower() for w in _WORD_RE.findall(clean_input)]
    out_words = [w.lower() for w in _WORD_RE.findall(stripped_out)]
    if not in_words or not out_words:
        return None

    ratio = len(out_words) / float(len(in_words))
    if ratio < 0.85 or ratio > 1.18:
        return None

    in_set = set(in_words)
    overlap = sum(1 for w in out_words if w in in_set) / float(len(out_words))
    if overlap < 0.85:
        return None

    # Validate that any language tags used belong to allowed_langs (if specified)
    allowed_set = set(allowed_langs)
    if allowed_set:
        open_tags = re.findall(rf"<(?:lang:({_TAG_LANGS_PATTERN})|({_TAG_LANGS_PATTERN}))>", out, re.IGNORECASE)
        for g1, g2 in open_tags:
            code = (g1 or g2 or "").lower()
            if code and code not in allowed_set:
                # Replace stray unallowed tag with primary language tag
                primary = allowed_langs[0]
                out = re.sub(rf"<(?:lang:)?{code}>", f"<{primary}>", out, flags=re.IGNORECASE)
                out = re.sub(rf"</{code}>", f"</{primary}>", out, flags=re.IGNORECASE)
    return out


async def tag_text_hybrid(
    raw_markdown: str,
    *,
    primary_lang: str = "pl",
    secondary_langs: Iterable[str] = (),
    strategy: str = "hybrid",
    tagger_provider_id: Optional[str] = None,
    failover_provider_id: Optional[str] = None,
    session_id: str = "default",
) -> Tuple[str, str]:
    """Run Hybrid A+B language tagging for TTS.

    Returns `(tagged_speech_text, trace_note)`.
    """
    base = normalize_lang_code(primary_lang) or "en"
    allowed: List[str] = [base]
    for s in secondary_langs:
        c = normalize_lang_code(s)
        if c and c not in allowed:
            allowed.append(c)

    local_tagged, detected, has_mixed_or_cues = tag_text_local(
        raw_markdown,
        primary_lang=base,
        secondary_langs=allowed[1:],
    )

    strat = (strategy or "hybrid").strip().lower()
    if strat == "local_only" or not tagger_provider_id or len(allowed) <= 1:
        return local_tagged, f"local-tag({','.join(sorted(detected))})"

    # In hybrid mode, skip Stage B LLM call when text is unambiguously single-language with no cues
    if strat == "hybrid" and not has_mixed_or_cues:
        return local_tagged, f"hybrid-fast-local({','.join(sorted(detected))})"

    # If raw_markdown ALREADY has valid explicit <es>/<pl> tags, no need to burn an LLM call
    if _VALID_TAG_RE.search(raw_markdown or ""):
        return local_tagged, f"preserved-tags({','.join(sorted(detected))})"

    clean_speech = strip_markdown_for_speech(raw_markdown)
    if not clean_speech:
        return local_tagged, "empty"

    allowed_tags_str = ", ".join(f"<{c}>...</{c}>" for c in allowed)
    example_secondary = allowed[1] if len(allowed) > 1 else base
    sys_prompt = _LLM_TAGGER_PROMPT.format(
        allowed_tags=allowed_tags_str,
        primary_lang=base,
        example_secondary=example_secondary,
    )

    try:
        llm_out = await call_llm_batch(
            primary_provider_id=tagger_provider_id,
            failover_provider_id=failover_provider_id,
            system_prompt=sys_prompt,
            user_text=clean_speech,
            temperature=0.0,
            max_tokens=min(4096, max(1024, len(clean_speech) * 2)),
            session_id=session_id,
        )
        verified = _verify_llm_tagged_output(clean_speech, llm_out or "", allowed)
        if verified:
            return verified, f"hybrid-llm-tag({','.join(allowed)})"
        logger.info("Language tagger LLM output failed word-preservation check; falling back to local Stage A.")
    except Exception as exc:
        logger.warning("Language tagger LLM failed (%s); falling back to local Stage A.", exc)

    return local_tagged, f"local-fallback({','.join(sorted(detected))})"


_LANG_COL_NAMES: dict[str, set[str]] = {
    "es": {"hiszpański", "hiszpanski", "español", "espanol", "spanish", "spanisch", "espagnol"},
    "en": {"angielski", "english", "inglés", "ingles", "englisch", "anglais"},
    "pl": {"polski", "polsku", "polish", "polaco", "polnisch", "polonais"},
    "de": {"niemiecki", "deutsch", "german", "alemán", "aleman", "allemand"},
    "fr": {"francuski", "français", "francais", "french", "francés", "frances", "französisch"},
    "it": {"włoski", "wloski", "italiano", "italian", "italienisch", "italien"},
    "pt": {"portugalski", "português", "portugues", "portuguese", "portugiesisch", "portugais"},
    "ru": {"rosyjski", "russian", "ruso", "russisch", "русский"},
    "ja": {"japoński", "japonski", "japanese", "japonés", "japanisch"},
    "ko": {"koreański", "koreanski", "korean", "coreano", "koreanisch"},
    "zh": {"chiński", "chinski", "chinese", "chino", "chinesisch"},
}
_GENERIC_TARGET_COL_KEYWORDS = {
    "zwrot", "zwroty", "przykład", "przyklad", "zdanie", "forma", "wyrażenie", "wyrazenie",
    "słowo", "slowo", "czasownik", "example", "phrase", "word", "expression", "dialogue", "dialog",
    "ejemplo", "frase", "palabra", "beispiel", "satz", "wort", "exemple",
}
_SKIP_COL_KEYWORDS = {
    "wymowa", "pronunciation", "pronunciación", "pronunciacion", "aussprache", "prononciation",
    "tłumaczenie", "tlumaczenie", "translation", "traducción", "traduccion", "übersetzung", "traduction",
    "znaczenie", "meaning", "significado", "bedeutung", "sens",
    "uwaga", "uwagi", "note", "notes", "nota", "kiedy", "when", "użycie", "uzycie",
    "litera", "letter", "zaimek", "osoba", "person", "tip", "hint",
}
_BRACKET_PHONETIC_RE = re.compile(r"^\s*\[[^\]]+\]\s*$")
_HAS_LETTERS_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźżА-Яа-яЁё]")
_PAREN_SPAN_RE = re.compile(r"(\([^()\n]{2,160}\))")
_PAIR_SPLIT_RE = re.compile(r"^(.+?)(\s+[–—=]\s+|\s+-\s+)(.+)$")
_PL_STRICT_DIGRAPH_RE = re.compile(r"(cz|sz|rz|dz|dż|dź)", re.IGNORECASE)


def _contains_primary_lang_signal(text: str, primary_lang: str) -> bool:
    """Return True if text clearly contains characters or stopwords belonging to primary_lang."""
    if not text:
        return False
    uniq = _UNIQUE_CHARS.get(primary_lang)
    if uniq and any(ch in uniq for ch in text):
        return True
    words = [w.lower() for w in _WORD_RE.findall(text)]
    if not words:
        return False
    stops = _STOPWORDS.get(primary_lang, set())
    if stops and any(w in stops for w in words):
        return True
    if primary_lang == "pl" and any(_PL_STRICT_DIGRAPH_RE.search(w) for w in words):
        return True
    return False


def _classify_table_column(header: str, target_langs: Sequence[str], primary_lang: str) -> Optional[str]:
    """Return target lang code if table column header clearly denotes a target-language column, 'skip' for native/phonetic columns, or None."""
    low = strip_markdown_for_speech(header).strip().lower()
    if not low:
        return None
    words = set(_WORD_RE.findall(low))
    # Explicit primary-language column is always skipped (dynamic for any primary language!)
    if words & _LANG_COL_NAMES.get(primary_lang, set()):
        return "skip"
    if words & _SKIP_COL_KEYWORDS:
        return "skip"
    # Match an explicit target-language name column first (e.g., "English", "Deutsch", "Polski", "Hiszpański")
    for lang in target_langs:
        if words & _LANG_COL_NAMES.get(lang, set()):
            return lang
    # Generic example/phrase/word column maps to the first configured target language
    if target_langs and (words & _GENERIC_TARGET_COL_KEYWORDS):
        return target_langs[0]
    return None


def _wrap_preserving_inline_md(token: str, lang: str) -> str:
    """Wrap a Markdown inline span in <lang>...</lang> cleanly while preserving outer **bold** / *italic* markers."""
    s = token.strip()
    if not s or _VALID_TAG_RE.search(s):
        return token
    lead = token[: len(token) - len(token.lstrip())]
    trail = token[len(token.rstrip()) :]
    for marker in ("***", "**", "__", "*"):
        if s.startswith(marker) and s.endswith(marker) and len(s) > len(marker) * 2:
            inner = s[len(marker) : -len(marker)]
            return f"{lead}{marker}<{lang}>{inner}</{lang}>{marker}{trail}"
    return f"{lead}<{lang}>{s}</{lang}>{trail}"


def annotate_markdown_target_spans(
    raw_markdown: str,
    *,
    primary_lang: str = "pl",
    secondary_langs: Iterable[str] = (),
) -> str:
    """Wrap detected target-language words/phrases/cells in <lang>...</lang> while preserving 100% of Markdown formatting.

    Runs locally in <3 ms (zero LLM calls). Never touches fenced code blocks, phonetic [brackets],
    or primary-language explanation columns.
    """
    if not raw_markdown or not raw_markdown.strip():
        return raw_markdown or ""
    if _VALID_TAG_RE.search(raw_markdown):
        return raw_markdown

    base = normalize_lang_code(primary_lang) or "en"
    targets: List[str] = []
    for s in secondary_langs:
        c = normalize_lang_code(s)
        if c and c != base and c not in targets:
            targets.append(c)
    if not targets:
        return raw_markdown

    cands = [base, *targets]
    target_set = set(targets)
    lines = raw_markdown.replace("\r\n", "\n").split("\n")
    out_lines: List[str] = []
    in_code_fence = False
    active_table_cols: Optional[List[Optional[str]]] = None

    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_fence = not in_code_fence
            active_table_cols = None
            out_lines.append(line)
            continue
        if in_code_fence or not stripped:
            if not stripped:
                active_table_cols = None
            out_lines.append(line)
            continue

        # Horizontal rule or table separator
        if _TABLE_SEP_LINE_RE.match(stripped) or re.match(r"^(-{3,}|\*{3,}|_{3,})$", stripped):
            out_lines.append(line)
            continue

        # Markdown table header / data rows
        if "|" in stripped:
            if idx + 1 < len(lines) and _TABLE_SEP_LINE_RE.match(lines[idx + 1].strip()):
                headers = [c.strip() for c in stripped.strip("|").split("|")]
                active_table_cols = [_classify_table_column(h, targets, base) for h in headers]
                out_lines.append(line)
                continue

            if active_table_cols is not None:
                has_leading = stripped.startswith("|")
                has_trailing = stripped.endswith("|")
                cells = [c.strip() for c in stripped.strip("|").split("|")]
                new_cells: List[str] = []
                for c_idx, cell in enumerate(cells):
                    col_role = active_table_cols[c_idx] if c_idx < len(active_table_cols) else None
                    plain = strip_markdown_for_speech(cell).strip()
                    if (
                        not plain
                        or col_role == "skip"
                        or _BRACKET_PHONETIC_RE.match(cell)
                        or not _HAS_LETTERS_RE.search(plain)
                        or len(plain) <= 1
                    ):
                        new_cells.append(cell)
                        continue
                    if col_role in target_set:
                        # Double-check the cell isn't clearly primary language (e.g. Polish note inside example col)
                        det_lang, margin = _score_span(plain, cands, fallback=col_role)
                        if det_lang == base and margin >= 2.0:
                            new_cells.append(cell)
                        else:
                            new_cells.append(_wrap_preserving_inline_md(cell, col_role))
                    else:
                        det_lang, margin = _score_span(plain, cands, fallback=base)
                        if det_lang in target_set and margin >= 1.0:
                            new_cells.append(_wrap_preserving_inline_md(cell, det_lang))
                        else:
                            new_cells.append(cell)
                joined = " | ".join(new_cells)
                prefix = "| " if has_leading else ""
                suffix = " |" if has_trailing else ""
                out_lines.append(f"{prefix}{joined}{suffix}")
                continue
        else:
            active_table_cols = None

        # Headings: leave heading titles clean (avoid cluttering section headers)
        if re.match(r"^#{1,4}\s+", stripped):
            out_lines.append(line)
            continue

        # Non-table lines:
        # 1) Annotate visual cues (**bold**, *italic*, quoted spans) that are pure target language
        # 2) In non-visual segments, also annotate pure target-language parenthesized examples like (el/la, un/una)
        parts = _VISUAL_SPAN_RE.split(line)
        changed = False
        rebuilt: List[str] = []
        for part in parts:
            if not part:
                continue
            if _VISUAL_SPAN_RE.fullmatch(part):
                plain = strip_markdown_for_speech(part).strip("„”«»\"' ").strip()
                if (
                    plain
                    and len(plain) > 1
                    and not _BRACKET_PHONETIC_RE.match(plain)
                    and _HAS_LETTERS_RE.search(plain)
                    and not _contains_primary_lang_signal(plain, base)
                ):
                    det_lang, margin = _score_span(plain, cands, fallback=base)
                    if det_lang in target_set and margin >= 0.8:
                        rebuilt.append(_wrap_preserving_inline_md(part, det_lang))
                        changed = True
                        continue
                rebuilt.append(part)
                continue

            # Scan parenthesized groups inside plain text (e.g. "rodzaju gramatycznego (el/la, un/una)")
            if "(" in part and ")" in part:
                sub_parts = _PAREN_SPAN_RE.split(part)
                for sp in sub_parts:
                    if not sp:
                        continue
                    if _PAREN_SPAN_RE.fullmatch(sp):
                        inner = sp[1:-1]
                        plain_in = strip_markdown_for_speech(inner).strip()
                        if (
                            plain_in
                            and len(plain_in) > 1
                            and _HAS_LETTERS_RE.search(plain_in)
                            and not _contains_primary_lang_signal(plain_in, base)
                        ):
                            det_lang, margin = _score_span(plain_in, cands, fallback=base)
                            if det_lang in target_set and margin >= 0.8:
                                rebuilt.append(f"(<{det_lang}>{inner}</{det_lang}>)")
                                changed = True
                                continue
                    rebuilt.append(sp)
            else:
                rebuilt.append(part)

        # 3) If neither visual cues nor parenthesized groups matched, check plain bullet/dialogue lines:
        #    - First split translation pairs ("Hola — Cześć") and tag ONLY the pure target-language side
        #    - Otherwise tag the whole body ONLY if it has ZERO primary-language signals and no parentheses
        if not changed:
            m_prefix = re.match(r"^(\s*(?:[-*•–—]|\d+[.)])\s+|\s*[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]{1,18}:\s+)(.+)$", line)
            if m_prefix:
                lead_p, body_p = m_prefix.group(1), m_prefix.group(2)
                m_pair = _PAIR_SPLIT_RE.match(body_p)
                if m_pair:
                    left_s, sep_s, right_s = m_pair.group(1), m_pair.group(2), m_pair.group(3)
                    left_out, right_out = left_s, right_s
                    for side_idx, side_txt in enumerate((left_s, right_s)):
                        plain_side = strip_markdown_for_speech(side_txt).strip()
                        if (
                            plain_side
                            and len(plain_side) > 1
                            and _HAS_LETTERS_RE.search(plain_side)
                            and not _contains_primary_lang_signal(plain_side, base)
                        ):
                            det_lang, margin = _score_span(plain_side, cands, fallback=base)
                            if det_lang in target_set and margin >= 1.0:
                                wrapped_side = _wrap_preserving_inline_md(side_txt, det_lang)
                                if side_idx == 0:
                                    left_out = wrapped_side
                                else:
                                    right_out = wrapped_side
                    if left_out != left_s or right_out != right_s:
                        out_lines.append(f"{lead_p}{left_out}{sep_s}{right_out}")
                        continue
                elif "(" not in body_p and ")" not in body_p:
                    plain_body = strip_markdown_for_speech(body_p).strip()
                    if (
                        plain_body
                        and len(plain_body) > 2
                        and _HAS_LETTERS_RE.search(plain_body)
                        and not _contains_primary_lang_signal(plain_body, base)
                    ):
                        det_lang, margin = _score_span(plain_body, cands, fallback=base)
                        if det_lang in target_set and margin >= 1.5:
                            out_lines.append(f"{lead_p}<{det_lang}>{body_p}</{det_lang}>")
                            continue

        out_lines.append("".join(rebuilt))

    return "\n".join(out_lines)
