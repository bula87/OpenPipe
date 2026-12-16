"""Tests for explicit LLM-marked quick-reply extraction and streaming filter."""
from __future__ import annotations

from app.core.quick_replies import QuickReplyStreamFilter, extract_quick_replies
from app.plugins.providers.openai.plugin import OpenAIPlugin
from app.services.templates import get_template


def test_extract_quick_replies_bracket_and_clean_tail():
    raw = (
        "To koniec Części 1. Gdy będziesz gotowy, przejdziemy do Części 2. Czy zaczynamy? 🇪🇸\n\n"
        "[[replies: Tak, zaczynamy Część 2 | Mam pytanie o wymowę | Powtórzmy czasowniki]]"
    )
    clean, replies = extract_quick_replies(raw)
    assert clean == "To koniec Części 1. Gdy będziesz gotowy, przejdziemy do Części 2. Czy zaczynamy? 🇪🇸"
    assert replies == ["Tak, zaczynamy Część 2", "Mam pytanie o wymowę", "Powtórzmy czasowniki"]


def test_extract_quick_replies_xml_fallback_and_dedupe_cap():
    raw = "Choose a path?\n<quick_replies>Open door | open door | Inspect desk | Call out | Wait | Run</quick_replies>"
    clean, replies = extract_quick_replies(raw)
    assert clean == "Choose a path?"
    assert replies == ["Open door", "Inspect desk", "Call out", "Wait"]


def test_extract_quick_replies_preserves_normal_text_and_tags():
    raw = "W Hiszpanii używamy **tú** i **usted**. Zobacz [link](https://example.com), [[1, 2]], oraz <es>Hola</es>."
    clean, replies = extract_quick_replies(raw)
    assert clean == raw
    assert replies == []


def test_stream_filter_character_by_character_zero_leak():
    raw = (
        "• **tú** — nieformalnie.\n"
        "• **usted** — formalnie.\n\n"
        "Czy zaczynamy Część 2? 🇪🇸\n\n"
        "[[replies: Tak, zaczynamy | Mam pytanie]]"
    )
    flt = QuickReplyStreamFilter()
    emitted = []
    for ch in raw:
        piece = flt.feed(ch)
        if piece:
            emitted.append(piece)
    tail, replies = flt.finish()
    if tail:
        emitted.append(tail)

    full = "".join(emitted)
    assert "[[replies" not in full
    assert full == "• **tú** — nieformalnie.\n• **usted** — formalnie.\n\nCzy zaczynamy Część 2? 🇪🇸"
    assert flt.clean_text == full
    assert replies == ["Tak, zaczynamy", "Mam pytanie"]


def test_stream_filter_preserves_legitimate_brackets_and_lang_tags():
    chunks = ["Array: [[1", ", 2]] and ", "<es>Buenos ", "días</es> [ok](x)"]
    flt = QuickReplyStreamFilter()
    out = "".join(flt.feed(c) for c in chunks)
    tail, replies = flt.finish()
    out += tail
    assert out == "Array: [[1, 2]] and <es>Buenos días</es> [ok](x)"
    assert replies == []


def test_stream_filter_drops_unclosed_truncated_marker_cleanly():
    chunks = ["Czy zaczynamy?\n\n[[rep", "lies: Tak, zaczynamy | Nie, później"]
    flt = QuickReplyStreamFilter()
    out = "".join(flt.feed(c) for c in chunks)
    tail, replies = flt.finish()
    out += tail
    assert out == "Czy zaczynamy?"
    assert replies == ["Tak, zaczynamy", "Nie, później"]


def test_universal_llm_schema_and_template_defaults():
    manifest = OpenAIPlugin.get_manifest()
    props = manifest.capability_node_blueprint.config_schema["properties"]
    assert "enable_quick_replies" in props
    assert props["enable_quick_replies"]["default"] is True

    teacher = get_template("spanish_teacher")
    assert teacher is not None
    t_llm = next(n for n in teacher["dag_json"]["nodes"] if n["id"] == "n_llm")
    assert t_llm["data"]["enable_quick_replies"] is True

    companion = get_template("virtual_companion")
    assert companion is not None
    c_llm = next(n for n in companion["dag_json"]["nodes"] if n["id"] == "n_llm")
    assert c_llm["data"]["enable_quick_replies"] is False
