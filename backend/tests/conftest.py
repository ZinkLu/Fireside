import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient
from fireside_server import create_app, load_settings

# 实时连接空闲时每 0.2 秒一次心跳：读消息的循环借此按时检查超时，不会卡死。
_TEST_SETTINGS = {"model": "test", "memory": {"prewarm": False}, "server": {"realtime": {"heartbeat_s": 0.2}}}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    cfg = load_settings([], home=tmp_path, overrides=_TEST_SETTINGS)
    app = create_app(cfg)
    with TestClient(app) as c:
        c.container = app.state.container
        yield c


def wait_run(client, run_id, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/v1/runs/{run_id}").json()
        if r["status"] in ("succeeded", "failed", "cancelled", "awaiting_human"):
            return r
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} did not finish: {r}")


@pytest.fixture()
def run_waiter(client):
    return lambda run_id, timeout=30.0: wait_run(client, run_id, timeout)


class Realtime:
    """测试用的实时连接（/api/v1/ws）：已认证；``until`` 读到满足条件的消息为止，读过的都留在 ``seen``。"""

    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.seen: list[dict[str, Any]] = []

    def send(self, **message: Any) -> None:
        self.ws.send_json(message)

    def until(self, predicate: Callable[[dict[str, Any]], bool], timeout: float = 15.0) -> dict[str, Any]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            message = self.ws.receive_json()
            self.seen.append(message)
            if predicate(message):
                return message
        raise AssertionError(f"no matching message within {timeout}s; last: {self.seen[-5:]}")

    def subscribe(self, kind: str, topic_id: str, sub: str = "s1", **extra: Any) -> dict[str, Any]:
        """订阅并返回确认（``subscribed``）或错误。"""
        self.send(type="subscribe", sub=sub, topic={"kind": kind, "id": topic_id}, **extra)
        return self.until(lambda m: m["type"] in ("subscribed", "error") and m.get("sub") == sub)

    def events(self, name: str | None = None) -> list[dict[str, Any]]:
        return [m for m in self.seen if m["type"] == "event" and (name is None or m["event"] == name)]


def open_realtime(client: TestClient, token: str | None = None, headers: dict[str, str] | None = None):
    """``with open_realtime(client) as rt:`` —— 连上、认证、等到 ready。"""

    @contextmanager
    def connect() -> Iterator[Realtime]:
        with client.websocket_connect("/api/v1/ws", headers=headers or {}) as ws:
            ws.send_json({"type": "auth", "token": token})
            rt = Realtime(ws)
            ready = rt.until(lambda m: m["type"] in ("ready", "error"))
            assert ready["type"] == "ready", ready
            yield rt

    return connect()


@pytest.fixture()
def realtime(client):
    return lambda token=None, headers=None: open_realtime(client, token, headers)


@pytest.fixture()
def connect_realtime():
    """连到任意 TestClient（例如另配了口令的服务）：``connect_realtime(client, token=…)``。"""
    return open_realtime
