"""TRPG 模式：同一套推演循环，权限矩阵不同（§8.6）。无导演、必有旁白、裁定过程不公开、桌外不进角色层。"""

from fireside_channel import MessageKind, SubChannelKind

from fireside_server.container import Container


async def test_trpg_act_adjudicates_attempts_and_keeps_ooc_out_of_story(container: Container, w, script):
    def player(prompt: str, instructions: str) -> dict:
        if "「张铁生」" in instructions:
            return {"action": "走向守卫", "dialogue": "让开。", "attempt": "推开守卫闯进去", "ooc": ""}
        if "「柳先生」" in instructions:
            return {"action": "", "dialogue": "等等。", "attempt": "", "ooc": "线索到底在哪？我们是不是漏了什么"}
        return {"action": "", "dialogue": "……", "attempt": "", "ooc": ""}

    script.on("PlayerTurn", player)
    script.on("AdjudicationOutput", {"skill": "力量", "difficulty": 25})
    act = await container.rehearsal.run_act(
        w.first_table.id, "守卫在渡口门前，说服难度 15", model="scripted", rounds=2, narrate=False
    )

    subs = {s.kind: s for s in container.channels.list_sub_channels(w.table.id, act.id)}
    assert SubChannelKind.DIRECTOR not in subs  # 架构层禁止 railroad
    assert subs[SubChannelKind.ADJUDICATION].member_character_ids == []
    assert set(subs[SubChannelKind.OOC].member_character_ids) == {w.zhang.id, w.liu.id, w.qin.id}

    main = container.screen.list_by_act(act.id, {w.table.id})
    assert main[0].kind is MessageKind.NARRATION  # TRPG 下障碍只能经旁白抵达玩家，narrate=False 也要旁白
    results = [m for m in main if m.kind is MessageKind.ADJUDICATION]
    assert len(results) == 2 and all(m.content == "张铁生尝试推开守卫闯进去——失败" for m in results)
    detail = container.screen.list_by_act(act.id, {subs[SubChannelKind.ADJUDICATION].id})
    assert "难度 25" in detail[0].content  # 过程只在裁定子 channel

    # 角色层看不见裁定过程；桌外在单独一栏，不混进经过
    last = script.prompts["PlayerTurn"][-1]
    assert "难度 25" not in last
    story, _, table_talk = last.partition("【桌外")
    assert "线索到底在哪" not in story and "线索到底在哪" in table_talk
    assert "爱战斗" in script.instructions["PlayerTurn"][0]  # 玩家人格
    assert "TRPG 模式下偏离项是测试信号" in script.instructions["SummaryOutput"][0]

    report = container.diagnosis.report(w.first_table.id)
    assert [n.content for n in report.ooc_notes] == ["线索到底在哪？我们是不是漏了什么"] * 2

    script_export = container.exporter.export_script(w.first_table.id)
    assert script_export.acts == []  # 还没定稿
    container.rehearsal.commit_act(w.first_table.id, act.id)
    script_export = container.exporter.export_script(w.first_table.id)
    kinds = [s.kind for s in script_export.acts[0].scenes]
    assert "adjudication" in kinds and len(script_export.designer_notes) == 2


async def test_trpg_has_no_director_step_even_with_notes(container: Container, w, script):
    act = await container.rehearsal.run_act(
        w.first_table.id, "障碍", model="scripted", rounds=1, director_notes={w.zhang.id: "去撬锁"}
    )
    assert not script.prompts["DirectorOutput"]
    assert all("去撬锁" not in p for p in script.prompts["PlayerTurn"])
    assert act.summary is not None
