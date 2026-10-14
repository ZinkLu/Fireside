"""助手流必须在模型完成之前送达，并且只在成功时原子保存整轮对话。"""

import asyncio
import json

import pytest
from fireside_agents.loop import LoopResult
from fireside_agents.loops.pydantic_ai import PydanticAiLoop
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import ValidationError
from fireside_server.routers.authoring import _ReplyStream

API = "/api/v1"


def new_session(client):
    world = client.post(f"{API}/worlds", json={"name": "流式世界"}).json()
    return client.post(f"{API}/worlds/{world['id']}/authoring/sessions", json={}).json()


def frames(text):
    return [
        (lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: ")))
        for frame in text.split("\n\n")
        if frame.startswith("event:") and (lines := frame.splitlines())
    ]


def test_streams_partial_answer_then_commits_complete_result(client, monkeypatch):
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
    response = client.post(
        f"{API}/authoring/sessions/{session['id']}/messages/stream", json={"content": "帮我检查世界", "mode": "ask"}
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = frames(response.text)
    assert [data["content"] for kind, data in events if kind == "answer"] == ["先看", "先看世界，再看人物。"]
    assert events[-1][0] == "complete"
    assert events[-1][1]["message"]["content"] == "先看世界，再看人物。"
    detail = client.get(f"{API}/authoring/sessions/{session['id']}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]


def test_stream_error_does_not_save_partial_round(client, monkeypatch):
    session = new_session(client)

    async def run(self, request, capture):
        request.on_output('{"answer":"还没有完成')
        raise ValidationError("模型回复不可用")

    monkeypatch.setattr(PydanticAiLoop, "run", run)
    response = client.post(f"{API}/authoring/sessions/{session['id']}/messages/stream", json={"content": "检查"})
    events = frames(response.text)
    assert events[-1] == ("error", {"code": "E_VALIDATION", "detail": "模型回复不可用"})
    assert not any(kind == "complete" for kind, _ in events)
    assert client.get(f"{API}/authoring/sessions/{session['id']}").json()["messages"] == []


def test_real_offline_provider_uses_stream_and_records_one_usage(client):
    session = new_session(client)
    response = client.post(
        f"{API}/authoring/sessions/{session['id']}/messages/stream", json={"content": "介绍这个世界", "mode": "ask"}
    )
    events = frames(response.text)
    assert events[-1][0] == "complete", events
    answers = [data["content"] for kind, data in events if kind == "answer"]
    assert len(answers) > 1
    assert answers[-1] == events[-1][1]["message"]["content"]
    usage = client.get(f"{API}/usage", params={"world": session["world_id"]}).json()
    assert len(usage["records"]) == 1
    record = usage["records"][0]
    assert record["purpose"] == "authoring_chat" and record["outcome"] == "ok"
    assert record["tokens_in"] > 0 and record["tokens_out"] > 0


def test_stream_rejects_unknown_session_before_sse_headers(client):
    response = client.post(f"{API}/authoring/sessions/asn_missing/messages/stream", json={"content": "你好"})
    assert response.status_code == 404


def test_partial_json_preserves_escapes_and_ignores_nonanswer_material():
    stream = _ReplyStream()
    stream.output('{"thinking":"不应显示"}')
    stream.output('{"tool":"read_wiki","arguments":{"answer":"不应显示"}}')
    stream.output('{"answer":"引号：\\"你好\\"\\n第二行')
    stream.output('{"answer":"引号：\\"你好\\"\\n第二行","operations":[{"action":')
    assert stream.queue.qsize() == 1
    assert frames(stream.queue.get_nowait()) == [("answer", {"content": '引号："你好"\n第二行'})]


@pytest.mark.parametrize("disconnect", [False, True])
def test_sse_reaches_transport_before_model_completion_and_cancels(client, monkeypatch, disconnect):
    """直接驱动 ASGI，避免 TestClient/httpx 为测试缓冲整个 StreamingResponse。"""
    session = new_session(client)
    observed = []

    async def scenario():
        answer_sent = asyncio.Event()
        cancelled = asyncio.Event()
        input_sent = False

        async def run(self, request, capture):
            request.on_output('{"answer":"第一段')
            try:
                await asyncio.wait_for(answer_sent.wait(), timeout=2)
                if disconnect:
                    await asyncio.Event().wait()
                observed.append("model_finished")
                return LoopResult(
                    output=request.output_type(answer="第一段，第二段。"), requests=1, usage=None, messages_json=None
                )
            except asyncio.CancelledError:
                cancelled.set()
                raise

        monkeypatch.setattr(PydanticAiLoop, "run", run)
        body = json.dumps({"content": "测试增量", "mode": "ask"}).encode()

        async def receive():
            nonlocal input_sent
            if not input_sent:
                input_sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            if disconnect:
                await answer_sent.wait()
                return {"type": "http.disconnect"}
            await asyncio.Event().wait()

        async def send(message):
            if message["type"] == "http.response.body" and b"event: answer" in message.get("body", b""):
                assert "model_finished" not in observed
                observed.append("answer_sent")
                answer_sent.set()

        await asyncio.wait_for(
            client.app(
                {
                    "type": "http",
                    "asgi": {"version": "3.0", "spec_version": "2.0"},
                    "http_version": "1.1",
                    "method": "POST",
                    "scheme": "http",
                    "path": f"{API}/authoring/sessions/{session['id']}/messages/stream",
                    "raw_path": b"/",
                    "query_string": b"",
                    "headers": [(b"content-type", b"application/json")],
                    "client": ("testclient", 123),
                    "server": ("testserver", 80),
                    "state": {},
                },
                receive,
                send,
            ),
            timeout=5,
        )
        if disconnect:
            await asyncio.wait_for(cancelled.wait(), timeout=2)

    client.portal.call(scenario)
    assert observed == (["answer_sent"] if disconnect else ["answer_sent", "model_finished"])
    detail = client.get(f"{API}/authoring/sessions/{session['id']}").json()
    assert len(detail["messages"]) == (0 if disconnect else 2)
