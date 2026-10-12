"""设置页的文字模型目录：models.dev 资料随 /models 返回，手动更新写进 $FIRESIDE_HOME 缓存（02-llm.md §4.2）。"""

from __future__ import annotations

import httpx

CATALOG = "/api/v1/settings/model-catalog"

API = {
    "anthropic": {
        "id": "anthropic",
        "models": {
            "claude-zeta-9": {
                "id": "claude-zeta-9",
                "name": "Claude Zeta 9",
                "tool_call": True,
                "release_date": "2026-10-01",
                "modalities": {"input": ["text"], "output": ["text"]},
                "limit": {"context": 500_000, "output": 32_000},
                "cost": {"input": 1, "output": 4},
            }
        },
    }
}


def use_transport(client, handler) -> None:
    client.container.gateway.catalog._store.transport = httpx.MockTransport(handler)


def test_models_carry_models_dev_info_and_auto_flag(client):
    status = client.get(CATALOG).json()
    assert status["origin"] == "snapshot" and status["fetched_at"] and status["url"] == "https://models.dev/api.json"
    models = client.get("/api/v1/models").json()
    assert status["models"] == len(models)
    sonnet = next(m for m in models if m["id"] == "anthropic:claude-sonnet-5-5")
    assert sonnet["auto"] is True and sonnet["tier"] == "standard" and sonnet["price_in"] > 0
    assert sonnet["info"]["name"] and sonnet["info"]["release_date"] and "tools" in sonnet["capabilities"]
    assert any(m["auto"] is False and m["provider"] == "openai" for m in models)  # 其余 models.dev 模型：点名才用
    assert next(m for m in models if m["id"] == "test:default")["info"] is None


def test_refresh_updates_catalog_and_writes_cache(client, tmp_path):
    hits: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        hits.append(str(req.url))
        return httpx.Response(200, json=API)

    use_transport(client, handler)
    response = client.post(f"{CATALOG}/refresh")
    assert response.status_code == 200
    assert response.json()["origin"] == "cache" and hits == ["https://models.dev/api.json"]
    assert (tmp_path / "cache" / "models-dev.json").is_file()
    zeta = next(m for m in client.get("/api/v1/models").json() if m["id"] == "anthropic:claude-zeta-9")
    assert (zeta["price_in"], zeta["price_out"], zeta["context_window"]) == (1_000_000, 4_000_000, 500_000)
    assert client.get(CATALOG).json()["origin"] == "cache"


def test_refresh_failure_keeps_catalog(client):
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=req)

    def facts() -> list[tuple[str, int | None, int | None]]:
        return [(m["id"], m["price_in"], m["price_out"]) for m in client.get("/api/v1/models").json()]

    before = facts()
    use_transport(client, handler)
    response = client.post(f"{CATALOG}/refresh")
    assert response.status_code == 503 and response.json()["code"] == "E_PROVIDER_UNAVAILABLE"
    assert facts() == before
    assert client.get(CATALOG).json()["origin"] == "snapshot"
