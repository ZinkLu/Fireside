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


@pytest.fixture()
def unthrottled(tmp_path, monkeypatch):
    """回合草稿不节流（每段都发）的服务，便于逐帧断言。"""
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    overrides = {
        "model": "test",
        "memory": {"prewarm": False},
        "server": {"realtime": {"heartbeat_s": 0.2, "draft_interval_s": 0}},
    }
    with TestClient(create_app(load_settings([], home=tmp_path, overrides=overrides))) as c:
        yield c


def test_model_blocks_stream_as_drafts_before_their_events(unthrottled, connect_realtime):
    """模型写的稿纸块边写边推 block.draft：累计全文、没有续传 id；同一块落库的事件随后到达，内容与最后一帧一致。"""
    sample = _install(unthrottled)
    with connect_realtime(unthrottled) as rt:
        assert rt.subscribe("channel", sample["channel_id"])["type"] == "subscribed"
        unthrottled.post(f"{API}/acts/{sample['act_id']}/runs")
        done = rt.until(lambda m: m["type"] == "event" and m["event"] in ("run.succeeded", "run.failed"), timeout=30)
    assert done["event"] == "run.succeeded"
    frames = rt.events()
    drafts = [m for m in frames if m["event"] == "block.draft"]
    assert drafts and all("id" not in m for m in drafts)
    assert {m["data"]["payload"]["kind"] for m in drafts} >= {"direction_note", "speech", "inner_monologue"}
    for kind in ("speech", "inner_monologue", "direction_note"):
        first = next(m["data"] for m in drafts if m["data"]["payload"]["kind"] == kind)
        block = first["payload"]
        frames_of_block = [
            i
            for i, m in enumerate(frames)
            if m["event"] == "block.draft"
            and (m["data"]["payload"]["unit_id"], m["data"]["payload"]["block_id"])
            == (block["unit_id"], block["block_id"])
        ]
        texts = [frames[i]["data"]["payload"]["text"] for i in frames_of_block]
        assert len(texts) >= 2 and all(b.startswith(a) for a, b in zip(texts, texts[1:], strict=False)), kind
        assert first["run_id"] and first["act_id"] == sample["act_id"]
        landed = next(
            i
            for i, m in enumerate(frames)
            if m["event"] == "event.appended"
            and m["data"]["payload"]["kind"] == kind
            and m["data"]["payload"]["author"] == block["author"]
            and i > frames_of_block[0]
        )
        assert landed > frames_of_block[-1], kind
        assert frames[landed]["data"]["payload"]["content"]["text"] == texts[-1].strip(), kind


async def test_block_drafts_are_paced_and_end_flushes_the_latest_text(monkeypatch):
    """同一块两帧至少隔 interval：中间的段合并，定时器补发最新一段；end 立即发出这一组并忘掉它们。"""
    import asyncio

    from fireside_rehearsal.domain.ports import LiveBlock
    from fireside_server.block_drafts import BroadcastBlockDrafts
    from fireside_server.broadcaster import Broadcaster

    sent = []
    broadcaster = Broadcaster()
    monkeypatch.setattr(broadcaster, "emit", lambda topic, name, data, vis, **kw: sent.append((topic, data, vis, kw)))

    def block(block_id, kind, audience):
        return LiveBlock(
            unit_id="u1",
            block_id=block_id,
            kind=kind,
            channel_id="chn_x",
            act_id="act_x",
            run_id="run_x",
            author_seat_id="seat_a",
            sub_channel_id="sub_x",
            audience_seat_ids=audience,
        )

    speech, thought = block("speech", "speech", ("seat_a", "seat_b")), block("inner:0", "inner_monologue", ("seat_a",))
    drafts = BroadcastBlockDrafts(broadcaster, interval_s=0.05)
    texts = lambda: [(d["payload"]["block_id"], d["payload"]["text"]) for _, d, _, _ in sent]  # noqa: E731
    drafts.update(thought, "他在")
    for text in ("一", "一二", "一二三"):
        drafts.update(speech, text)
    drafts.update(speech, "一二三")  # 没变：不发
    assert texts() == [("inner:0", "他在"), ("speech", "一")]
    await asyncio.sleep(0.1)
    assert texts()[-1] == ("speech", "一二三")
    drafts.update(thought, "他在撒谎")
    drafts.update(speech, "一二三四")
    drafts.end("u1")
    drafts.end("u1")
    await asyncio.sleep(0.1)
    assert texts()[-2:] in (
        [("inner:0", "他在撒谎"), ("speech", "一二三四")],
        [("speech", "一二三四"), ("inner:0", "他在撒谎")],
    )
    assert len(sent) == 5
    by_block = {d["payload"]["block_id"]: (topic, d, vis, kw) for topic, d, vis, kw in sent}
    topic, data, vis, kw = by_block["inner:0"]
    assert topic == ("channel", "chn_x") and kw == {"durable": False}
    assert vis.kind == "audience" and vis.seats == frozenset({"seat_a"})
    assert by_block["speech"][2].seats == frozenset({"seat_a", "seat_b"})
    assert data["payload"] == {
        "unit_id": "u1",
        "block_id": "inner:0",
        "kind": "inner_monologue",
        "author": {"seat_id": "seat_a"},
        "recipient_seat_id": None,
        "sub_channel_id": "sub_x",
        "sub_kind": None,
        "text": "他在撒谎",
    }
