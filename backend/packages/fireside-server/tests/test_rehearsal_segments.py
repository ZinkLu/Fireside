"""推演循环：幕内分段、可见性由构造保证、人占席位、总结的标注与裁决、失败回滚。"""

import pytest
from fireside_channel import MessageKind, Occupant, SubChannelKind
from fireside_world import Origin

from fireside_server.container import Container


def _prompts_of(script, name: str) -> list[str]:
    """某个角色实例收到过的全部 prompt。"""
    return [
        p
        for p, ins in zip(script.prompts["ActorTurn"], script.instructions["ActorTurn"], strict=True)
        if f"「{name}」" in ins
    ]


async def test_director_notes_are_private_per_character(container: Container, w, script):
    script.on(
        "DirectorOutput",
        {
            "notes": [
                {"character": "张铁生", "note": "你要逼问柳先生的来历"},
                {"character": "柳先生", "note": "你要把话题引到大火上"},
                {"character": "秦捕头", "note": "你想尽快散场"},
            ]
        },
    )
    act = await container.rehearsal.run_act(w.main.id, "酒馆里三人各怀心事", model="scripted", rounds=1)

    directors = [
        s for s in container.channels.list_sub_channels(w.drama.id, act.id) if s.kind is SubChannelKind.DIRECTOR
    ]
    assert len(directors) == 3 and all(len(s.member_character_ids) == 1 for s in directors)
    zhang = _prompts_of(script, "张铁生")[0]
    assert "你要逼问柳先生的来历" in zhang
    assert "你要把话题引到大火上" not in zhang  # 别人的提示不进自己的 context
    assert "酒馆里三人各怀心事" not in zhang  # 整幕方向不再直接给角色（MVP 的简化已移除）
    # 旁白在主公屏，大家都看得见
    assert "雾很大" in _prompts_of(script, "秦捕头")[0]


async def test_secret_facts_stay_out_of_actor_context(container: Container, w, script):
    await container.rehearsal.run_act(w.main.id, "开场", model="scripted", rounds=1, auto_direct=False)
    for prompt in script.prompts["ActorTurn"]:
        assert "当年的案卷被秦捕头亲手改过" not in prompt
        assert "渡口每逢初一封渡" in prompt  # 众所周知的照给
    assert "当年的案卷被秦捕头亲手改过" in script.prompts["SummaryOutput"][0]  # 作者全知


async def test_private_scene_visible_only_to_members(container: Container, w, script):
    def actor(prompt: str, instructions: str) -> dict:
        if "【此刻】你正在" in prompt and "「柳先生」" in instructions:  # 只在私聊里说
            return {"action": "压低声音", "dialogue": "火是从秦家后院烧起来的"}
        return {"action": "", "dialogue": "嗯。"}

    script.on("ActorTurn", actor)
    act = await container.rehearsal.run_act(w.main.id, "开场", model="scripted", rounds=1, auto_direct=False)
    act = await container.rehearsal.add_private_segment(
        act.id, [w.zhang.id, w.liu.id], rounds=1, location="后院", setup="月色很淡"
    )
    before = len(script.prompts["ActorTurn"])
    await container.rehearsal.add_public_segment(act.id, rounds=1)

    qin_after = _prompts_of(script, "秦捕头")[-1]
    assert "火是从秦家后院烧起来的" not in qin_after  # 内容不外泄
    assert "张铁生与柳先生在后院私下交谈了片刻。" in qin_after  # 事件外泄（降级摘要）
    zhang_after = [p for p in script.prompts["ActorTurn"][before:] if "火是从秦家后院烧起来的" in p]
    assert zhang_after  # 成员记得私聊内容

    private = next(
        s for s in container.channels.list_sub_channels(w.drama.id, act.id) if s.kind is SubChannelKind.PRIVATE
    )
    assert private.closed
    main_kinds = [m.kind for m in container.screen.list_by_act(act.id, {w.drama.id})]
    assert MessageKind.DOWNGRADED_SUMMARY in main_kinds
    assert act.segments == 3
    assert "火是从秦家后院烧起来的" in script.prompts["SummaryOutput"][-1]  # 私聊照常进抽取（§6.5）


async def test_private_scene_needs_two_seated_members(container: Container, w):
    act = await container.rehearsal.run_act(w.main.id, "开场", model="test", rounds=1)
    with pytest.raises(ValueError):
        await container.rehearsal.add_private_segment(act.id, [w.zhang.id], rounds=1)


