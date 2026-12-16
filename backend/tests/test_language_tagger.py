"""Tests for Hybrid A+B Language Guard & Voice Tagger, stream-through TTS, and on-demand /speak."""
from __future__ import annotations

import asyncio

from app.core.llm_context import merge_llm_context
from app.core.protocol import PayloadFormat, PipelineMessage, StreamType
from app.plugins.providers.openai import plugin as openai_mod
from app.plugins.providers.openai_tts import plugin as tts_mod
from app.plugins.utilities.language_guard import plugin as lg_mod
from app.plugins.utilities.language_guard import tagger as tagger_mod


def test_stage_a_local_tagger_handles_bold_tables_quotes_and_emojis():
    raw = (
        "### Powitania 👋\n\n"
        "Słowo **casa** oznacza dom, a zwrot „me llamo” to nazywam się.\n\n"
        "| Hiszpański | Polski |\n"
        "|---|---|\n"
        "| **Hola** | Cześć |\n"
        "| **Buenos días** | Dzień dobry |\n"
    )
    tagged, langs, has_cues = tagger_mod.tag_text_local(raw, primary_lang="pl", secondary_langs=["es"])
    assert "pl" in langs and "es" in langs
    assert has_cues is True
    assert "<es>casa</es>" in tagged
    assert "<es>Hola</es>" in tagged
    assert "<es>Buenos días</es>" in tagged
    assert "|" not in tagged and "---" not in tagged and "👋" not in tagged and "**" not in tagged


def test_stage_b_hybrid_uses_llm_when_mixed_and_falls_back_on_word_drift(monkeypatch):
    # 1. Clean single-language reply with no cues -> skips LLM in hybrid mode
    called = False

    async def _fail_llm(**kwargs):
        nonlocal called
        called = True
        return ""

    monkeypatch.setattr(tagger_mod, "call_llm_batch", _fail_llm)
    out_single, note_single = asyncio.run(
        tagger_mod.tag_text_hybrid(
            "Świetnie, idzie Ci bardzo dobrze!",
            primary_lang="pl",
            secondary_langs=["es"],
            strategy="hybrid",
            tagger_provider_id="p-fast",
        )
    )
    assert called is False
    assert note_single.startswith("hybrid-fast-local")
    assert out_single == "<pl>Świetnie, idzie Ci bardzo dobrze!</pl>"

    # 2. Mixed reply -> calls Stage B fast LLM and accepts verified tagged output
    async def _good_llm(**kwargs):
        return "<pl>Słowo</pl> <es>casa</es> <pl>oznacza dom.</pl>"

    monkeypatch.setattr(tagger_mod, "call_llm_batch", _good_llm)
    out_llm, note_llm = asyncio.run(
        tagger_mod.tag_text_hybrid(
            "Słowo **casa** oznacza dom.",
            primary_lang="pl",
            secondary_langs=["es"],
            strategy="hybrid",
            tagger_provider_id="p-fast",
        )
    )
    assert note_llm.startswith("hybrid-llm-tag")
    assert out_llm == "<pl>Słowo</pl> <es>casa</es> <pl>oznacza dom.</pl>"

    # 3. Hallucinated / rewritten LLM output -> rejected by word-preservation check, falls back cleanly to Stage A!
    async def _bad_llm(**kwargs):
        return "<pl>Zupełnie inne zmyślone zdanie o pogodzie w Londynie.</pl>"

    monkeypatch.setattr(tagger_mod, "call_llm_batch", _bad_llm)
    out_fb, note_fb = asyncio.run(
        tagger_mod.tag_text_hybrid(
            "Słowo **casa** oznacza dom.",
            primary_lang="pl",
            secondary_langs=["es"],
            strategy="hybrid",
            tagger_provider_id="p-fast",
        )
    )
    assert note_fb.startswith("local-fallback")
    assert "<es>casa</es>" in out_fb


