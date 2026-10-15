"""AC-AGT-01..08（design/10-backend/20-agents.md §7）：Agent 实例、内心独白、档案、试调用、调用记录。"""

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


def _author_seat(e):
    a = e.get("author") or {}
    return a.get("seat_id") if isinstance(a, dict) else e.get("author_seat_id")


async def _hydrate(c, seat_id, act_id):
    from fireside_memory import Budget

    hydration = await c.hydration()
    return await hydration.hydrate(seat_id, act_id, None, Budget(model_id="test:default", context_window=200000), None)


def test_inner_monologue_events_private_to_seat(client, sample, run_waiter):  # AC-AGT-01 / 02
    run = client.post(f"{API}/acts/{sample['act_id']}/runs").json()
    assert run_waiter(run["id"])["status"] == "succeeded"
    events = _events(client, sample["channel_id"], sample["branch_id"])
    inner = [e for e in events if e["kind"] == "inner_monologue"]
    assert inner, "离线模型的 on_demand 档案应当每个 agent 回合想一次"
    # 每条独白都紧挨在同一席位的言行之前，受众只有它自己
    for e in inner:
        assert e["audience_seat_ids"] == [_author_seat(e)]
    seats = _seats(client, sample["channel_id"])
    for s in seats:
        mine = _events(client, sample["channel_id"], sample["branch_id"], as_seat=s["id"])
        others = [e for e in mine if e["kind"] == "inner_monologue" and _author_seat(e) != s["id"]]
        assert others == [], "角色视图里不该出现别人的念头（INV-1）"
    # 另一席位的 hydrate 文本不含他人独白
    a, b = seats[0], seats[1]
    a_thoughts = {e["text"] for e in inner if _author_seat(e) == a["id"]}
    c = client.container
    ctx = client.portal.call(_hydrate, c, b["id"], sample["act_id"])
    # 离线脚本池里念头文本会重复，所以按出处断言：B 的上下文里的念头只来自 B 自己的事件
    b_thoughts = [e["text"] for e in inner if _author_seat(e) == b["id"]]
    assert all(t in b_thoughts for t in ctx.inner_thoughts)
    assert not [e for e in ctx.recent_raw_events if e.kind == "inner_monologue"]
    assert a_thoughts  # A 确实想过


def test_inner_thoughts_carry_over_and_rollback(client, sample, run_waiter):  # AC-AGT-03 / 04
    run = client.post(f"{API}/acts/{sample['act_id']}/runs").json()
    assert run_waiter(run["id"])["status"] == "succeeded"
    seat = _seats(client, sample["channel_id"])[0]
    events = _events(client, sample["channel_id"], sample["branch_id"])
    mine = [e["text"] for e in events if e["kind"] == "inner_monologue" and _author_seat(e) == seat["id"]]
    assert mine
    c = client.container
    ctx = client.portal.call(_hydrate, c, seat["id"], sample["act_id"])
    assert ctx.inner_thoughts and ctx.inner_thoughts[-1] == mine[-1]
    assert "【我心里想过】" in ctx.as_text()
    # 推演失败回滚：独白随本 run 一起消失，调用记录保留
    traces_before = client.get(f"{API}/channels/{sample['channel_id']}/agent-traces", params={"limit": 500}).json()
    TestProviderControl.fail_on_call(TestProviderControl.call_count() + 6)  # 第二次 run 的第 6 次调用
    run2 = client.post(f"{API}/acts/{sample['act_id']}/runs").json()
    done = run_waiter(run2["id"])
    assert done["status"] == "failed"
    after = _events(client, sample["channel_id"], sample["branch_id"])
    assert not [e for e in after if e.get("run_id") == run2["id"]]
    traces = client.get(f"{API}/channels/{sample['channel_id']}/agent-traces", params={"run_id": run2["id"]}).json()
    assert traces, "失败的 run 也留下调用记录"
    assert len(client.get(f"{API}/channels/{sample['channel_id']}/agent-traces", params={"limit": 500}).json()) > len(
        traces_before
    )


