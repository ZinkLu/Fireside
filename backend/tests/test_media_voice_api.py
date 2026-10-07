"""Real HTTP dry-run and queued speech jobs use exact input length and purpose capability; MockTransport only."""

from __future__ import annotations

import json
import time

import httpx
import pytest
from fireside_mediagen.routing import MediaRoutingPolicy
from fireside_mediagen.purposes import MediaPurpose

API = "/api/v1"
MODEL = "openrouter:hexgrad/kokoro-82m"
TEXT = " 你好，灰港。🙂 "
MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00"


def _configure(client, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    c = client.container
    c.secrets.set("openrouter", "test-only-http-voice-key")
    gw = c.media_gateway
    client.portal.call(gw.adapters.aclose)
    gw.catalog.invalidate("openrouter")
    gw.router.policy = MediaRoutingPolicy(purpose_model={MediaPurpose.voice: MODEL}, prefer_local=False)
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, content=MP3)

    gw.adapters.transport = httpx.MockTransport(handler)
    return requests


def test_voice_http_quote_and_saved_job_use_body_text_and_skip_image_style(client, monkeypatch):
    requests = _configure(client, monkeypatch)
    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    world_id = sample["world_id"]
    style = client.post(
        f"{API}/worlds/{world_id}/style-presets",
        json={
            "name": "默认图片画风",
            "model": "test:image",
            "negative": "文字",
            "options": {"size": "512x512"},
            "is_default": True,
        },
    )
    assert style.status_code == 201, style.text
    path = f"{API}/worlds/{world_id}/media/generations"
    payload = {"purpose": "voice", "prompt": {"text": TEXT}}
    response = client.post(path, json={**payload, "dry_run": True})
    assert response.status_code == 200, response.text
    quote = response.json()
    assert quote["lines"][0]["units"] == len(TEXT) and quote["total_usd_micros"] == 4 * len(TEXT)
    assert not quote["cost_unknown"] and requests == []
    response = client.post(path, json=payload)
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["quote"] == quote and job["style_preset_id"] is None
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        done = client.get(f"{API}/media/generations/{job['id']}").json()
        if done["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.01)
    assert done["status"] == "succeeded", done
    assert done["usage"]["units"] == len(TEXT) and done["usage"]["cost_usd_micros"] == 4 * len(TEXT)
    assert len(requests) == 1 and json.loads(requests[0].content)["input"] == TEXT


@pytest.mark.parametrize("purpose", ["sfx", "bgm"])
@pytest.mark.parametrize("dry_run", [True, False])
def test_tts_selected_for_other_audio_purpose_is_rejected_before_http(client, monkeypatch, purpose, dry_run):
    requests = _configure(client, monkeypatch)
    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    response = client.post(
        f"{API}/worlds/{sample['world_id']}/media/generations",
        json={
            "purpose": purpose,
            "prompt": {"text": "测试声音"},
            "model": MODEL,
            "dry_run": dry_run,
        },
    )
    assert response.status_code == 400, response.text
    assert response.json()["details"]["reason"] == "capability_mismatch" and requests == []