def test_language_guard_stream_through_keeps_rich_markdown_and_tags_tts(monkeypatch):
    """Non-blocking stream: n_lang yields rich Markdown untouched and attaches tts_tagged_text for n_tts."""
    rich_chunks = [
        "### Powitania\n\n",
        "Słowo **casa** oznacza dom.\n",
        "| Hiszpański | Polski |\n|---|---|\n| **Hola** | Cześć |",
    ]

    async def _gen():
        for c in rich_chunks:
            yield PipelineMessage(session_id="s1", source_node_id="n_llm", data=c, context={})

    in_ctx = merge_llm_context(
        PipelineMessage(session_id="s1", source_node_id="n_llm", data=""),
        user_settings={"native_language": "Polish"},
        system_variables={"target_language": "Spanish"},
    )
    in_ctx["had_input_audio"] = True

    in_msg = PipelineMessage(
        session_id="s1",
        source_node_id="n_llm",
        format=PayloadFormat.TEXT,
        stream_type=StreamType.GENERATOR,
        data=_gen(),
        context=in_ctx,
    )

    plugin = lg_mod.LanguageGuardPlugin()
    out_msg = asyncio.run(
        plugin.execute_node(
            "language_guard",
            {
                "node_id": "n_lang",
                "operation_mode": "tag_for_tts",
                "tagging_strategy": "local_only",
                "target_language_mode": "user_settings",
                "target_language_var": "native_language",
                "preserve_target_language": "Spanish",
            },
            "text_input",
            in_msg,
        )
    )
    assert out_msg.stream_type == StreamType.GENERATOR

    async def _collect():
        collected_text = []
        tagged_ctx = None
        async for ch in out_msg.data:
            if isinstance(ch, PipelineMessage):
                if ch.data:
                    collected_text.append(str(ch.data))
                if ch.context and ch.context.get("tts_tagged_text"):
                    tagged_ctx = ch.context["tts_tagged_text"]
        return "".join(collected_text), tagged_ctx

    streamed_text, tagged_for_tts = asyncio.run(_collect())
    # Original streamed chat text stays 100% rich Markdown with ZERO <pl>/<es> tags!
    assert "### Powitania" in streamed_text
    assert "| **Hola** | Cześć |" in streamed_text
    assert "<pl>" not in streamed_text and "<es>" not in streamed_text

    # TTS payload has stripped Markdown + exact <pl>/<es> tags!
    assert tagged_for_tts is not None
    assert "<es>casa</es>" in tagged_for_tts
    assert "<es>Hola</es>" in tagged_for_tts
    assert "|" not in tagged_for_tts and "###" not in tagged_for_tts


