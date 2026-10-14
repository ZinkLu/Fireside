"""实时连接（/api/v1/ws，30-contracts/02-realtime.md）：页面来源与认证、断线续传、视角裁决、配音状态推送。"""

import json

import pytest
from fastapi.testclient import TestClient
from fastapi.websockets import WebSocketDisconnect
from fireside_server import create_app, load_settings

API = "/api/v1"


def _install(client):
    return client.post(f"{API}/samples/gray-harbor/install").json()


def _seats(client, channel_id):
    return [s for s in client.get(f"{API}/channels/{channel_id}/seats").json() if s["role"] == "character"]


def _has_text(text):
    return lambda m: m["type"] == "event" and text in json.dumps(m, ensure_ascii=False)


@pytest.fixture()
def guarded(tmp_path, monkeypatch):
    """设了访问口令、另允许一个反向代理来源的服务。"""
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    overrides = {
        "model": "test",
        "memory": {"prewarm": False},
        "server": {"token": "s3cret", "realtime": {"heartbeat_s": 0.2, "allowed_origins": ["https://proxy.example"]}},
    }
    with TestClient(create_app(load_settings([], home=tmp_path, overrides=overrides))) as c:
        yield c


def test_token_is_checked_on_the_first_message(guarded, connect_realtime):
    with guarded.websocket_connect(f"{API}/ws") as ws:
        ws.send_json({"type": "auth", "token": "wrong"})
        assert ws.receive_json()["code"] == "E_AUTH_REQUIRED"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 4401
    with connect_realtime(guarded, token="s3cret") as rt:
        assert rt.seen[0]["type"] == "ready" and rt.seen[0]["boot_id"]


def test_first_message_must_be_auth(client):
    with client.websocket_connect(f"{API}/ws") as ws:
        ws.send_json({"type": "subscribe", "sub": "s1", "topic": {"kind": "world", "id": "wld_x"}})
        assert ws.receive_json()["code"] == "E_VALIDATION"
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == 4400


@pytest.mark.parametrize(
    ("origin", "allowed"),
    [("http://evil.example", False), ("http://testserver", True), ("https://proxy.example", True)],
)
def test_pages_from_other_sites_cannot_connect(guarded, connect_realtime, origin, allowed):
    """本机未设口令时回环来源就是拥有者；别的网站的页面不能借用户的浏览器连进来。"""
    if allowed:
        with connect_realtime(guarded, token="s3cret", headers={"origin": origin}) as rt:
            assert rt.seen[0]["type"] == "ready"
        return
    with (
        guarded.websocket_connect(f"{API}/ws", headers={"origin": origin}) as ws,
        pytest.raises(WebSocketDisconnect) as closed,
    ):
        ws.receive_json()
    assert closed.value.code == 4403


def test_bad_message_keeps_the_connection(client, realtime):
    sample = _install(client)
    with realtime() as rt:
        rt.send(type="nonsense")
        assert rt.until(lambda m: m["type"] == "error")["code"] == "E_VALIDATION"
        assert rt.subscribe("channel", "chn_missing")["code"] == "E_NOT_FOUND"
        assert rt.subscribe("channel", sample["channel_id"])["type"] == "subscribed"


def test_cursor_replays_missed_frames_and_unknown_cursor_resyncs(client, realtime):
    sample = _install(client)
    act, channel = sample["act_id"], sample["channel_id"]
    with realtime() as rt:
        rt.subscribe("channel", channel)
        client.post(f"{API}/acts/{act}/narration", json={"text": "RT-第一句"})
        cursor = rt.until(_has_text("RT-第一句"))["id"]
    client.post(f"{API}/acts/{act}/narration", json={"text": "RT-断线期间"})
    with realtime() as rt:
        assert rt.subscribe("channel", channel, cursor=cursor)["type"] == "subscribed"
        missed = rt.until(_has_text("RT-断线期间"))
        assert missed["id"] > cursor
        assert not any("RT-第一句" in json.dumps(m, ensure_ascii=False) for m in rt.seen)
        resync = rt.subscribe("channel", channel, sub="s2", cursor="frm_00000000000000000000000000")
        assert resync["type"] == "subscribed"
        assert rt.until(lambda m: m["type"] == "resync" and m["sub"] == "s2")["reason"] == "evicted"


def test_resubscribing_the_same_sub_switches_the_view(client, realtime):
    sample = _install(client)
    seats = _seats(client, sample["channel_id"])
    a, b = seats[0], seats[1]
    sub = client.post(
        f"{API}/acts/{sample['act_id']}/sub-channels", json={"kind": "private", "member_seat_ids": [a["id"], b["id"]]}
    ).json()
    client.patch(f"{API}/seats/{a['id']}", json={"occupant": {"kind": "human"}})
    with realtime() as rt:
        rt.subscribe("channel", sample["channel_id"])
        rt.subscribe("channel", sample["channel_id"], as_seat=seats[2]["id"])
        client.post(f"{API}/sub-channels/{sub['id']}/messages", json={"text": "RT-私下", "seat_id": a["id"]})
        client.post(f"{API}/acts/{sample['act_id']}/narration", json={"text": "RT-公开"})
        rt.until(_has_text("RT-公开"))
    assert "RT-私下" not in json.dumps(rt.seen, ensure_ascii=False)