def test_thinking_disabled_on_every_request(client, sample, run_waiter, monkeypatch):  # AC-AGT-05
    from fireside_llm import _pai

    seen = []
    original = _pai.MeteredModel.request

    async def spy(self, messages, model_settings, params):
        resp = await original(self, messages, model_settings, params)
        seen.append(self.metering.settings.get("thinking"))
        return resp

    monkeypatch.setattr(_pai.MeteredModel, "request", spy)
    run = client.post(f"{API}/acts/{sample['act_id']}/runs").json()
    assert run_waiter(run["id"])["status"] == "succeeded"
    assert seen and all(v is False for v in seen)


def test_profile_validation_and_upsert(client, sample):  # AC-AGT-06
    cid = sample["channel_id"]
    seat = _seats(client, cid)[0]
    profiles = client.get(f"{API}/channels/{cid}/agents").json()
    roles = {p["role"] for p in profiles}
    assert roles == {"actor", "director", "narrator", "summarizer", "direction_assistant", "driver"}
    assert all(not p["persisted"] for p in profiles)
    bad = client.put(
        f"{API}/channels/{cid}/agents", json={"role": "actor", "seat_id": seat["id"], "tools": ["search_facts"]}
    )
    assert bad.status_code == 400 and bad.json()["code"] == "E_VALIDATION"
    unknown = client.put(f"{API}/channels/{cid}/agents", json={"role": "director", "tools": ["nope"]})
    assert unknown.status_code == 400
    ok = client.put(
        f"{API}/channels/{cid}/agents",
        json={
            "role": "actor",
            "seat_id": seat["id"],
            "worldview": "人都是为利而来",
            "style": "冷，短句",
            "monologue": {"mode": "every_turn", "max_chars": 80},
        },
    )
    assert ok.status_code == 200, ok.text
    p = ok.json()
    assert p["persisted"] and p["version"] == 1 and "inner_monologue" not in p["effective_tools"]
    again = client.put(f"{API}/channels/{cid}/agents", json={"role": "actor", "seat_id": seat["id"], "style": "更冷"})
    assert again.json()["version"] == 2 and again.json()["worldview"] == "人都是为利而来"
    reset = client.delete(f"{API}/channels/{cid}/agents/{p['id']}")
    assert reset.status_code == 200 and not reset.json()["persisted"]