def test_on_demand_speak_runs_pipeline_language_tagger(client, monkeypatch):
    """POST /chat-sessions/{sid}/messages/{mid}/speak runs Language Guard tagger before calling TTS."""
    llm_p = client.post(
        "/api/v1/providers",
        json={
            "name": "Mock LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-llm.local/v1", "model": "m1", "api_key": "k1"},
        },
    ).json()
    tts_p = client.post(
        "/api/v1/providers",
        json={
            "name": "Mock TTS",
            "plugin_type": "tts",
            "plugin_subtype": "openai_tts_provider",
            "config": {"base_url": "http://mock-tts.local/v1", "model": "sofia-multi", "api_key": "k1"},
        },
    ).json()

    dag = {
        "nodes": [
            {"id": "n_in", "type": "custom_node", "position": {"x": 0, "y": 0}, "data": {"plugin_type": "openai_api_ingress", "placement": "edge_ingress", "model_slug": "speak-tag-test"}},
            {"id": "n_llm", "type": "custom_node", "position": {"x": 250, "y": 0}, "data": {"plugin_type": "universal_llm", "placement": "middle", "provider_instance_id": llm_p["id"], "streaming": False}},
            {
                "id": "n_lang",
                "type": "custom_node",
                "position": {"x": 500, "y": 0},
                "data": {
                    "plugin_type": "language_guard",
                    "placement": "middle",
                    "operation_mode": "tag_for_tts",
                    "tagging_strategy": "local_only",
                    "target_language_mode": "static",
                    "target_language": "pl",
                    "preserve_target_language": "Spanish",
                },
            },
            {"id": "n_tts", "type": "custom_node", "position": {"x": 750, "y": 0}, "data": {"plugin_type": "universal_tts", "placement": "middle", "provider_instance_id": tts_p["id"], "tts_trigger": "when_audio_input"}},
            {"id": "n_out", "type": "custom_node", "position": {"x": 1000, "y": 0}, "data": {"plugin_type": "openai_api_egress", "placement": "edge_egress"}},
        ],
        "edges": [
            {"id": "e1", "source": "n_in", "sourceHandle": "text_output", "target": "n_llm", "targetHandle": "text_input"},
            {"id": "e2", "source": "n_llm", "sourceHandle": "text_output", "target": "n_lang", "targetHandle": "text_input"},
            {"id": "e3", "source": "n_lang", "sourceHandle": "text_output", "target": "n_tts", "targetHandle": "text_input"},
            {"id": "e4", "source": "n_tts", "sourceHandle": "audio_output", "target": "n_out", "targetHandle": "text_input"},
        ],
    }
    pipe = client.post("/api/v1/pipelines", json={"name": "Speak Tag Test", "dag_json": dag}).json()
    client.put(f"/api/v1/pipelines/{pipe['id']}", json={"is_enabled": True, "dag_json": dag})
    sess = client.post("/api/v1/chat-sessions", json={"model_slug": "speak-tag-test", "pipeline_id": pipe["id"], "title": "T"}).json()

    # Fake LLM returns pure rich Markdown (no tags!)
    class _FakeResp:
        def __init__(self, status=200, j=None, content=b"", ctype="application/json"):
            self.status_code = status
            self._j = j or {}
            self.content = content
            self.headers = {"content-type": ctype}
        def raise_for_status(self):
            pass
        def json(self):
            return self._j

    tts_inputs: list[str] = []

    class _MockLlm:
        is_closed = False
        async def post(self, url, headers=None, json=None, timeout=None):
            return _FakeResp(200, j={"choices": [{"message": {"content": "### Lekcja\n\nSłowo **casa** oznacza dom."}}]})

    class _MockTts:
        is_closed = False
        async def post(self, url, headers=None, json=None, timeout=None):
            tts_inputs.append(str((json or {}).get("input") or ""))
            return _FakeResp(200, content=b"ID3FAKEAUDIO", ctype="audio/mpeg")

    async def _llm_c():
        return _MockLlm()

    async def _tts_c():
        return _MockTts()

    monkeypatch.setattr(openai_mod, "_get_shared_client", _llm_c)
    monkeypatch.setattr(tts_mod, "_get_client", _tts_c)

    # 1. Text turn -> zero TTS calls, saved message stays pure rich Markdown
    r = client.post(
        "/api/v1/chat-sessions/completions",
        headers={"X-Session-Id": sess["id"]},
        json={"model": "speak-tag-test", "stream": False, "messages": [{"role": "user", "content": "Cześć!"}]},
    )
    assert r.status_code == 200
    assert tts_inputs == []
    detail = client.get(f"/api/v1/chat-sessions/{sess['id']}").json()
    asst = next(m for m in reversed(detail["messages"]) if m["role"] == "assistant")
    assert "### Lekcja" in asst["content"] and "<es>" not in asst["content"]

    # 2. On-demand /speak -> runs language_guard tagger and sends tagged speech to TTS!
    sp = client.post(f"/api/v1/chat-sessions/{sess['id']}/messages/{asst['id']}/speak")
    assert sp.status_code == 200, sp.text
    assert len(tts_inputs) == 1
    assert "<es>casa</es>" in tts_inputs[0]
    assert "###" not in tts_inputs[0]
    assert "**" not in tts_inputs[0]

    # 3. Saved metadata_json includes annotated_content with clickable <es> span while content stays pure Markdown!
    assert "<es>casa</es>" in (asst.get("metadata_json") or {}).get("annotated_content", "")

    # 4. On-demand /speak-phrase -> wraps phrase in <es>...</es>, synthesizes, and caches repeat taps
    p1 = client.post(
        f"/api/v1/chat-sessions/{sess['id']}/speak-phrase",
        json={"text": "Buenos días", "lang": "es"},
    )
    assert p1.status_code == 200, p1.text
    assert p1.json()["cached"] is False
    assert tts_inputs[-1] == "<es>Buenos días</es>"
    assert len(tts_inputs) == 2

    p2 = client.post(
        f"/api/v1/chat-sessions/{sess['id']}/speak-phrase",
        json={"text": "Buenos días", "lang": "es"},
    )
    assert p2.status_code == 200
    assert p2.json()["cached"] is True
    assert len(tts_inputs) == 2  # served from cache!


