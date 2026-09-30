"""API：世界 / 角色 / 剧本 / 席位的增改，导出格式，以及 SQLite 下重启不丢。"""

from fastapi.testclient import TestClient
from fireside_store import SqliteStore

from fireside_server import create_app


def test_create_world_characters_and_channel_then_play():
    client = TestClient(create_app())
    world = client.post("/api/worlds", json={"name": "北境", "description": "终年积雪"}).json()
    a = client.post(f"/api/worlds/{world['id']}/characters", json={"name": "阿甲", "persona": "猎人"}).json()
    b = client.post(f"/api/worlds/{world['id']}/characters", json={"name": "阿乙", "persona": "巫师"}).json()
    renamed = client.patch(f"/api/characters/{b['id']}", json={"persona": "老巫师"}).json()
    assert renamed["persona"] == "老巫师" and renamed["name"] == "阿乙"

    bundle = client.post(
        f"/api/worlds/{world['id']}/channels",
        json={"name": "雪夜", "mode": "trpg", "character_ids": [a["id"], b["id"], "nope"]},
    ).json()
    assert [s["character_id"] for s in bundle["seats"]] == [a["id"], b["id"]]
    assert all(s["player_persona"] for s in bundle["seats"])
    assert bundle["branches"][0]["name"] == "第一桌"

    seat = bundle["seats"][0]
    res = client.patch(f"/api/seats/{seat['id']}", json={"occupant": "human", "player_persona": "explorer"})
    assert res.json()["occupant"] == "human"
    assert client.patch(f"/api/seats/{seat['id']}", json={"player_persona": "瞎编"}).status_code == 409
    assert client.delete(f"/api/characters/{a['id']}").status_code == 409  # 有席位

    branch_id = bundle["canon_branch_id"]
    act = client.post(f"/api/branches/{branch_id}/acts", json={"direction": "暴风雪", "model": "test"}).json()
    assert act["act"]["awaiting"]["character_id"] == a["id"]  # 人占的席位先手
    res = client.post(
        f"/api/acts/{act['act']['id']}/turn", json={"character_id": a["id"], "dialogue": "找个山洞", "ooc": "好冷"}
    )
    assert res.status_code == 200

    world_bundle = client.get(f"/api/worlds/{world['id']}").json()
    assert len(world_bundle["characters"]) == 2 and len(world_bundle["channels"]) == 1


def test_fact_revision_rules():
    client = TestClient(create_app())
    world = client.get("/api/worlds").json()[0]
    fact = client.post(f"/api/worlds/{world['id']}/facts", json={"statement": "河上有座断桥", "secret": True}).json()
    assert fact["secret"] and fact["origin"] == "driver"
    revised = client.patch(f"/api/facts/{fact['id']}", json={"statement": "河上有座石桥", "secret": False}).json()
    assert revised["statement"] == "河上有座石桥" and not revised["secret"]
    assert client.delete(f"/api/facts/{fact['id']}").json() == {"ok": True}
    assert client.delete("/api/facts/nope").status_code == 404


def test_export_formats():
    client = TestClient(create_app())
    bundle = next(b for b in client.get("/api/channels").json() if b["channel"]["mode"] == "screenwriter")
    md = client.get(f"/api/exports/module/{bundle['world']['id']}", params={"format": "md"})
    assert md.headers["content-type"].startswith("text/markdown") and md.text.startswith("# 雾川镇")
    html = client.get(f"/api/exports/script/{bundle['canon_branch_id']}", params={"format": "html"})
    assert html.headers["content-type"].startswith("text/html")
    assert client.get(f"/api/exports/script/{bundle['canon_branch_id']}").json()["acts"] == []


def test_sqlite_survives_restart(tmp_path):
    path = tmp_path / "fireside.db"
    client = TestClient(create_app(SqliteStore(path)))
    bundle = next(b for b in client.get("/api/channels").json() if b["channel"]["mode"] == "screenwriter")
    branch_id = bundle["canon_branch_id"]
    act = client.post(
        f"/api/branches/{branch_id}/acts", json={"direction": "第一幕", "model": "test", "rounds": 1}
    ).json()
    client.post(f"/api/branches/{branch_id}/acts/{act['act']['id']}/commit")
    side = client.post(
        f"/api/channels/{bundle['channel']['id']}/branches", json={"from_act_id": act["act"]["id"], "name": "番外"}
    ).json()

    restarted = TestClient(create_app(SqliteStore(path)))
    bundles = restarted.get("/api/channels").json()
    assert len(bundles) == 2  # 没有重复植入示例世界
    again = next(b for b in bundles if b["channel"]["id"] == bundle["channel"]["id"])
    assert {b["id"] for b in again["branches"]} == {branch_id, side["id"]}
    timeline = restarted.get(f"/api/branches/{branch_id}/timeline").json()
    assert [e["act"]["id"] for e in timeline["entries"]] == [act["act"]["id"]]
    assert len(timeline["entries"][0]["messages"]) == len(act["messages"])
