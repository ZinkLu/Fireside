"""整条链路的离线测试：model='test' 走 pydantic-ai 的 TestModel，不需要 API key。"""

import pytest

from fireside_server.container import Container
from fireside_server.seed import seed_if_empty


@pytest.fixture
def container() -> Container:
    c = Container()
    seed_if_empty(c)
    return c


def _main_branch(c: Container):
    channel = c.channels.list_channels()[0]
    return c.timeline.canon(channel.id), channel


async def test_run_act_produces_messages_and_summary(container: Container):
    branch, channel = _main_branch(container)
    act = await container.rehearsal.run_act(branch.id, "柳先生在酒馆开讲三年前的大火", model="test", rounds=1)
    assert act.summary is not None
    messages = container.screen.list_by_act(channel.id, act.id)
    assert len(messages) == 3  # 三个角色各一轮
    assert not act.committed
    # 有草稿时不允许再推
    with pytest.raises(ValueError):
        await container.rehearsal.run_act(branch.id, "再推一幕", model="test")


async def test_commit_branch_and_export(container: Container):
    branch, channel = _main_branch(container)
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

    # 剧本导出只含本线的事件
    script_main = container.exporter.export_script(branch.id)
    script_side = container.exporter.export_script(side.id)
    main_act_ids = {e.act_id for e in script_main.events}
    assert act2b.id not in main_act_ids
    assert {e.act_id for e in script_side.events} <= {act1.id, act2b.id}

    # 模组导出 = 世界层 fact（示例世界种了 4 条）
    module = container.exporter.export_module(channel.world_id)
    assert len(module.facts) == 4


async def test_discard_draft(container: Container):
    branch, channel = _main_branch(container)
    act = await container.rehearsal.run_act(branch.id, "会被弃掉的一幕", model="test", rounds=1)
    container.rehearsal.discard_draft(act.id)
    assert container.acts.get_act(act.id) is None
    assert container.screen.list_by_act(channel.id, act.id) == []
    # 弃掉后可以重新推
    await container.rehearsal.run_act(branch.id, "重推", model="test", rounds=1)
