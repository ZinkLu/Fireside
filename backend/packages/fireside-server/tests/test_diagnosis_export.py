"""诊断（死设定 / 伏笔悬置 / 事前提醒 / 对照）与导出渲染。"""

from fireside_export import module_html, module_markdown, script_markdown
from fireside_world import Fact, Origin

from fireside_server.container import Container


def _numbered(prompt: str) -> dict[str, int]:
    return {
        line.split("] ", 1)[1].split("（")[0]: int(line[1 : line.index("]")])
        for line in prompt.splitlines()
        if line.startswith("[")
    }


async def _commit(c: Container, branch_id: str, direction: str = "推一幕") -> str:
    act = await c.rehearsal.run_act(branch_id, direction, model="scripted", rounds=1, auto_direct=False)
    c.rehearsal.commit_act(branch_id, act.id)
    return act.id


async def test_idle_facts_count_acts_since_last_reference(container: Container, w, script):
    refs = {"n": 0}

    def summary(prompt: str, _i: str) -> dict:
        refs["n"] += 1
        numbered = _numbered(prompt)
        used = [numbered["秦捕头是当年结案的经手人"]] if refs["n"] == 1 else []
        return {"attainment": "achieved", "deviations": [], "fact_candidates": [], "referenced_facts": used}

    script.on("SummaryOutput", summary)
    act1 = await _commit(container, w.main.id)
    container.wikipedia.add_fact(
        Fact(
            statement="柳先生袖子里藏着一把钥匙",
            world_id=w.drama.world_id,
            origin=Origin.ACTOR,
            channel_id=w.drama.id,
            born_act_id=act1,
        )
    )
    await _commit(container, w.main.id)
    await _commit(container, w.main.id)

    report = container.diagnosis.report(w.main.id)
    assert report.tip_act_no == 3
    dead = {x.fact.statement: x for x in report.dead_settings}
    assert dead["渡口每逢初一封渡，外人进不来也出不去"].idle_acts == 3
    assert "秦捕头是当年结案的经手人" not in dead  # 第 1 幕用到过
    dangling = {x.fact.statement: x for x in report.dangling}
    assert dangling["秦捕头是当年结案的经手人"].idle_acts == 2
    assert dangling["秦捕头是当年结案的经手人"].last_referenced_act_no == 1
    assert dangling["柳先生袖子里藏着一把钥匙"].born_act_no == 1
    assert dangling["柳先生袖子里藏着一把钥匙"].idle_acts == 2


def test_reminders_surface_facts_between_present_characters(container: Container, w):
    container.wikipedia.add_fact(
        Fact(statement="张铁生与秦捕头三年前在火场里动过手", world_id=w.drama.world_id, origin=Origin.DRIVER)
    )
    all_present = container.diagnosis.reminders(w.main.id)
    assert [r.fact.statement for r in all_present] == ["张铁生与秦捕头三年前在火场里动过手"]
    assert all_present[0].characters == ["张铁生", "秦捕头"]
    assert container.diagnosis.reminders(w.main.id, [w.zhang.id, w.liu.id]) == []


async def test_compare_two_branches_counts_differences_and_caches(container: Container, w, script):
    fork = await _commit(container, w.main.id, "共同的第一幕")
    side = container.timeline.create_branch(w.drama.id, from_act_id=fork, name="番外")

    script.on("ActorTurn", lambda p, i: {"action": "拔刀" if "「秦捕头」" in i else "", "dialogue": "……"})
    await _commit(container, w.main.id)
    script.on("ActorTurn", lambda p, i: {"action": "拔出刀来" if "「秦捕头」" in i else "", "dialogue": "……"})
    await _commit(container, side.id)
    await _commit(container, side.id)  # 番外多推一幕

    script.on("MatchOutput", lambda p, i: {"pairs": [{"a": 1, "b": 1}]} if "拔刀" in p else {"pairs": []})
    result = await container.diagnosis.compare(w.main.id, side.id, model="scripted")
    assert result.fork_act_no == 1
    assert [d.depth for d in result.depths] == [1, 2]
    first = result.depths[0]
    assert first.shared == ["秦捕头拔刀"] and first.difference == 0  # 措辞不同，是同一件事
    assert result.depths[1].pending and result.depths[1].act_no_a is None
    assert result.usage.requests == 1

    again = await container.diagnosis.compare(w.main.id, side.id, model="scripted")
    assert again.usage.requests == 0  # 幕不可变，配对结果缓存命中
    assert again.depths[0].shared == ["秦捕头拔刀"]


async def test_compare_final_state_and_fates(container: Container, w, script):
    fork = await _commit(container, w.main.id)
    side = container.timeline.create_branch(w.drama.id, from_act_id=fork, name="番外")
    main2 = await _commit(container, w.main.id)
    side2 = await _commit(container, side.id)
    for act_id, statement in ((main2, "秦捕头死在渡口"), (side2, "秦捕头辞官离镇")):
        container.wikipedia.add_fact(
            Fact(
                statement=statement,
                world_id=w.drama.world_id,
                origin=Origin.ACTOR,
                channel_id=w.drama.id,
                born_act_id=act_id,
            )
        )
    result = await container.diagnosis.compare(w.main.id, side.id, model="scripted")
    assert result.final_only_a == ["秦捕头死在渡口"] and result.final_only_b == ["秦捕头辞官离镇"]
    assert [(f.character, f.only_a, f.only_b) for f in result.fates] == [
        ("秦捕头", ["秦捕头死在渡口"], ["秦捕头辞官离镇"])
    ]


async def test_exports_render_scenes_and_gm_notes(container: Container, w, script):
    script.on("DirectorOutput", {"notes": [{"character": "张铁生", "note": "逼问"}]})
    act = await container.rehearsal.run_act(w.main.id, "开场", model="scripted", rounds=1)
    await container.rehearsal.add_private_segment(act.id, [w.zhang.id, w.liu.id], location="后院", setup="<密谈>")
    container.rehearsal.commit_act(w.main.id, act.id)

    exported = container.exporter.export_script(w.main.id)
    titles = [s.title for s in exported.acts[0].scenes]
    assert titles[0] == "导演提示" and "私下·后院｜张铁生、柳先生" in titles
    md = script_markdown(exported)
    assert "## 第 1 幕" in md and "### 私下·后院｜张铁生、柳先生" in md and "**给张铁生**：逼问" in md

    module = container.exporter.export_module(w.drama.world_id)
    md = module_markdown(module)
    gm = md.split("## GM notes")[1]
    assert "当年的案卷被秦捕头亲手改过" in gm
    assert "当年的案卷被秦捕头亲手改过" not in md.split("## GM notes")[0]
    assert "### 张铁生" in md
    html = module_html(module)
    assert html.startswith("<!doctype html>") and "GM notes" in html
