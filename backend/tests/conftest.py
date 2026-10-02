import time

import pytest
from fastapi.testclient import TestClient
from fireside_server import create_app, load_settings


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    cfg = load_settings([], home=tmp_path, overrides={"model": "test", "memory": {"prewarm": False}})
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