async def test_human_seat_pauses_until_turn_submitted(container: Container, w, script):
    seat = w.seat(w.drama.id, w.liu.id)
    container.channels.save_seat(seat.model_copy(update={"occupant": Occupant.HUMAN}))

    act = await container.rehearsal.run_act(w.main.id, "开场", model="scripted", rounds=1, auto_direct=False)
    assert act.awaiting is not None and act.awaiting.character_id == w.liu.id
    assert act.summary is None
    with pytest.raises(ValueError):
        container.rehearsal.commit_act(w.main.id, act.id)
    with pytest.raises(ValueError):
        await container.rehearsal.add_public_segment(act.id)
    with pytest.raises(ValueError):
        await container.rehearsal.submit_turn(act.id, w.zhang.id, dialogue="不是我")

    act = await container.rehearsal.submit_turn(act.id, w.liu.id, action="合上折扇", dialogue="诸位，听我说一段。")
    assert act.awaiting is None and act.summary is not None
    lines = [m.content for m in container.screen.list_by_act(act.id, {w.drama.id})]
    assert "（合上折扇）诸位，听我说一段。" in lines
    # 人写的那一轮之后，秦捕头（Agent）看得见
    assert "诸位，听我说一段。" in _prompts_of(script, "秦捕头")[-1]
    container.rehearsal.commit_act(w.main.id, act.id)


async def test_summary_marks_conflicts_terminations_and_references(container: Container, w, script):
    def summary(prompt: str, _i: str) -> dict:
        numbered = {
            line.split("] ", 1)[1].split("（")[0]: int(line[1 : line.index("]")])
            for line in prompt.splitlines()
            if line.startswith("[")
        }
        return {
            "attainment": "partial",
            "deviations": ["秦捕头当众拔了刀"],
            "fact_candidates": [
                {"statement": "柳先生是当年纵火者的弟弟", "contradicts": 0},
                {"statement": "渡口每月十五封渡", "contradicts": numbered["渡口每逢初一封渡，外人进不来也出不去"]},
                {"statement": "三年前雾川镇一场大火烧掉了半条街，官府结案为意外", "contradicts": 0},  # 已有，应被滤掉
            ],
            "terminations": [
                {"fact": numbered["柳先生三个月前来到镇上，来历不明"], "reason": "来历被揭穿"},
                {"fact": 99},
            ],
            "referenced_facts": [numbered["秦捕头是当年结案的经手人"], 0],
        }

    script.on("SummaryOutput", summary)
    act = await container.rehearsal.run_act(w.main.id, "开场", model="scripted", rounds=1, auto_direct=False)
    s = act.summary
    assert [f.statement for f in s.fact_candidates] == ["柳先生是当年纵火者的弟弟", "渡口每月十五封渡"]
    assert all(f.origin is Origin.ACTOR and f.born_act_id == act.id for f in s.fact_candidates)
    ferry = w.fact("渡口每逢初一封渡，外人进不来也出不去")
    new_ferry = s.fact_candidates[1]
    assert s.conflicts == {new_ferry.id: ferry.id}
    assert [t.fact_id for t in s.termination_candidates] == [w.fact("柳先生三个月前来到镇上，来历不明").id]
    assert s.referenced_fact_ids == [w.fact("秦捕头是当年结案的经手人").id]

    # "新的作数"：收下矛盾的候选 = 旧的在本幕终止
    container.rehearsal.accept_candidate(act.id, new_ferry.id)
    effective = {f.id for f in container.wikipedia.effective_facts(w.drama.world_id, None, draft_act_id=act.id)}
    assert new_ferry.id in effective and ferry.id not in effective
    # 别的平行线不受影响（终止只在包含这一幕的线上成立）
    assert ferry.id in {f.id for f in container.wikipedia.effective_facts(w.drama.world_id, None)}

    container.rehearsal.accept_termination(act.id, s.termination_candidates[0].id)
    container.rehearsal.dismiss(act.id, s.fact_candidates[0].id)
    assert s.fact_candidates[0].id in container.acts.get_act(act.id).summary.dismissed_ids

    # 弃掉草稿：收下的设定与终止一并消失
    container.rehearsal.discard_draft(act.id)
    effective = {f.id for f in container.wikipedia.effective_facts(w.drama.world_id, None)}
    assert ferry.id in effective and container.wikipedia.get_fact(new_ferry.id) is None


