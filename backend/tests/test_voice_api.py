"""声线与稿纸配音的 HTTP 验收（19-media.md §4.9）：声线增改、报价与排队、后台逐条配音、角色视图按受众裁决、自动配音。

全程离线：FIRESIDE_MODEL=test → 配音走 ``test:speech``（WAV）。
"""

import time

API = "/api/v1"


def _install(client):
    return client.post(f"{API}/samples/gray-harbor/install").json()


def _seats(client, channel_id):
    return [s for s in client.get(f"{API}/channels/{channel_id}/seats").json() if s["role"] == "character"]


def _events(client, sample, **params):
    screen = client.get(
        f"{API}/channels/{sample['channel_id']}/screen", params={"branch": sample["branch_id"], **params}
    ).json()
    return [e for a in screen["acts"] for e in a["events"]]


def _lines(client, sample, **params):
    r = client.get(
        f"{API}/channels/{sample['channel_id']}/voice-lines", params={"act_ids": [sample["act_id"]], **params}
    )
    assert r.status_code == 200, r.text
    return {v["event_id"]: v for v in r.json()}


def _wait_voiced(client, sample, event_ids, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        lines = _lines(client, sample)
        if all(lines.get(e, {}).get("has_audio") and lines[e]["status"] == "idle" for e in event_ids):
            return lines
        time.sleep(0.05)
    raise AssertionError(f"voice lines not ready: {[lines.get(e) for e in event_ids]}")


def test_voice_profiles_crud(client):
    sample = _install(client)
    world = sample["world_id"]
    chars = [e for e in client.get(f"{API}/worlds/{world}/entities").json() if e["kind"] == "character"]
    place = next(e for e in client.get(f"{API}/worlds/{world}/entities").json() if e["kind"] == "place")
    path = f"{API}/worlds/{world}/voice-profiles"
    narrator = client.put(path, json={"options": {"voice": "narrator"}, "sample_text": "夜深了。"})
    assert narrator.status_code == 200, narrator.text
    hero = client.put(path, json={"entity_id": chars[0]["id"], "model": "test:speech", "options": {"voice": "tenor"}})
    again = client.put(path, json={"entity_id": chars[0]["id"], "model": "test:speech", "options": {"voice": "bass"}})
    assert hero.json()["id"] == again.json()["id"] and again.json()["options"] == {"voice": "bass"}
    assert client.put(path, json={"entity_id": place["id"]}).status_code == 400
    listed = client.get(path).json()
    assert {p["entity_id"] for p in listed} == {None, chars[0]["id"]}
    assert client.delete(f"{API}/voice-profiles/{narrator.json()['id']}").status_code == 204
    assert [p["entity_id"] for p in client.get(path).json()] == [chars[0]["id"]]


def test_voice_lines_queue_render_and_respect_audience(client):
    sample = _install(client)
    channel = sample["channel_id"]
    seats = _seats(client, channel)
    a, b, outsider = seats[0], seats[1], seats[2]
    client.put(
        f"{API}/worlds/{sample['world_id']}/voice-profiles",
        json={"entity_id": a["entity_id"], "model": "test:speech", "options": {"voice": "tenor"}},
    )
    assert (
        client.post(f"{API}/acts/{sample['act_id']}/narration", json={"text": "VOICE-雾里有人走近。"}).status_code
        == 201
    )
    sub = client.post(
        f"{API}/acts/{sample['act_id']}/sub-channels",
        json={"kind": "private", "member_seat_ids": [a["id"], b["id"]], "place_hint": "后院"},
    ).json()
    client.patch(f"{API}/seats/{a['id']}", json={"occupant": {"kind": "human"}})
    m = client.post(
        f"{API}/sub-channels/{sub['id']}/messages", json={"text": "“VOICE-账本在我这里。”", "seat_id": a["id"]}
    )
    assert m.status_code == 201, m.text
    by_text = {e["text"]: e for e in _events(client, sample)}
    public, secret = by_text["VOICE-雾里有人走近。"], by_text["“VOICE-账本在我这里。”"]

    path = f"{API}/channels/{channel}/voice-lines"
    quote = client.post(path, json={"event_ids": [public["id"], secret["id"]], "dry_run": True})
    assert quote.status_code == 200, quote.text
    assert quote.json()["lines"] == 2 and quote.json()["total_usd_micros"] == 0
    queued = client.post(path, json={"event_ids": [public["id"], secret["id"]]})
    assert queued.status_code == 202, queued.text
    assert set(queued.json()["queued"]) == {public["id"], secret["id"]}
    lines = _wait_voiced(client, sample, [public["id"], secret["id"]])
    assert (
        lines[secret["id"]]["speaker_entity_id"] == a["entity_id"] and lines[public["id"]]["speaker_entity_id"] is None
    )

    audio = client.get(f"{path}/{secret['id']}/audio")
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav" and audio.content[:4] == b"RIFF"
    seen = _lines(client, sample, as_seat=outsider["id"])
    assert public["id"] in seen and secret["id"] not in seen
    assert client.get(f"{path}/{public['id']}/audio", params={"as_seat": outsider["id"]}).status_code == 200
    assert client.get(f"{path}/{secret['id']}/audio", params={"as_seat": outsider["id"]}).status_code == 404
    assert client.get(f"{path}/{secret['id']}/audio", params={"as_seat": b["id"]}).status_code == 200
    # 角色视图不能排队配音；配音作业不进生成记录
    assert client.post(path, json={"event_ids": [public["id"]]}, params={"as_seat": a["id"]}).status_code == 403
    gens = client.get(f"{API}/worlds/{sample['world_id']}/media/generations").json()["items"]
    assert all(g["origin"] != "voice_line" for g in gens)
    assert client.post(f"{path}/cancel").json() == {"cancelled": 0}


def test_auto_voice_follows_channel_setting(client):
    sample = _install(client)
    channel = sample["channel_id"]
    client.post(f"{API}/acts/{sample['act_id']}/narration", json={"text": "AUTO-关着时不配。"})
    settings = client.get(f"{API}/channels/{channel}/settings").json()
    assert settings["voice"] == {"auto": False}
    saved = client.put(f"{API}/channels/{channel}/settings", json={**settings, "voice": {"auto": True}})
    assert saved.status_code == 200 and saved.json()["voice"] == {"auto": True}
    client.post(f"{API}/acts/{sample['act_id']}/narration", json={"text": "AUTO-开了以后自动配音。"})
    by_text = {e["text"]: e for e in _events(client, sample)}
    on, off = by_text["AUTO-开了以后自动配音。"], by_text["AUTO-关着时不配。"]
    lines = _wait_voiced(client, sample, [on["id"]])
    assert lines[off["id"]]["status"] == "none"
