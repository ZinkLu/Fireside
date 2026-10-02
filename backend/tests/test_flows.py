"""关键流程的 HTTP 级验收：回滚、人类回合、取消、跑团裁定、采纳物化、私聊可见性、SSE 过滤、自动推进、素材。"""

import io
import json
import threading
import time

import pytest
from fireside_llm.testing import TestProviderControl

API = "/api/v1"


@pytest.fixture()
def sample(client):
    return client.post(f"{API}/samples/gray-harbor/install").json()


@pytest.fixture(autouse=True)
def _reset_faults():
    TestProviderControl.reset()
    yield
    TestProviderControl.reset()


def _seats(client, channel_id):
    return [s for s in client.get(f"{API}/channels/{channel_id}/seats").json() if s["role"] == "character"]


def _events(client, channel_id, branch_id, **params):
    screen = client.get(f"{API}/channels/{channel_id}/screen", params={"branch": branch_id, **params}).json()
    return [e for a in screen["acts"] for e in a["events"]]


def test_perform_failure_rolls_back_and_keeps_direction(client, sample, run_waiter):
    TestProviderControl.fail_on_call(4)
    run = client.post(f"{API}/acts/{sample['act_id']}/runs").json()
    done = run_waiter(run["id"])
    assert done["status"] == "failed" and done["error"]["stage"] == "perform"
    assert _events(client, sample["channel_id"], sample["branch_id"]) == []
    detail = client.get(f"{API}/acts/{sample['act_id']}").json()
    assert detail["record"]["direction"]["text"]
    assert client.get(f"{API}/usage", params={"act": sample["act_id"]}).json()["calls"] >= 3  # 账本保留


def test_human_turn_skip_and_cancel(client, sample, run_waiter):
    seats = _seats(client, sample["channel_id"])
    me = seats[0]
    client.patch(f"{API}/seats/{me['id']}", json={"occupant": {"kind": "human"}})
    run = client.post(f"{API}/acts/{sample['act_id']}/runs").json()
    st = run_waiter(run["id"])
    assert st["status"] == "awaiting_human" and st["awaiting"]["seat_id"] == me["id"]
    r = client.post(f"{API}/runs/{run['id']}/human-turn", json={"seat_id": me["id"], "speech": "HUMAN-LINE"})
    assert r.status_code == 200, r.text
    st = run_waiter(run["id"])
    if st["status"] == "awaiting_human":
        assert (
            client.post(
                f"{API}/runs/{run['id']}/skip-turn", json={"seat_id": me["id"], "mode": "let_agent"}
            ).status_code
            == 200
        )
        st = run_waiter(run["id"])
    assert st["status"] == "succeeded", st
    texts = [e["text"] for e in _events(client, sample["channel_id"], sample["branch_id"])]
    assert "HUMAN-LINE" in texts
    # 第二次推演中途取消 → 回滚本 run
    before = len(texts)
    run2 = client.post(f"{API}/acts/{sample['act_id']}/runs").json()
    st = run_waiter(run2["id"])
    assert st["status"] == "awaiting_human"
    c = client.post(f"{API}/runs/{run2['id']}/cancel")
    assert c.status_code == 200
    final = None
    for _ in range(200):
        final = client.get(f"{API}/runs/{run2['id']}").json()
        if final["status"] == "cancelled":
            break
        time.sleep(0.05)
    assert final["status"] == "cancelled"
    assert len(_events(client, sample["channel_id"], sample["branch_id"])) == before
    assert client.post(f"{API}/runs/{run2['id']}/cancel").json()["status"] == "cancelled"  # 幂等


def test_adopt_candidate_materializes_on_commit(client, sample, run_waiter):
    # 驱动席旁白作为证据，构造一个候选：直接走总结后的候选表
    run = client.post(f"{API}/acts/{sample['act_id']}/runs").json()
    assert run_waiter(run["id"])["status"] == "succeeded"
    cands = client.get(f"{API}/acts/{sample['act_id']}/candidates").json()
    if cands:
        cid = cands[0]["id"]
        r = client.post(f"{API}/candidates/{cid}/adopt", json={"layer": "channel"})
        assert r.status_code == 200, r.text
    assert client.post(f"{API}/acts/{sample['act_id']}/commit").status_code == 200
    if cands:
        facts = client.get(f"{API}/worlds/{sample['world_id']}/facts", params={"branch": sample["branch_id"]}).json()
        assert any(f["provenance"]["source_candidate_id"] == cands[0]["id"] for f in facts)