async def test_failed_segment_rolls_back_only_that_segment(container: Container, w, script):
    act = await container.rehearsal.run_act(w.main.id, "开场", model="scripted", rounds=1, auto_direct=False)
    before = [m.id for m in container.screen.list_by_act(act.id)]
    summary_before = act.summary

    def broken(_p: str, _i: str) -> dict:
        raise RuntimeError("网络断了")

    script.on("ActorTurn", broken)
    with pytest.raises(RuntimeError):
        await container.rehearsal.add_private_segment(act.id, [w.zhang.id, w.qin.id], setup="巷口")
    act = container.acts.get_act(act.id)
    assert act is not None and act.segments == 1 and not act.in_progress
    assert [m.id for m in container.screen.list_by_act(act.id)] == before
    assert not [s for s in container.channels.list_sub_channels(w.drama.id, act.id) if s.kind is SubChannelKind.PRIVATE]
    assert act.summary == summary_before
    assert act.next_seq == len(before)


async def test_interrupted_segment_is_rolled_back_on_recovery(container: Container, w):
    act = await container.rehearsal.run_act(w.main.id, "开场", model="test", rounds=1, auto_direct=False)
    count = len(container.screen.list_by_act(act.id))
    # 模拟进程在第二段中途退出：队列里还有步骤、没有在等人
    from fireside_rehearsal import Step, StepKind

    act.segment_start_seq = act.next_seq
    container.rehearsal._post(act, w.drama.id, MessageKind.NARRATION, None, "半截")
    act.queue = [Step(kind=StepKind.SUMMARIZE, channel_id=w.drama.id)]
    container.acts.save_act(act)

    container.rehearsal.recover_interrupted()
    act = container.acts.get_act(act.id)
    assert not act.in_progress
    assert len(container.screen.list_by_act(act.id)) == count


async def test_driver_narration_goes_to_main_screen(container: Container, w, script):
    act = await container.rehearsal.run_act(w.main.id, "开场", model="scripted", rounds=1, auto_direct=False)
    container.rehearsal.add_narration(act.id, "门外传来马蹄声。")
    await container.rehearsal.add_public_segment(act.id, rounds=1)
    assert all("【旁白】门外传来马蹄声。" in p for p in script.prompts["ActorTurn"][-3:])


def test_role_view_projects_only_what_the_character_sees(w, script):
    from fastapi.testclient import TestClient
    from fireside_server import create_app

    app = create_app()
    client = TestClient(app)
    c = app.state.container
    channel = next(ch for ch in c.channels.list_channels() if ch.mode == "screenwriter")
    branch = c.timeline.canon(channel.id)
    names = {ch.name: ch.id for ch in c.worlds.list_characters(channel.world_id)}

    script.on("DirectorOutput", {"notes": [{"character": "张铁生", "note": "只给铁匠的话"}]})
    act = client.post(
        f"/api/branches/{branch.id}/acts", json={"direction": "整幕方向", "model": "scripted", "rounds": 1}
    )
    act_id = act.json()["act"]["id"]
    res = client.post(
        f"/api/acts/{act_id}/segments",
        json={
            "kind": "private",
            "member_ids": [names["张铁生"], names["柳先生"]],
            "setup": "密谈开始",
            "model": "scripted",
        },
    )
    assert res.status_code == 200

    author = client.get(f"/api/branches/{branch.id}/timeline").json()["draft"]
    assert author["act"]["direction"] == "整幕方向"
    assert any(m["content"] == "只给铁匠的话" for m in author["messages"])

    qin = client.get(f"/api/branches/{branch.id}/timeline", params={"viewer": names["秦捕头"]}).json()["draft"]
    contents = [m["content"] for m in qin["messages"]]
    assert qin["act"]["direction"] == "" and qin["act"]["summary"] is None
    assert "只给铁匠的话" not in contents and "密谈开始" not in contents
    assert any("私下交谈了片刻" in x for x in contents)
    assert qin["channels"] == []

    zhang = client.get(f"/api/branches/{branch.id}/timeline", params={"viewer": names["张铁生"]}).json()["draft"]
    contents = [m["content"] for m in zhang["messages"]]
    assert "只给铁匠的话" in contents and "密谈开始" in contents
