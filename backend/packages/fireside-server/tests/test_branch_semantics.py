"""分支语义的回归测试：草稿归属平行线、设定在平行线间的可见性、失败回滚。"""

import pytest
from fastapi.testclient import TestClient

from fireside_server.app import create_app
from fireside_server.container import Container
from fireside_world import Fact, Layer, Origin


def _setup(c: Container):
    channel = next(ch for ch in c.channels.list_channels() if ch.mode == "screenwriter")
    return c.timeline.canon(channel.id), channel


def _actor_fact(channel, act_id: str, statement: str) -> Fact:
    return Fact(
        statement=statement,
        world_id=channel.world_id,
        origin=Origin.ACTOR,
        channel_id=channel.id,
        born_act_id=act_id,
    )


async def test_drafts_belong_to_their_branch(container: Container):
    """两条线指向同一 tip 时各有各的草稿，互不阻塞、不能串线定稿。"""
    main, channel = _setup(container)
    act1 = await container.rehearsal.run_act(main.id, "第一幕", model="test", rounds=1)
    container.rehearsal.commit_act(main.id, act1.id)
    side = container.timeline.create_branch(channel.id, from_act_id=act1.id, name="番外")

    draft_main = await container.rehearsal.run_act(main.id, "主线第二幕", model="test", rounds=1)
    assert container.rehearsal.draft_for(side.id) is None
    draft_side = await container.rehearsal.run_act(side.id, "番外第二幕", model="test", rounds=1)

    with pytest.raises(ValueError):
        container.rehearsal.commit_act(side.id, draft_main.id)
    container.rehearsal.commit_act(side.id, draft_side.id)
    container.rehearsal.commit_act(main.id, draft_main.id)
    with pytest.raises(ValueError):
        container.rehearsal.commit_act(main.id, draft_main.id)  # 重复定稿


async def test_failed_run_rolls_back(container: Container):
    main, _ = _setup(container)
    with pytest.raises(Exception):  # noqa: B017 — 不存在的 provider，模型构造即失败
        await container.rehearsal.run_act(main.id, "会失败的一幕", model="nonexistent:model", rounds=1)
    assert container.rehearsal.draft_for(main.id) is None
    await container.rehearsal.run_act(main.id, "重推", model="test", rounds=1)


async def test_discard_removes_facts_born_in_draft(container: Container):
    main, channel = _setup(container)
    act = await container.rehearsal.run_act(main.id, "草稿", model="test", rounds=1)
    fact = _actor_fact(channel, act.id, "李四对酒精过敏")
    container.wikipedia.add_fact(fact)
    container.rehearsal.discard_draft(act.id)
    assert container.wikipedia.get_fact(fact.id) is None


async def test_create_branch_only_from_committed_act(container: Container):
    main, channel = _setup(container)
    client = TestClient(create_app())
    bundle = next(b for b in client.get("/api/channels").json() if b["channel"]["mode"] == "screenwriter")
    draft = client.post(
        f"/api/branches/{bundle['canon_branch_id']}/acts", json={"direction": "草稿", "model": "test", "rounds": 1}
    ).json()
    res = client.post(
        f"/api/channels/{bundle['channel']['id']}/branches", json={"from_act_id": draft["act"]["id"], "name": "x"}
    )
    assert res.status_code == 409


async def test_fact_visibility_across_branches(container: Container):
    """channel 层设定只在出生的线上生效；上提到世界层后处处生效；空线不泄漏别线的设定。"""
    main, channel = _setup(container)
    act1 = await container.rehearsal.run_act(main.id, "第一幕", model="test", rounds=1)
    container.rehearsal.commit_act(main.id, act1.id)
    fact = _actor_fact(channel, act1.id, "守卫收了柳先生的银子")
    container.wikipedia.add_fact(fact)

    empty = container.timeline.create_branch(channel.id, from_act_id=None, name="重开")
    ids_on_empty = {f.id for f in container.wikipedia.effective_facts(channel.world_id, empty.tip_act_id)}
    assert fact.id not in ids_on_empty
    assert fact.id in {f.id for f in container.wikipedia.effective_facts(channel.world_id, act1.id)}

    promoted = container.wikipedia.promote(fact.id)
    assert promoted.layer is Layer.WORLD
    assert promoted.born_act_id == act1.id  # 出处保留
    ids_on_empty = {f.id for f in container.wikipedia.effective_facts(channel.world_id, empty.tip_act_id)}
    assert fact.id in ids_on_empty


async def test_cherry_pick_between_branches(container: Container):
    main, channel = _setup(container)
    act1 = await container.rehearsal.run_act(main.id, "第一幕", model="test", rounds=1)
    container.rehearsal.commit_act(main.id, act1.id)
    side = container.timeline.create_branch(channel.id, from_act_id=act1.id, name="番外")
    act2b = await container.rehearsal.run_act(side.id, "番外第二幕", model="test", rounds=1)
    container.rehearsal.commit_act(side.id, act2b.id)
    fact = _actor_fact(channel, act2b.id, "柳先生其实是当年的纵火者")
    container.wikipedia.add_fact(fact)

    picked = container.timeline.cherry_pick_fact(fact.id, main.id)
    assert picked.born_act_id == act1.id
    assert picked.id in {f.id for f in container.wikipedia.effective_facts(channel.world_id, act1.id)}
    with pytest.raises(ValueError):
        container.timeline.cherry_pick_fact(fact.id, side.id)  # 本来就在这条线上

    empty = container.timeline.create_branch(channel.id, from_act_id=None, name="重开")
    with pytest.raises(ValueError):
        container.timeline.cherry_pick_fact(fact.id, empty.id)


def test_api_branch_facts_and_driver_fact():
    client = TestClient(create_app())
    bundle = next(b for b in client.get("/api/channels").json() if b["channel"]["mode"] == "screenwriter")
    world_id = bundle["world"]["id"]
    branch_id = bundle["canon_branch_id"]

    res = client.post(f"/api/worlds/{world_id}/facts", json={"statement": "镇东头的老井夜里会冒白气"})
    assert res.status_code == 200
    assert res.json()["layer"] == "world"
    assert (
        client.post(f"/api/worlds/{world_id}/facts", json={"statement": "镇东头的老井夜里会冒白气"}).status_code == 409
    )

    act = client.post(f"/api/branches/{branch_id}/acts", json={"direction": "第一幕", "model": "test", "rounds": 1})
    assert act.status_code == 200
    assert act.json()["act"]["usage"]["requests"] >= 1

    view = client.get(f"/api/branches/{branch_id}/facts").json()
    assert len(view["effective"]) == 7  # 示例世界 6 条 + 刚写的 1 条
    assert view["elsewhere"] == []
