"""整条链路的离线测试：model='test' 走 pydantic-ai 的 TestModel，不需要 API key。"""

import pytest

from fireside_server.container import Container


async def test_run_act_produces_messages_and_summary(container: Container, w):
    act = await container.rehearsal.run_act(
        w.main.id, "柳先生在酒馆开讲三年前的大火", model="test", rounds=1, narrate=False, auto_direct=False
    )
    assert act.summary is not None
    messages = container.screen.list_by_act(act.id, {w.drama.id})
    assert len(messages) == 3  # 三个角色各一轮
    assert not act.committed
    assert act.usage is not None and act.usage.requests == 4  # 三轮 + 总结
    # 有草稿时不允许再推
    with pytest.raises(ValueError):
        await container.rehearsal.run_act(w.main.id, "再推一幕", model="test")


async def test_commit_branch_and_export(container: Container, w):
    branch, channel = w.main, w.drama
    act1 = await container.rehearsal.run_act(branch.id, "第一幕方向", model="test", rounds=1)
    container.rehearsal.commit_act(branch.id, act1.id)
    assert container.timeline.get_branch(branch.id).tip_act_id == act1.id

    act2 = await container.rehearsal.run_act(branch.id, "第二幕方向", model="test", rounds=1)
    container.rehearsal.commit_act(branch.id, act2.id)
    assert container.timeline.lineage(act2.id) == [act1.id, act2.id]

    # 从第一幕开平行线，两条线各自发展
    side = container.timeline.create_branch(channel.id, from_act_id=act1.id, name="番外")
    act2b = await container.rehearsal.run_act(side.id, "另一种走向", model="test", rounds=1)
    container.rehearsal.commit_act(side.id, act2b.id)
    assert container.timeline.lineage(act2b.id) == [act1.id, act2b.id]

    # 剧本导出只含本线的事件与幕
    script_main = container.exporter.export_script(branch.id)
    script_side = container.exporter.export_script(side.id)
    assert act2b.id not in {e.act_id for e in script_main.events}
    assert {e.act_id for e in script_side.events} <= {act1.id, act2b.id}
    assert [a.no for a in script_side.acts] == [1, 2]

    # 模组导出 = 世界层 fact（示例世界种了 6 条）
    module = container.exporter.export_module(channel.world_id)
    assert len(module.facts) == 6


async def test_discard_draft(container: Container, w):
    act = await container.rehearsal.run_act(w.main.id, "会被弃掉的一幕", model="test", rounds=1)
    container.rehearsal.discard_draft(act.id)
    assert container.acts.get_act(act.id) is None
    assert container.screen.list_by_act(act.id) == []
    assert container.channels.list_sub_channels(w.drama.id, act.id) == []
    # 弃掉后可以重新推
    await container.rehearsal.run_act(w.main.id, "重推", model="test", rounds=1)