@pytest.fixture()
def guest(client):
    sample = _install(client)
    characters = _seats(client, sample["channel_id"])
    invite = client.post(f"{API}/channels/{sample['channel_id']}/invites", json={"seat_id": characters[0]["id"]})
    token = invite.json()["url"].rsplit("/", 1)[-1]
    claimed = client.post(f"{API}/invites/{token}/claim", json={"display_name": "来访的朋友"}).json()
    return sample, characters, claimed["token"]


def test_guest_is_bound_to_own_channel_and_world(client, realtime, guest):
    sample, characters, token = guest
    other = client.post(f"{API}/samples/neon-afterlife/install").json()
    assert other["channel_id"] != sample["channel_id"] and other["world_id"] != sample["world_id"]
    session = client.post(f"{API}/worlds/{sample['world_id']}/authoring/sessions", json={}).json()
    with realtime(token=token) as rt:
        assert rt.subscribe("channel", sample["channel_id"], sub="own")["type"] == "subscribed"
        assert rt.subscribe("world", sample["world_id"], sub="own-world")["type"] == "subscribed"
        assert rt.subscribe("channel", other["channel_id"], sub="x")["code"] == "E_VISIBILITY_DENIED"
        assert rt.subscribe("world", other["world_id"], sub="y")["code"] == "E_VISIBILITY_DENIED"
        assert rt.subscribe("authoring", session["id"], sub="z")["code"] == "E_VISIBILITY_DENIED"
        rt.send(
            type="authoring.send", reply_id="guest-reply", session_id=session["id"], message={"content": "代写一段"}
        )
        refused = rt.until(lambda m: m["type"] == "error" and m.get("reply_id") == "guest-reply")
        assert refused["code"] == "E_VISIBILITY_DENIED"
        # 客人总是以自己的席位视角订阅：as_seat 指向别人也没用
        rt.subscribe("channel", sample["channel_id"], sub="own", as_seat=characters[1]["id"])
        sub = client.post(
            f"{API}/acts/{sample['act_id']}/sub-channels",
            json={"kind": "private", "member_seat_ids": [characters[1]["id"], characters[2]["id"]]},
        ).json()
        client.patch(f"{API}/seats/{characters[1]['id']}", json={"occupant": {"kind": "human"}})
        client.post(
            f"{API}/sub-channels/{sub['id']}/messages", json={"text": "RT-别人的私聊", "seat_id": characters[1]["id"]}
        )
        client.post(f"{API}/acts/{sample['act_id']}/narration", json={"text": "RT-大家都听见"})
        rt.until(_has_text("RT-大家都听见"))
    assert "RT-别人的私聊" not in json.dumps(rt.seen, ensure_ascii=False)


def test_voice_status_is_pushed_and_filtered_by_audience(client, realtime):
    sample = _install(client)
    seats = _seats(client, sample["channel_id"])
    a, b, outsider = seats[0], seats[1], seats[2]
    public = client.post(f"{API}/acts/{sample['act_id']}/narration", json={"text": "VOICE-公开旁白"}).json()
    sub = client.post(
        f"{API}/acts/{sample['act_id']}/sub-channels", json={"kind": "private", "member_seat_ids": [a["id"], b["id"]]}
    ).json()
    client.patch(f"{API}/seats/{a['id']}", json={"occupant": {"kind": "human"}})
    secret = client.post(
        f"{API}/sub-channels/{sub['id']}/messages", json={"text": "“VOICE-私下台词。”", "seat_id": a["id"]}
    ).json()
    with realtime() as rt:
        rt.subscribe("channel", sample["channel_id"], sub="author")
        rt.subscribe("channel", sample["channel_id"], sub="outsider", as_seat=outsider["id"])
        queued = client.post(
            f"{API}/channels/{sample['channel_id']}/voice-lines", json={"event_ids": [public["id"], secret["id"]]}
        )
        assert queued.status_code == 202, queued.text
        done = set()

        def finished(m):
            if m["type"] == "event" and m["event"] == "voice.changed" and m["sub"] == "author":
                lines = client.get(
                    f"{API}/channels/{sample['channel_id']}/voice-lines", params={"act_ids": [sample["act_id"]]}
                ).json()
                done.update(v["event_id"] for v in lines if v["has_audio"] and v["status"] == "idle")
            return {public["id"], secret["id"]} <= done

        rt.until(finished)
    author_ids = {
        i for m in rt.events("voice.changed") if m["sub"] == "author" for i in m["data"]["payload"]["event_ids"]
    }
    outsider_ids = {
        i for m in rt.events("voice.changed") if m["sub"] == "outsider" for i in m["data"]["payload"]["event_ids"]
    }
    assert {public["id"], secret["id"]} <= author_ids
    assert public["id"] in outsider_ids and secret["id"] not in outsider_ids
