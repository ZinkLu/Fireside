"""Stream authoring replies, atomically save completed exchanges and recover on reconnect."""

import asyncio
import threading
import time

import pytest

from fireside_agents.loop import LoopResult
from fireside_agents.loops.pydantic_ai import PydanticAiLoop
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import ValidationError
from fireside_server.authoring_replies import ReplyStream

API = "/api/v1"


pytestmark = pytest.mark.usefixtures("authoring_strategy")


def new_session(client):
    world = client.post(f"{API}/worlds", json={"name": "Streaming world"}).json()
    return client.post(f"{API}/worlds/{world['id']}/authoring/sessions", json={}).json()


def send(rt, session_id, reply_id="reply-0001", content="Review the setting.", **message):
    rt.send(
        type="authoring.send",
        reply_id=reply_id,
        session_id=session_id,
        message={"content": content, **message},
    )
    return rt.until(lambda m: m["type"] in ("accepted", "error") and m.get("reply_id") == reply_id)


def finished(reply_id):
    return lambda m: (
        m["type"] == "event" and m["event"] in ("reply.complete", "reply.error") and m["data"]["reply_id"] == reply_id
    )


def reply_frames(rt, reply_id):
    return [(m["event"], m["data"]["payload"]) for m in rt.events() if m["data"].get("reply_id") == reply_id]


def detail(client, session_id):
    return client.get(f"{API}/authoring/sessions/{session_id}").json()