def test_private_scene_visibility_and_degraded_summary(client, sample):
    seats = _seats(client, sample["channel_id"])
    a, b, outsider = seats[0], seats[1], seats[2]
    sub = client.post(
        f"{API}/acts/{sample['act_id']}/sub-channels",
        json={"kind": "private", "member_seat_ids": [a["id"], b["id"]], "place_hint": "后院"},
    ).json()
    client.patch(f"{API}/seats/{a['id']}", json={"occupant": {"kind": "human"}})
    m = client.post(f"{API}/sub-channels/{sub['id']}/messages", json={"text": "SECRET-私语", "seat_id": a["id"]})
    assert m.status_code == 201, m.text
    assert client.get(f"{API}/sub-channels/{sub['id']}", params={"as_seat": outsider["id"]}).status_code == 403
    closed = client.post(f"{API}/sub-channels/{sub['id']}/close", json={"action_phrase": "递了张纸条"}).json()
    assert "后院递了张纸条" in closed["summary_event"]["text"]
    seen = [e["text"] for e in _events(client, sample["channel_id"], sample["branch_id"], as_seat=outsider["id"])]
    assert "SECRET-私语" not in seen and closed["summary_event"]["text"] in seen
    member_seen = [e["text"] for e in _events(client, sample["channel_id"], sample["branch_id"], as_seat=a["id"])]
    assert "SECRET-私语" in member_seen


