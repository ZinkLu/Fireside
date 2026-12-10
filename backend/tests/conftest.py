import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient
from fireside.server.app import create_app
from fireside.bootstrap.config import load_settings
from tests.support.jev import DECISION_LANE

#: Collaboration rooms store edits after a short window so that acknowledgements stay fast; projection and
#: compaction keep their defaults, so reads rely on the flush barriers.
#: The channel judge's decision model answers offline under the test model.
_TEST_SETTINGS = {
    "model": "test",
    "llm": DECISION_LANE,
    "server": {"realtime": {"heartbeat_s": 0.2}},
    "collab": {"coalesce_s": 0.02},
}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    cfg = load_settings([], home=tmp_path, overrides=_TEST_SETTINGS)
    app = create_app(cfg)
    with TestClient(app, base_url="http://localhost") as c:
        c.container = app.state.container
        yield c


def settle(client, game_id, headers=None):
    for _ in range(500):
        detail = client.get(f"/api/v1/games/{game_id}", headers=headers or {}).json()
        if not detail["busy"]:
            return detail
        time.sleep(0.02)
    raise AssertionError("Background tasks did not finish")


class Realtime:
    """An authenticated realtime connection that retains all received messages."""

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
        """Subscribe and return the acknowledgement or error."""
        self.send(type="subscribe", sub=sub, topic={"kind": kind, "id": topic_id}, **extra)
        return self.until(lambda m: m["type"] in ("subscribed", "error") and m.get("sub") == sub)

    def events(self, name: str | None = None) -> list[dict[str, Any]]:
        return [m for m in self.seen if m["type"] == "event" and (name is None or m["event"] == name)]


def open_realtime(client: TestClient, token: str | None = None, headers: dict[str, str] | None = None):
    """Open a websocket and complete authentication."""

    @contextmanager
    def connect() -> Iterator[Realtime]:
        merged = {"host": "localhost", "origin": "http://localhost", **(headers or {})}
        with client.websocket_connect("/api/v1/ws", headers=merged) as ws:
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
    """Open an authenticated websocket against any test client."""
    return open_realtime
