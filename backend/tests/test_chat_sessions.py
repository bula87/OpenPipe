"""Tests for persistent cross-device Chat Sessions & Messages API."""
from __future__ import annotations


def test_chat_sessions_crud_turn_persistence_progression_enrichment_and_cleanup(client):
    # Create a pipeline to associate with the session
    pipe = client.post(
        "/api/v1/pipelines/from-template",
        json={"template_id": "spanish_teacher", "name": "Sofia Sync", "model_slug": "sofia-sync"},
    ).json()

    # 1. Create a saved chat session (as if started on laptop)
    sess = client.post(
        "/api/v1/chat-sessions",
        json={"model_slug": "sofia-sync", "pipeline_id": pipe["id"]},
    ).json()
    assert sess["title"] == "New Chat"
    assert sess["message_count"] == 0
    sid = sess["id"]

    # 2. Save Turn 1 -> auto-titles session from first user message & stores exam_result metadata
    turn1 = client.post(
        f"/api/v1/chat-sessions/{sid}/turns",
        json={
            "user_content": "Hola Sofia, let's practice Spanish greetings!",
            "assistant_content": "¡Hola! Welcome to Step 1.",
            "run_id": "run-123",
            "metadata_json": {"exam_result": {"score": 90, "verdict": "promote"}},
        },
    )
    assert turn1.status_code == 201
    assert turn1.json()["session"]["title"].startswith("Hola Sofia")
    assert turn1.json()["session"]["message_count"] == 2

    # 3. Seed progression state for the same session_id -> verify session list enriches with stage & readiness
    client.put(
        "/api/v1/progression",
        params={"pipeline_id": pipe["id"], "session_key": sid},
        json={"current_stage_id": "A2", "readiness_score": 65, "phase": "active"},
    )

    listed = client.get("/api/v1/chat-sessions").json()
    found = next(s for s in listed if s["id"] == sid)
    assert found["progression_stage"] == "A2"
    assert found["progression_readiness"] == 65
    assert found["progression_phase"] == "active"

    # 4. Simulate opening on mobile device: GET /{sid} restores full messages + metadata
    detail = client.get(f"/api/v1/chat-sessions/{sid}").json()
    assert len(detail["messages"]) == 2
    assert detail["messages"][0]["role"] == "user"
    assert detail["messages"][1]["metadata_json"]["exam_result"]["score"] == 90

    # 5. Rename & pin
    patched = client.patch(
        f"/api/v1/chat-sessions/{sid}",
        json={"title": "My Spanish Journey", "pinned": True},
    ).json()
    assert patched["title"] == "My Spanish Journey"
    assert patched["pinned"] is True

    # 6. Clear resets messages & progression cleanly
    clr = client.post(f"/api/v1/chat-sessions/{sid}/clear")
    assert clr.status_code == 200
    detail_after_clear = client.get(f"/api/v1/chat-sessions/{sid}").json()
    assert detail_after_clear["messages"] == []
    prog_after_clear = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sid}).json()
    assert prog_after_clear["state"] is None

    # 7. Delete removes session permanently
    del_res = client.delete(f"/api/v1/chat-sessions/{sid}")
    assert del_res.status_code == 204
    assert client.get(f"/api/v1/chat-sessions/{sid}").status_code == 404