def test_invoke_dry_run_writes_trace_not_events(client, sample):  # AC-AGT-07
    cid = sample["channel_id"]
    seat = _seats(client, cid)[0]
    before = _events(client, cid, sample["branch_id"])
    r = client.post(f"{API}/channels/{cid}/agents/invoke", json={"seat_id": seat["id"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["inner_monologues"] and (body["output"]["speech"] or body["output"]["action"])
    assert body["trace"]["dry_run"] and [t["name"] for t in body["trace"]["tool_calls"]] == ["inner_monologue"]
    assert _events(client, cid, sample["branch_id"]) == before
    full = client.get(f"{API}/agent-traces/{body['trace']['id']}").json()
    assert full["messages"] and full["output"]
    assert not any(p.get("part_kind") == "thinking" for m in full["messages"] for p in m.get("parts", []))


def test_trace_records_context_sections(client, sample, run_waiter):  # AC-AGT-12：演出记录能看到上下文怎么拼
    cid = sample["channel_id"]
    seat = _seats(client, cid)[0]
    r = client.post(f"{API}/channels/{cid}/agents/invoke", json={"seat_id": seat["id"]}).json()
    full = client.get(f"{API}/agent-traces/{r['trace']['id']}").json()
    ctx = full["context"]
    assert ctx, "试演的调用记录应带上下文构建记录"
    titles = [s["title"] for s in ctx["sections"]]
    assert titles[0] == "档案" and "本幕" in titles and "我知道的" in titles
    # 区块与发给模型的文本同源：第一条 user prompt 以「【档案】+ 档案区块」开头（roles.take_turn 的拼装顺序）
    initial: list[str] = []
    for m in full["messages"]:
        if m["kind"] == "response":
            break
        initial.extend(p["content"] for p in m["parts"] if p["part_kind"] == "user-prompt")
    first = ctx["sections"][0]
    assert initial and initial[0].startswith(f"【{first['title']}】\n{first['text']}")
    # 推演（非试演）同样带上下文构建记录
    run = client.post(f"{API}/acts/{sample['act_id']}/runs").json()
    assert run_waiter(run["id"])["status"] == "succeeded"
    traces = client.get(
        f"{API}/channels/{cid}/agent-traces", params={"run_id": run["id"], "seat_id": seat["id"]}
    ).json()
    assert traces
    detail = client.get(f"{API}/agent-traces/{traces[0]['id']}").json()
    assert detail["context"] and detail["context"]["sections"]


def test_every_turn_monologue_without_tool_support(client, sample, run_waiter):  # AC-AGT-08
    cid = sample["channel_id"]
    seat = _seats(client, cid)[0]
    client.put(
        f"{API}/channels/{cid}/agents",
        json={"role": "actor", "seat_id": seat["id"], "monologue": {"mode": "every_turn", "max_chars": 60}},
    )
    # 去掉 test 模型的 tools 能力：实例不会拿到任何工具，独白只能由系统先想
    c = client.container
    spec = c.gateway.catalog.get("test:default")
    from dataclasses import replace

    c.gateway.catalog._specs["test:default"] = replace(spec, capabilities=frozenset({"json_schema"}))
    try:
        r = client.post(f"{API}/channels/{cid}/agents/invoke", json={"seat_id": seat["id"]}).json()
    finally:
        c.gateway.catalog._specs["test:default"] = spec
    assert len(r["inner_monologues"]) == 1 and len(r["inner_monologues"][0]) <= 60
    assert r["trace"]["tool_calls"] == []


def test_templates_and_model_defaults(client, sample, monkeypatch):  # D-057：llm 只管提供方与密钥，模型在 Agent 上选
    import fireside_server.routers.agents as agents_router
    from fireside_agents import LoopStatus

    async def fake_probe(name, gateway):  # 不跑本机命令行
        return LoopStatus(installed=True, ready=True, detail=name)

    monkeypatch.setattr(agents_router, "probe_loop", fake_probe)
    cid = sample["channel_id"]
    seat = _seats(client, cid)[0]
    # 缺省模型：test 模式下强制 test:default，设置页仍能存
    d = client.get(f"{API}/settings/model-defaults").json()
    assert d["forced"] == "test:default" and d["configured"] == {"default": "", "cheap": "", "embed": ""}
    assert client.put(f"{API}/settings/model-defaults", json={"default": "nobody:x"}).status_code == 400
    saved = client.put(f"{API}/settings/model-defaults", json={"default": "test:default", "cheap": "", "embed": ""})
    assert saved.status_code == 200 and saved.json()["configured"]["default"] == "test:default"
    # 角色模板：每个角色一份，带可选技能清单
    templates = {t["role"]: t for t in client.get(f"{API}/agent-templates").json()}
    assert set(templates) == {
        "actor",
        "director",
        "narrator",
        "summarizer",
        "direction_assistant",
        "driver",
        "authoring_assistant",
    }
    assert templates["actor"]["harness"]["spill"] and templates["actor"]["harness"]["compact"]
    loops = {item["name"]: item for item in client.get(f"{API}/agent-loops").json()}
    assert set(loops) == {"pydantic_ai", "claude_sdk", "codex", "kimi_code", "opencode"}
    assert loops["pydantic_ai"]["available"] and loops["pydantic_ai"]["extra"] is None
    assert loops["claude_sdk"]["extra"] == "fireside-agents[claude]"
    assert (loops["kimi_code"]["command"], loops["opencode"]["command"]) == ("kimi", "opencode")
    assert loops["opencode"]["model_format"].startswith("opencode:") and loops["pydantic_ai"]["model_format"] is None
    # 外部 harness 自己解析的模型 id 能存进模板（网关目录不认识它们，但不报「认不出」）
    kimi = client.put(f"{API}/agent-templates/actor", json={"model": "kimi:kimi-code/k3"})
    assert kimi.status_code == 200 and kimi.json()["model"] == "kimi:kimi-code/k3"
    assert client.put(f"{API}/agent-templates/actor", json={"model": "nobody:x"}).status_code == 400
    assert client.put(f"{API}/agent-templates/actor", json={"model": ""}).status_code == 200
    selected = client.put(f"{API}/agent-templates/actor", json={"loop": "pydantic_ai"})
    assert selected.status_code == 200 and selected.json()["loop"] == "pydantic_ai"
    cleared = client.put(f"{API}/agent-templates/actor", json={"loop": ""})
    assert cleared.status_code == 200 and cleared.json()["loop"] is None
    # 创作助手只有模板（模型与系统提示词）：没有工具、技能与命门幕模型，也没有剧本档案
    assistant = templates["authoring_assistant"]
    assert assistant["effective_tools"] == [] and assistant["skills_available"] == []
    assert client.put(f"{API}/agent-templates/authoring_assistant", json={"tools": ["search_facts"]}).status_code == 400
    assert (
        client.put(f"{API}/agent-templates/authoring_assistant", json={"key_act_model": "test:default"}).status_code
        == 400
    )
    assert client.put(f"{API}/agent-templates/authoring_assistant", json={"loop": "codex"}).status_code == 200
    assert "authoring_assistant" not in {a["role"] for a in client.get(f"{API}/channels/{cid}/agents").json()}
    assert client.put(f"{API}/channels/{cid}/agents", json={"role": "authoring_assistant"}).status_code in (400, 422)
    t = client.put(
        f"{API}/agent-templates/actor",
        json={"model": "test:default", "system_prompt": "所有角色都说短句。", "harness": {"spill_over_chars": 4000}},
    )
    assert t.status_code == 200, t.text
    assert t.json()["harness"]["spill_over_chars"] == 4000 and t.json()["harness"]["skills"]
    t2 = client.put(  # 前端的空数字框发 null：不改这一项
        f"{API}/agent-templates/actor",
        json={"harness": {"spill_over_chars": None, "skill_names": ["subtext"], "compact": False}},
    )
    assert t2.status_code == 200, t2.text
    h = t2.json()["harness"]
    assert h["spill_over_chars"] == 4000 and h["skill_names"] == ["subtext"] and not h["compact"]
    t3 = client.put(f"{API}/agent-templates/actor", json={"harness": {"skill_names": None}})
    assert t3.json()["harness"]["skill_names"] is None  # null = 开放全部技能
    assert client.put(f"{API}/agent-templates/actor", json={"tools": ["search_facts"]}).status_code == 400
    # 剧本档案：继承模板的模型与提示词，也能覆盖
    agents = {(a["role"], a["seat_id"]): a for a in client.get(f"{API}/channels/{cid}/agents").json()}
    a = agents[("actor", seat["id"])]
    assert a["effective_model"] == "test:default" and a["model"] is None
    assert "所有角色都说短句。" in a["effective_system_prompt"]
    bad = client.put(f"{API}/channels/{cid}/agents", json={"role": "actor", "seat_id": seat["id"], "model": "nobody:x"})
    assert bad.status_code == 400
    p = client.put(  # 目录外、但提供方认识的模型：可以选（价格未知）
        f"{API}/channels/{cid}/agents", json={"role": "actor", "seat_id": seat["id"], "model": "anthropic:claude-zzz"}
    ).json()
    assert p["model"] == "anthropic:claude-zzz" and p["effective_model"] == "anthropic:claude-zzz"
    back = client.put(f"{API}/channels/{cid}/agents", json={"role": "actor", "seat_id": seat["id"], "model": ""})
    assert back.json()["model"] is None and back.json()["effective_model"] == "test:default"  # 空串 = 回到跟模板
    # 带模板配置照样能试调用
    r = client.post(f"{API}/channels/{cid}/agents/invoke", json={"seat_id": seat["id"]})
    assert r.status_code == 200, r.text
    assert client.delete(f"{API}/agent-templates/actor").json()["system_prompt"] == ""


def test_global_agent_loop_switch(client, monkeypatch):
    """设置页的全局运行引擎：列出可用性与当前引擎；切换立即生效（AgentHost 共用配置）、存进设置、启动时恢复。"""
    import fireside_server.routers.agents as agents_router
    from fireside_agents import LoopStatus
    from fireside_agents.model import default_profile, default_template, EffectiveAgent

    async def fake_probe(name, gateway):  # 不跑本机命令行
        return LoopStatus(installed=True, ready=name != "claude_sdk", auth="login", detail=f"{name} 探测")

    monkeypatch.setattr(agents_router, "probe_loop", fake_probe)
    c = client.container
    loops = {item["name"]: item for item in client.get(f"{API}/agent-loops").json()}
    assert [name for name, item in loops.items() if item["active"]] == ["pydantic_ai"]
    assert loops["codex"]["detail"] == "codex 探测" and loops["claude_sdk"]["ready"] is False

    switched = client.put(f"{API}/settings/agent-loop", json={"loop": "codex"})
    assert switched.status_code == 200
    assert [item["name"] for item in switched.json() if item["active"]] == ["codex"]
    host = client.portal.call(c.agent_host)
    agent = EffectiveAgent(default_template("actor"), default_profile("chn_x", "actor", "seat_x"))
    assert host.loop_name(agent) == "codex"  # 下一次调用起就换引擎

    c.config.agents.loop = "pydantic_ai"  # 模拟重启：配置文件的值 → 存过的设置覆盖
    client.portal.call(agents_router.apply_agent_loop, c)
    assert c.config.agents.loop == "codex"

    assert client.put(f"{API}/settings/agent-loop", json={"loop": "claude_code"}).status_code in (400, 422)
    monkeypatch.setattr(
        agents_router, "missing_requirement", lambda name: "需要先安装可选依赖" if name == "claude_sdk" else None
    )
    refused = client.put(f"{API}/settings/agent-loop", json={"loop": "claude_sdk"})
    assert refused.status_code == 400 and c.config.agents.loop == "codex"  # 没装的引擎不收
    assert client.put(f"{API}/settings/agent-loop", json={"loop": "pydantic_ai"}).status_code == 200


def test_stored_removed_agent_loop_falls_back_to_default(client, caplog):
    """存量设置 agent_loop = antigravity（已移除的引擎）：读不出来当作没有，回到默认引擎并记 warning（AC-TOOL-12）。"""
    import fireside_server.routers.agents as agents_router
    from fireside_store import transaction_scope

    c = client.container

    async def write_raw():
        async with transaction_scope():
            await c.repos.settings.put(agents_router.AGENT_LOOP_KEY, {"loop": "antigravity"})

    client.portal.call(write_raw)
    assert c.config.agents.loop == "pydantic_ai"
    with caplog.at_level("WARNING", logger="fireside_store.repos.settings"):
        client.portal.call(agents_router.apply_agent_loop, c)
    assert c.config.agents.loop == "pydantic_ai"  # 回退默认引擎
    assert any("does not match" in r.getMessage() for r in caplog.records)


def test_config_rejects_removed_agent_loop(tmp_path):
    """config.yaml 写 agents.loop: antigravity（已移除的引擎）：启动即拒绝，报错点名这个名字（AC-TOOL-12）。"""
    from fireside_kernel.errors import ValidationError
    from fireside_server import load_settings

    config = tmp_path / "config.yaml"
    config.write_text("agents:\n  loop: antigravity\n", encoding="utf-8")
    with pytest.raises(ValidationError) as ei:
        load_settings([config], home=tmp_path)
    detail = str(ei.value.details)
    assert "agents.loop" in detail and "antigravity" in detail and "未知的运行引擎" in detail