def test_annotate_markdown_target_spans_tables_and_dialogues():
    from app.plugins.utilities.language_guard.tagger import annotate_markdown_target_spans

    md = (
        "### Powitania\n\n"
        "| Hiszpański | Wymowa | Polski |\n"
        "|---|---|---|\n"
        "| **¡Hola!** | [ola] | Cześć! |\n"
        "| **Buenos días** | [buenos dias] | Dzień dobry |\n\n"
        "1. **Hola, ¿cómo estás?**\n"
        "Cześć, jak się masz?\n"
    )
    annotated = annotate_markdown_target_spans(md, primary_lang="pl", secondary_langs=["es"])
    # Preserves Markdown table structure & headings
    assert "### Powitania" in annotated
    assert "| **<es>¡Hola!</es>** | [ola] | Cześć! |" in annotated
    assert "| **<es>Buenos días</es>** | [buenos dias] | Dzień dobry |" in annotated
    assert "1. **<es>Hola, ¿cómo estás?</es>**" in annotated
    # Never tags Polish explanation or phonetic brackets
    assert "<es>[ola]</es>" not in annotated
    assert "<es>Cześć!</es>" not in annotated
    assert "<es>Cześć, jak się masz?</es>" not in annotated


def test_annotate_markdown_target_spans_generic_across_language_pairs():
    from app.plugins.utilities.language_guard.tagger import annotate_markdown_target_spans

    # 1. English teacher for a Polish learner (primary=pl, target=en)
    en_lesson = (
        "| Angielski | Wymowa | Polski |\n"
        "|---|---|---|\n"
        "| **Good morning** | [gud morning] | Dzień dobry |\n\n"
        "Powiedz **How are you?** do znajomego.\n"
    )
    en_ann = annotate_markdown_target_spans(en_lesson, primary_lang="pl", secondary_langs=["en"])
    assert "| **<en>Good morning</en>** | [gud morning] | Dzień dobry |" in en_ann
    assert "**<en>How are you?</en>**" in en_ann
    assert "<en>Dzień dobry</en>" not in en_ann

    # 2. Polish teacher for an English learner (primary=en, target=pl) — Polish column MUST be tagged!
    pl_lesson = (
        "| Polish | Pronunciation | English |\n"
        "|---|---|---|\n"
        "| **Dzień dobry** | [jen dob-ry] | Good morning |\n"
    )
    pl_ann = annotate_markdown_target_spans(pl_lesson, primary_lang="en", secondary_langs=["pl"])
    assert "| **<pl>Dzień dobry</pl>** | [jen dob-ry] | Good morning |" in pl_ann
    assert "<pl>Good morning</pl>" not in pl_ann

    # 3. German teacher for a Polish learner (primary=pl, target=de)
    de_lesson = (
        "| Niemiecki | Przykład | Tłumaczenie |\n"
        "|---|---|---|\n"
        "| **Guten Morgen** | **Wie geht es dir?** | Jak się masz? |\n"
    )
    de_ann = annotate_markdown_target_spans(de_lesson, primary_lang="pl", secondary_langs=["de"])
    assert "| **<de>Guten Morgen</de>** | **<de>Wie geht es dir?</de>** | Jak się masz? |" in de_ann
    assert "<de>Jak się masz?</de>" not in de_ann


def test_annotate_markdown_never_mixes_polish_and_spanish_in_parenthesized_or_paired_bullets():
    from app.plugins.utilities.language_guard.tagger import annotate_markdown_target_spans

    md = (
        "- rodzaju gramatycznego i liczby (el/la, un/una, los/las)\n"
        "- podstawowych pytań (qué, quién, dónde, cuándo, cuánto, cuál)\n"
        "- rozróżnienia **tú** vs **usted** (forma nieformalna i formalna)\n"
        "- Buenos días — Dzień dobry\n"
        "- Hola, ¿cómo estás?\n"
    )
    ann = annotate_markdown_target_spans(md, primary_lang="pl", secondary_langs=["es"])
    # Polish prefixes stay completely OUTSIDE <es> tags; ONLY the Spanish inside (...) is tagged!
    assert "- rodzaju gramatycznego i liczby (<es>el/la, un/una, los/las</es>)" in ann
    assert "- podstawowych pytań (<es>qué, quién, dónde, cuándo, cuánto, cuál</es>)" in ann
    # Polish parenthetical note is NOT tagged
    assert "(forma nieformalna i formalna)" in ann
    assert "**<es>tú</es>**" in ann and "**<es>usted</es>**" in ann
    # Translation pair tags ONLY the Spanish half
    assert "- <es>Buenos días</es> — Dzień dobry" in ann
    # Pure Spanish bullet IS tagged cleanly
    assert "- <es>Hola, ¿cómo estás?</es>" in ann