def wait_detail(client, session_id, predicate, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        current = detail(client, session_id)
        if predicate(current):
            return current
        time.sleep(0.05)
    raise AssertionError(f"session never matched: {current}")


def test_streams_partial_answer_then_commits_complete_result(client, realtime, monkeypatch):
    session = new_session(client)

    async def run(self, request, capture):
        assert not write_transaction.get()
        request.on_output('{"answer":"First')
        request.on_output('{"answer":"First the setting, then the characters.","operations":[')
        return LoopResult(
            output=request.output_type(answer="First the setting, then the characters."),
            requests=1,
            usage=None,
            messages_json=None,
        )

    monkeypatch.setattr(PydanticAiLoop, "run", run)
    with realtime() as rt:
        assert rt.subscribe("authoring", session["id"])["type"] == "subscribed"
        accepted = send(rt, session["id"], mode="ask")
        assert accepted["type"] == "accepted" and accepted["reply"]["status"] == "running"
        rt.until(finished("reply-0001"))
    frames = reply_frames(rt, "reply-0001")
    assert [p["content"] for name, p in frames if name == "reply.answer"] == [
        "First",
        "First the setting, then the characters.",
    ]
    assert frames[-1][0] == "reply.complete"
    assert frames[-1][1]["message"]["content"] == "First the setting, then the characters."
    assert all("id" not in m for m in rt.events("reply.answer"))
    assert all("id" in m for m in rt.events("reply.complete"))
    current = detail(client, session["id"])
    assert [m["role"] for m in current["messages"]] == ["user", "assistant"]
    assert current["latest_reply"]["status"] == "succeeded"


def test_reply_error_does_not_save_partial_round(client, realtime, monkeypatch):
    session = new_session(client)

    async def run(self, request, capture):
        request.on_output('{"answer":"Still writing')
        raise ValidationError("Model reply unavailable")

    monkeypatch.setattr(PydanticAiLoop, "run", run)
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        send(rt, session["id"], content="Review")
        rt.until(finished("reply-0001"))
    frames = reply_frames(rt, "reply-0001")
    assert frames[-1] == ("reply.error", {"code": "E_VALIDATION", "detail": "Model reply unavailable"})
    assert not any(name == "reply.complete" for name, _ in frames)
    current = detail(client, session["id"])
    assert current["messages"] == []
    assert current["latest_reply"]["status"] == "failed"
    assert current["latest_reply"]["error"]["code"] == "E_VALIDATION"


def test_real_offline_provider_streams_and_records_one_usage(client, realtime):
    session = new_session(client)
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        send(rt, session["id"], content="Describe this world.", mode="ask")
        rt.until(finished("reply-0001"))
    frames = reply_frames(rt, "reply-0001")
    assert frames[-1][0] == "reply.complete", frames
    answers = [p["content"] for name, p in frames if name == "reply.answer"]
    assert len(answers) > 1
    assert answers[-1] == frames[-1][1]["message"]["content"]
    usage = client.get(f"{API}/usage", params={"world": session["world_id"]}).json()
    assert len(usage["records"]) == 1
    record = usage["records"][0]
    assert record["purpose"] == "authoring_chat" and record["outcome"] == "ok"
    assert record["tokens_in"] > 0 and record["tokens_out"] > 0


def test_unknown_session_is_rejected_on_the_message(client, realtime):
    with realtime() as rt:
        refused = send(rt, "aus_missing")
        assert refused["type"] == "error" and refused["code"] == "E_NOT_FOUND"
        assert rt.subscribe("authoring", "aus_missing", sub="a")["code"] == "E_NOT_FOUND"
        assert rt.subscribe("authoring", new_session(client)["id"], sub="b")["type"] == "subscribed"


def test_partial_json_preserves_escapes_and_ignores_nonanswer_material():
    emitted = []
    stream = ReplyStream(lambda name, payload, durable: emitted.append((name, payload, durable)))
    stream.output('{"thinking":"Hidden material"}')
    stream.output('{"tool":"read_wiki","arguments":{"answer":"Hidden material"}}')
    stream.output('{"answer":"Quote: \\"Hello\\"\\nSecond line')
    stream.output('{"answer":"Quote: \\"Hello\\"\\nSecond line","operations":[{"action":')
    assert emitted == [("reply.answer", {"content": 'Quote: "Hello"\nSecond line'}, False)]


def _held_model(monkeypatch, release: threading.Event, calls: list[str]):
    """Emit an initial fragment, then wait for permission to complete."""

    async def run(self, request, capture):
        calls.append("run")
        request.on_output('{"answer":"First part')
        await asyncio.to_thread(release.wait, 10)
        return LoopResult(
            output=request.output_type(answer="First part, second part."), requests=1, usage=None, messages_json=None
        )

    monkeypatch.setattr(PydanticAiLoop, "run", run)


def test_disconnect_does_not_cancel_reply_and_reconnect_gets_snapshot(client, realtime, monkeypatch):
    session = new_session(client)
    release, calls = threading.Event(), []
    _held_model(monkeypatch, release, calls)
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        send(rt, session["id"], content="Simulate a disconnect.")
        rt.until(lambda m: m["type"] == "event" and m["event"] == "reply.answer")
    running = detail(client, session["id"])["latest_reply"]
    assert (
        running["status"] == "running"
        and running["answer"] == "First part"
        and running["content"] == "Simulate a disconnect."
    )
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        snapshot = rt.until(lambda m: m["type"] == "event" and m["event"] == "reply.snapshot")
        assert "id" not in snapshot
        assert snapshot["data"]["payload"]["status"] == "running"
        assert snapshot["data"]["payload"]["answer"] == "First part"
        release.set()
        complete = rt.until(finished("reply-0001"))
    assert complete["event"] == "reply.complete"
    assert complete["data"]["payload"]["message"]["content"] == "First part, second part."
    assert [m["role"] for m in detail(client, session["id"])["messages"]] == ["user", "assistant"]
    assert calls == ["run"]


def test_reply_finishes_while_nobody_is_connected(client, realtime, monkeypatch):
    session = new_session(client)
    release, calls = threading.Event(), []
    _held_model(monkeypatch, release, calls)
    with realtime() as rt:
        send(rt, session["id"])
    release.set()
    saved = wait_detail(client, session["id"], lambda d: len(d["messages"]) == 2)
    assert saved["latest_reply"]["status"] == "succeeded"
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        snapshot = rt.until(lambda m: m["type"] == "event" and m["event"] == "reply.snapshot")
    assert snapshot["data"]["payload"]["result"]["message"]["content"] == "First part, second part."


def test_resent_reply_id_is_acknowledged_without_generating_again(client, realtime, monkeypatch):
    session = new_session(client)
    release, calls = threading.Event(), []
    _held_model(monkeypatch, release, calls)
    with realtime() as rt:
        first = send(rt, session["id"])
        again = send(rt, session["id"])
        assert first["type"] == again["type"] == "accepted"
        other = send(rt, session["id"], reply_id="reply-0002")
        assert other["type"] == "error" and other["code"] == "E_AUTHORING_CONFLICT"
        release.set()
    wait_detail(client, session["id"], lambda d: len(d["messages"]) == 2)
    with realtime() as rt:
        assert send(rt, session["id"])["reply"]["status"] == "succeeded"
    assert calls == ["run"]
    assert len(detail(client, session["id"])["messages"]) == 2


def test_cancel_stops_reply_and_saves_nothing(client, realtime, monkeypatch):
    session = new_session(client)
    cancelled = threading.Event()

    async def run(self, request, capture):
        request.on_output('{"answer":"Halfway')
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    monkeypatch.setattr(PydanticAiLoop, "run", run)
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        send(rt, session["id"])
        rt.until(lambda m: m["type"] == "event" and m["event"] == "reply.answer")
        rt.send(type="authoring.cancel", reply_id="reply-0001")
        stopped = rt.until(finished("reply-0001"))
    assert cancelled.wait(5)
    assert stopped["data"]["payload"] == {"code": "E_CANCELLED", "detail": "Generation stopped"}
    current = detail(client, session["id"])
    assert current["messages"] == []
    assert current["latest_reply"]["status"] == "cancelled"


def test_cancel_before_the_background_task_runs_still_ends_the_reply(client):
    from fireside_server.authoring_replies import AuthoringMessageIn

    session = new_session(client)
    c = client.container

    async def start_and_cancel():
        c.replies.start(c, "reply-early", session["id"], AuthoringMessageIn(content="Review the setting."))
        assert c.replies.cancel("reply-early")
        await asyncio.sleep(0.05)

    client.portal.call(start_and_cancel)
    current = wait_detail(
        client, session["id"], lambda d: (d.get("latest_reply") or {}).get("status") == "cancelled", timeout=3.0
    )
    assert current["latest_reply"]["error"]["code"] == "E_CANCELLED"
    assert current["messages"] == []


def test_reply_status_frames_carry_codes_and_document_args_with_message_compat(client, realtime, authoring_strategy):
    world = client.post(f"{API}/worlds", json={"name": "Status world"}).json()
    doc = client.post(
        f"{API}/worlds/{world['id']}/entities",
        json={"name": "Sage", "doc_type": "text"},
    ).json()
    session = client.post(f"{API}/worlds/{world['id']}/authoring/sessions", json={}).json()
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        send(rt, session["id"], content="Expand Sage.", mode="edit", entity_id=doc["id"])
        rt.until(finished("reply-0001"))
    statuses = [payload for name, payload in reply_frames(rt, "reply-0001") if name == "reply.status"]
    assert statuses
    assert all(isinstance(p.get("message"), str) and p["message"] for p in statuses)
    codes = [p.get("code") for p in statuses]
    assert "reading_workspace" in codes and "generating_reply" in codes and "saving_reply" in codes
    if authoring_strategy == "progressive":
        assert any(p.get("code") == "reading_document" and p.get("args") == {"name": "Sage"} for p in statuses)
        assert any(p.get("code") == "editing_document" and p.get("args") == {"name": "Sage"} for p in statuses)


def test_reconnect_snapshot_and_session_detail_preserve_status_code_and_doc_args(client, realtime, monkeypatch):
    from fireside_agents.tool_host import ToolHost

    client.container.config.authoring.context_strategy = "progressive"
    world = client.post(f"{API}/worlds", json={"name": "Reconnect status world"}).json()
    doc = client.post(
        f"{API}/worlds/{world['id']}/entities",
        json={"name": "Sage", "doc_type": "text"},
    ).json()
    session = client.post(f"{API}/worlds/{world['id']}/authoring/sessions", json={}).json()
    release = threading.Event()

    async def held_edit_run(self, request, capture):
        host = ToolHost.for_request(request)
        await host.call("read_document", {"doc": doc["id"]})
        await host.call("insert_text", {"doc": doc["id"], "text": "New lore.", "position": "end"})
        await asyncio.to_thread(release.wait, 10)
        return LoopResult(
            output=request.output_type(answer="Edited Sage."),
            requests=1,
            usage=None,
            messages_json=None,
        )

    monkeypatch.setattr(PydanticAiLoop, "run", held_edit_run)
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        send(rt, session["id"], content="Edit Sage.", mode="edit", entity_id=doc["id"])
        rt.until(
            lambda m: (
                m["type"] == "event"
                and m["event"] == "reply.status"
                and m["data"]["payload"].get("code") == "editing_document"
                and m["data"]["payload"].get("args") == {"name": "Sage"}
            )
        )

    # HTTP session detail preserves status_code and status_args after disconnect.
    running = detail(client, session["id"])["latest_reply"]
    assert running["status"] == "running"
    assert running["status_message"] == "Editing document"
    assert running["status_code"] == "editing_document"
    assert running["status_args"] == {"name": "Sage"}

    # WebSocket reconnect snapshot also preserves status_code and status_args.
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        snapshot = rt.until(lambda m: m["type"] == "event" and m["event"] == "reply.snapshot")
        snap_payload = snapshot["data"]["payload"]
        assert snap_payload["status"] == "running"
        assert snap_payload["status_message"] == "Editing document"
        assert snap_payload["status_code"] == "editing_document"
        assert snap_payload["status_args"] == {"name": "Sage"}
        release.set()
        complete = rt.until(finished("reply-0001"))
    assert complete["event"] == "reply.complete"
    # Final status ("saving_reply") clears stale document args.
    after = detail(client, session["id"])["latest_reply"]
    assert after["status"] == "succeeded"
    assert after["status_code"] == "saving_reply"
    assert after["status_args"] is None
