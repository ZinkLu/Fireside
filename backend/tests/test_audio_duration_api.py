"""Generated audio metadata survives HTTP/SQLite round trips without changing billing or bytes."""

from __future__ import annotations

import json
import time

import httpx
import pytest
from fireside_mediagen.purposes import MediaPurpose
from fireside_mediagen.routing import MediaRoutingPolicy

API = "/api/v1"
MODEL = "openrouter:hexgrad/kokoro-82m"
TEXT = " 你好，灰港。🙂 "
# Ten complete MPEG-1 Layer III frames: 128 kbps, 44.1 kHz, 1152 samples/frame.
# This structural fixture exercises metadata parsing; it does not test decoded sound quality.
MP3 = (bytes.fromhex("fffb9000") + bytes(413)) * 10
DURATION_MS = 10 * 1152 * 1000 // 44100


def _configure(client, monkeypatch, *, receipt):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    c = client.container
    c.secrets.set("openrouter", "test-only-http-duration-key")
    gateway = c.media_gateway
    client.portal.call(gateway.adapters.aclose)
    gateway.catalog.invalidate("openrouter")
    gateway.router.policy = MediaRoutingPolicy(purpose_model={MediaPurpose.voice: MODEL}, prefer_local=False)
    requests = []

    def handler(request):
        requests.append(request)
        if request.method == "POST" and request.url.path == "/api/v1/audio/speech":
            headers = {"Content-Type": "audio/mpeg"}
            if receipt:
                headers["X-Generation-Id"] = "gen_duration_test"
            return httpx.Response(200, content=MP3, headers=headers)
        assert receipt and request.method == "GET" and request.url.path == "/api/v1/generation"
        assert request.url.params["id"] == "gen_duration_test"
        return httpx.Response(200, json={"data": {"id": "gen_duration_test", "total_cost": "0.000013"}})

    gateway.adapters.transport = httpx.MockTransport(handler)
    return requests


def _wait_generation(client, job_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        response = client.get(f"{API}/media/generations/{job_id}")
        assert response.status_code == 200, response.text
        job = response.json()
        if job["status"] in ("succeeded", "failed", "cancelled"):
            return job
        time.sleep(0.01)
    pytest.fail(f"generation did not finish: {job}")


@pytest.mark.parametrize("receipt", [False, True], ids=["catalog-cost", "receipt-cost"])
@pytest.mark.parametrize("probe_result", ["measured", "unavailable", "failed"])
def test_generated_audio_duration_and_probe_failure_preserve_asset_and_charge(
    client, monkeypatch, receipt, probe_result
):
    requests = _configure(client, monkeypatch, receipt=receipt)
    probe_calls = []
    if probe_result != "measured":

        def probe(data):
            probe_calls.append(data)
            if probe_result == "failed":
                raise ValueError("test-only duration parser failure")
            return "audio/mpeg", None

        monkeypatch.setattr(client.container.audio_probe, "probe", probe)

    sample = client.post(f"{API}/samples/gray-harbor/install")
    assert sample.status_code == 201, sample.text
    world_id = sample.json()["world_id"]
    path = f"{API}/worlds/{world_id}/media/generations"
    payload = {"purpose": "voice", "prompt": {"text": TEXT}}
    quoted = client.post(path, json={**payload, "dry_run": True})
    assert quoted.status_code == 200, quoted.text
    quote = quoted.json()
    assert quote["lines"][0]["units"] == len(TEXT)
    assert quote["total_usd_micros"] == 4 * len(TEXT)
    assert not quote["cost_unknown"] and requests == []

    created = client.post(path, json=payload)
    assert created.status_code == 202, created.text
    assert created.json()["quote"] == quote
    job = _wait_generation(client, created.json()["id"])
    assert job["status"] == "succeeded", job
    assert len(job["output_asset_ids"]) == 1
    cost = 13 if receipt else 4 * len(TEXT)
    assert job["usage"]["units"] == len(TEXT)
    assert job["usage"]["cost_usd_micros"] == cost
    if probe_result != "measured":
        assert probe_calls == [MP3]

    asset_id = job["output_asset_ids"][0]
    fetched = client.get(f"{API}/media/{asset_id}")
    assert fetched.status_code == 200, fetched.text
    asset = fetched.json()
    assert asset["duration_ms"] == (DURATION_MS if probe_result == "measured" else None)
    assert asset["kind"] == "audio" and asset["mime"] == "audio/mpeg"
    assert asset["size_bytes"] == len(MP3)
    assert asset["provenance"]["generation_id"] == job["id"]
    listed = client.get(f"{API}/worlds/{world_id}/media", params={"kind": "audio"})
    assert listed.status_code == 200, listed.text
    assert next(item for item in listed.json()["items"] if item["id"] == asset_id) == asset
    content = client.get(asset["content_url"])
    assert content.status_code == 200, content.text
    assert content.content == MP3 and content.headers["content-type"] == "audio/mpeg"

    # A fresh request reads the shared SQLite ledger, including charges when probing fails.
    usage = client.get(f"{API}/usage", params={"job": job["id"], "modality": "audio"})
    assert usage.status_code == 200, usage.text
    ledger = usage.json()
    assert ledger["calls"] == 1 and ledger["cost_usd_micros"] == cost
    assert len(ledger["records"]) == 1
    record = ledger["records"][0]
    assert record["outcome"] == "ok" and record["unit_kind"] == "character"
    assert record["units"] == len(TEXT) and record["cost_usd_micros"] == cost
    assert not record["cost_unknown"]
    assert record["model"] == MODEL and record["job_id"] == job["id"]
    expected_requests = [("POST", "/api/v1/audio/speech")]
    if receipt:
        expected_requests.append(("GET", "/api/v1/generation"))
    assert [(request.method, request.url.path) for request in requests] == expected_requests
    assert json.loads(requests[0].content)["input"] == TEXT
