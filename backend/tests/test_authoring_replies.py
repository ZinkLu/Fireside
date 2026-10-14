"""创作助手回复经实时连接发起、在后台生成：进度先于模型完成送达；只在成功时原子保存整轮对话；
断开连接不打断回复；断线或刷新后靠快照与重读恢复（30-contracts/02-realtime.md §创作助手回复）。"""

import asyncio
import threading
import time

from fireside_agents.loop import LoopResult
from fireside_agents.loops.pydantic_ai import PydanticAiLoop
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import ValidationError
from fireside_server.authoring_replies import ReplyStream

API = "/api/v1"


def new_session(client):
    world = client.post(f"{API}/worlds", json={"name": "流式世界"}).json()
    return client.post(f"{API}/worlds/{world['id']}/authoring/sessions", json={}).json()


def send(rt, session_id, reply_id="reply-0001", content="帮我检查世界", **message):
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
        request.on_output('{"answer":"先看')
        request.on_output('{"answer":"先看世界，再看人物。","operations":[')
        return LoopResult(
            output=request.output_type(answer="先看世界，再看人物。"),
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
    assert [p["content"] for name, p in frames if name == "reply.answer"] == ["先看", "先看世界，再看人物。"]
    assert frames[-1][0] == "reply.complete"
    assert frames[-1][1]["message"]["content"] == "先看世界，再看人物。"
    # 累计正文不进续传缓冲（没有 id）；状态与结果进（有 id）
    assert all("id" not in m for m in rt.events("reply.answer"))
    assert all("id" in m for m in rt.events("reply.complete"))
    current = detail(client, session["id"])
    assert [m["role"] for m in current["messages"]] == ["user", "assistant"]
    assert current["latest_reply"]["status"] == "succeeded"


def test_reply_error_does_not_save_partial_round(client, realtime, monkeypatch):
    session = new_session(client)

    async def run(self, request, capture):
        request.on_output('{"answer":"还没有完成')
        raise ValidationError("模型回复不可用")

    monkeypatch.setattr(PydanticAiLoop, "run", run)
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        send(rt, session["id"], content="检查")
        rt.until(finished("reply-0001"))
    frames = reply_frames(rt, "reply-0001")
    assert frames[-1] == ("reply.error", {"code": "E_VALIDATION", "detail": "模型回复不可用"})
    assert not any(name == "reply.complete" for name, _ in frames)
    current = detail(client, session["id"])
    assert current["messages"] == []
    assert current["latest_reply"]["status"] == "failed"
    assert current["latest_reply"]["error"]["code"] == "E_VALIDATION"


def test_real_offline_provider_streams_and_records_one_usage(client, realtime):
    session = new_session(client)
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        send(rt, session["id"], content="介绍这个世界", mode="ask")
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
        # 连接保持：之后的消息照常处理
        assert rt.subscribe("authoring", new_session(client)["id"], sub="b")["type"] == "subscribed"


def test_partial_json_preserves_escapes_and_ignores_nonanswer_material():
    emitted = []
    stream = ReplyStream(lambda name, payload, durable: emitted.append((name, payload, durable)))
    stream.output('{"thinking":"不应显示"}')
    stream.output('{"tool":"read_wiki","arguments":{"answer":"不应显示"}}')
    stream.output('{"answer":"引号：\\"你好\\"\\n第二行')
    stream.output('{"answer":"引号：\\"你好\\"\\n第二行","operations":[{"action":')
    assert emitted == [("reply.answer", {"content": '引号："你好"\n第二行'}, False)]


def _held_model(monkeypatch, release: threading.Event, calls: list[str]):
    """第一段正文先出，然后等测试放行才完成。"""

    async def run(self, request, capture):
        calls.append("run")
        request.on_output('{"answer":"第一段')
        await asyncio.to_thread(release.wait, 10)
        return LoopResult(
            output=request.output_type(answer="第一段，第二段。"), requests=1, usage=None, messages_json=None
        )

    monkeypatch.setattr(PydanticAiLoop, "run", run)


def test_disconnect_does_not_cancel_reply_and_reconnect_gets_snapshot(client, realtime, monkeypatch):
    session = new_session(client)
    release, calls = threading.Event(), []
    _held_model(monkeypatch, release, calls)
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        send(rt, session["id"], content="测试断线")
        rt.until(lambda m: m["type"] == "event" and m["event"] == "reply.answer")
    # 断开后回复仍在生成；重读能看到累计正文
    running = detail(client, session["id"])["latest_reply"]
    assert running["status"] == "running" and running["answer"] == "第一段" and running["content"] == "测试断线"
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        snapshot = rt.until(lambda m: m["type"] == "event" and m["event"] == "reply.snapshot")
        assert "id" not in snapshot
        assert snapshot["data"]["payload"]["status"] == "running"
        assert snapshot["data"]["payload"]["answer"] == "第一段"
        release.set()
        complete = rt.until(finished("reply-0001"))
    assert complete["event"] == "reply.complete"
    assert complete["data"]["payload"]["message"]["content"] == "第一段，第二段。"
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
    # 之后再订阅：快照里有完整结果，客户端不必另查
    with realtime() as rt:
        rt.subscribe("authoring", session["id"])
        snapshot = rt.until(lambda m: m["type"] == "event" and m["event"] == "reply.snapshot")
    assert snapshot["data"]["payload"]["result"]["message"]["content"] == "第一段，第二段。"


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
        request.on_output('{"answer":"写到一半')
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
    assert stopped["data"]["payload"] == {"code": "E_CANCELLED", "detail": "已停止生成"}
    current = detail(client, session["id"])
    assert current["messages"] == []
    assert current["latest_reply"]["status"] == "cancelled"