def test_trpg_adjudication_and_matrix(client, sample, run_waiter):
    world = sample["world_id"]
    ents = [e for e in client.get(f"{API}/worlds/{world}/entities", params={"kind": "character"}).json()][:2]
    ch = client.post(
        f"{API}/channels",
        json={"world_id": world, "title": "牌局", "preset": "trpg", "seats": [{"entity_id": e["id"]} for e in ents]},
    )
    assert ch.status_code == 201, ch.text
    ch = ch.json()
    perms = client.get(f"{API}/channels/{ch['id']}/permissions").json()
    assert perms["director_channel"] is False and perms["adjudication"] is True
    bad = dict(perms, director_channel=True)
    assert client.put(f"{API}/channels/{ch['id']}/permissions", json=bad).status_code == 409
    seats = _seats(client, ch["id"])
    act = client.post(
        f"{API}/branches/{ch['canon_branch_id']}/acts",
        json={"direction": {"text": "守卫拦住了去路"}, "present_seat_ids": [s["id"] for s in seats]},
    ).json()
    run = client.post(f"{API}/acts/{act['act']['id']}/runs").json()
    assert run_waiter(run["id"])["status"] == "succeeded"
    events = _events(client, ch["id"], ch["canon_branch_id"])
    assert not any(e["kind"] == "direction_note" for e in events)
    narr = [e for e in events if e["kind"] == "narration"]
    assert narr and all(set(e["audience_seat_ids"]) >= {s["id"] for s in seats} for e in narr)  # 障碍公开（D-010）
    sub = client.post(f"{API}/acts/{act['act']['id']}/sub-channels", json={"kind": "adjudication"}).json()
    res = client.post(
        f"{API}/sub-channels/{sub['id']}/messages",
        json={
            "text": "守卫醉了",
            "result": {"actor_seat_id": seats[0]["id"], "intent": "说服守卫放行", "success": True},
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["result_event"]["kind"] == "adjudication_result"
    assert set(body["process_event"]["audience_seat_ids"]) == {sub["member_seat_ids"][0]}


def test_sse_filters_by_seat(client, sample):
    seats = _seats(client, sample["channel_id"])
    a, b = seats[0], seats[1]
    got: list[str] = []
    b_conn = client.container.broadcaster

    from fireside_server.sse import Viewer

    import asyncio

    async def consume():
        gen = b_conn.subscribe(("channel", sample["channel_id"]), Viewer(is_author=False, seat_id=a["id"]), None)
        async for chunk in gen:
            got.append(chunk.decode())
            if any("SSE-PUBLIC" in g for g in got):
                break

    # 订阅者跑在应用自己的事件循环上（广播器的队列属于那个循环）
    done = client.portal.start_task_soon(lambda: asyncio.wait_for(consume(), 10))
    topic = ("channel", sample["channel_id"])
    deadline = time.time() + 5
    while b_conn.subscriber_count(topic) == 0 and time.time() < deadline:  # 等订阅真正登记，而不是猜一个时长
        time.sleep(0.01)
    sub = client.post(
        f"{API}/acts/{sample['act_id']}/sub-channels",
        json={"kind": "private", "member_seat_ids": [b["id"], seats[2]["id"]]},
    ).json()
    client.patch(f"{API}/seats/{b['id']}", json={"occupant": {"kind": "human"}})
    client.post(f"{API}/sub-channels/{sub['id']}/messages", json={"text": "SSE-SECRET", "seat_id": b["id"]})
    client.post(f"{API}/acts/{sample['act_id']}/narration", json={"text": "SSE-PUBLIC"})
    done.result(10)
    blob = "".join(got)
    assert "SSE-PUBLIC" in blob and "SSE-SECRET" not in blob and "act.opened" not in blob


def test_advance_with_agent_driver(client, sample, run_waiter):
    client.post(f"{API}/acts/{sample['act_id']}/runs")
    r = client.get(f"{API}/acts/{sample['act_id']}").json()
    run_waiter(r["runs"][-1]["id"])
    assert client.post(f"{API}/acts/{sample['act_id']}/commit").status_code == 200
    seats = client.get(f"{API}/channels/{sample['channel_id']}/seats").json()
    driver = next(s for s in seats if s["role"] == "driver")
    assert client.post(f"{API}/branches/{sample['branch_id']}/advance", json={"acts": 1}).status_code == 400
    client.patch(f"{API}/seats/{driver['id']}", json={"occupant": {"kind": "agent"}})
    q = client.post(f"{API}/branches/{sample['branch_id']}/advance", json={"acts": 2, "dry_run": True})
    assert q.status_code == 200 and "total_usd_micros" in q.json()
    t = client.post(f"{API}/branches/{sample['branch_id']}/advance", json={"acts": 2, "auto_commit": True})
    assert t.status_code == 202, t.text
    tid = t.json()["task_id"]
    for _ in range(400):
        st = client.get(f"{API}/tasks/{tid}").json()
        if st["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.05)
    assert st["status"] == "succeeded", st
    tlv = client.get(f"{API}/channels/{sample['channel_id']}/timeline").json()
    assert len([a for a in tlv["acts"] if a["status"] == "committed"]) == 3


def test_media_upload_bind_and_visibility(client, sample):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (200, 10, 10)).save(buf, format="PNG")
    up = client.post(
        f"{API}/worlds/{sample['world_id']}/media",
        files={"file": ("a.png", buf.getvalue(), "image/png")},
        data={"role": "scene", "title": "雾港"},
    )
    assert up.status_code == 201, up.text
    again = client.post(
        f"{API}/worlds/{sample['world_id']}/media", files={"file": ("a.png", buf.getvalue(), "image/png")}
    )
    assert again.status_code == 200
    asset = up.json()
    b = client.post(
        f"{API}/worlds/{sample['world_id']}/media/bindings",
        json={"asset_id": asset["id"], "target": {"kind": "act", "id": sample["act_id"]}, "slot": "scene"},
    )
    assert b.status_code == 201, b.text
    slots = client.get(f"{API}/channels/{sample['channel_id']}/slots", params={"act": sample["act_id"]}).json()
    assert json.dumps(slots).count(asset["id"]) >= 1
    content = client.get(f"{API}/media/{asset['id']}/content", params={"variant": "thumb"})
    assert content.status_code == 200 and content.headers["content-type"].startswith("image/")
    gen = client.post(
        f"{API}/worlds/{sample['world_id']}/media/generations",
        json={"purpose": "scene", "prompt": {"text": "雾中的港口"}, "count": 1},
    )
    assert gen.status_code == 202, gen.text
    jid = gen.json()["id"]
    for _ in range(200):
        st = client.get(f"{API}/media/generations/{jid}").json()
        if st["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.05)
    assert st["status"] == "succeeded", st
