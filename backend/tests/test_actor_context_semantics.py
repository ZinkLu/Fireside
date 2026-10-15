"""真实 HTTP 试调用保留演员输入的事件语义与席位可见性；仅使用离线提供方。"""

import pytest
from fireside_agents.contracts import StateDigest
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_llm.testing import TestProviderControl
from fireside_rehearsal.application.cast import RepoCastProvider
from fireside_store import transaction_scope

API = "/api/v1"
SAME_TEXT = "同文校验：黄铜钥匙放在桌心。"
OWN_THOUGHT = "只有本人知道的念头：留意钥匙旁的水痕。"
HIDDEN_TEXTS = (
    "别人的私聊：渡口暗号是绿帆。",
    "别人的导演指令：今晚去旧仓库。",
    "别人的内心独白：那枚印章藏在靴里。",
)


@pytest.fixture(autouse=True)
def _reset_provider():
    TestProviderControl.reset()
    yield
    TestProviderControl.reset()


async def _seed_context(container, sample, seats):
    events = await container.load(ChannelEventService)
    cast = await container.load(RepoCastProvider)
    driver = await container.repos.seats.driver_seat(sample["channel_id"])
    actor, partner, outsider = seats[:3]
    entity = await container.repos.entities.get(actor["entity_id"])
    assert entity is not None
    expected = []

    async def append(kind, author, text, sub=None):
        return await events.append_event(
            cast,
            channel_id=sample["channel_id"],
            act_id=sample["act_id"],
            kind=kind,
            author=author,
            content=Content(text=text),
            sub_channel_id=sub.id if sub else None,
        )

    async def sub_channel(kind, members):
        return await events.ensure_sub_channel(
            cast,
            channel_id=sample["channel_id"],
            act_id=sample["act_id"],
            kind=kind,
            member_seat_ids=members,
        )

    async with transaction_scope():
        for kind, label in (("speech", "台词·公开"), ("action", "动作·公开")):
            event = await append(kind, Author.seat(actor["id"]), SAME_TEXT)
            expected.append(f"#{event.seq} [{label}] {entity.name}：{SAME_TEXT}")

        own_director = await sub_channel("director", (driver.id, actor["id"]))
        event = await append("direction_note", Author.driver(), SAME_TEXT, own_director)
        expected.append(f"#{event.seq} [导演指令·导演沟通] 导演：{SAME_TEXT}")

        own_private = await sub_channel("private", (actor["id"], partner["id"]))
        event = await append("speech", Author.seat(actor["id"]), SAME_TEXT, own_private)
        expected.append(f"#{event.seq} [台词·私下] {entity.name}：{SAME_TEXT}")

        other_private = await sub_channel("private", (partner["id"], outsider["id"]))
        await append("speech", Author.seat(partner["id"]), HIDDEN_TEXTS[0], other_private)
        other_director = await sub_channel("director", (driver.id, outsider["id"]))
        await append("direction_note", Author.driver(), HIDDEN_TEXTS[1], other_director)
        await append("inner_monologue", Author.seat(partner["id"]), HIDDEN_TEXTS[2])
        await append("inner_monologue", Author.seat(actor["id"]), OWN_THOUGHT)
    return expected


def test_actor_initial_trace_keeps_event_kind_scope_order_and_visibility(client):
    installed = client.post(f"{API}/samples/gray-harbor/install")
    assert installed.status_code == 201, installed.text
    sample = installed.json()
    cid = sample["channel_id"]
    seat_response = client.get(f"{API}/channels/{cid}/seats")
    assert seat_response.status_code == 200, seat_response.text
    seats = [seat for seat in seat_response.json() if seat["role"] == "character"]
    expected = client.portal.call(_seed_context, client.container, sample, seats)

    invoked = client.post(f"{API}/channels/{cid}/agents/invoke", json={"seat_id": seats[0]["id"]})
    assert invoked.status_code == 200, invoked.text
    trace_response = client.get(f"{API}/agent-traces/{invoked.json()['trace']['id']}")
    assert trace_response.status_code == 200, trace_response.text
    trace = trace_response.json()
    assert trace["dry_run"] and trace["purpose"] == "actor_turn"

    # 只验首次模型响应之前实际收到的输入，避免工具结果或模型回声伪造上下文证据。
    initial_requests = []
    for message in trace["messages"]:
        if message["kind"] == "response":
            break
        initial_requests.append(message)
    prompts = [
        part["content"]
        for message in initial_requests
        for part in message["parts"]
        if part["part_kind"] == "user-prompt"
    ]
    assert len(prompts) == 1
    prompt = prompts[0]
    assert [line for line in prompt.splitlines() if SAME_TEXT in line] == expected
    assert OWN_THOUGHT in prompt
    assert all(text not in prompt for text in HIDDEN_TEXTS)
    current_act = prompt.split("【本幕】\n", 1)[1]
    assert OWN_THOUGHT not in current_act, "念头保持独立，不能标成台上已发生事件"


async def _seed_departed_actor(container, sample, seats):
    await _seed_context(container, sample, seats)
    events = await container.load(ChannelEventService)
    cast = await container.load(RepoCastProvider)
    names = {}
    for seat in seats:
        entity = await container.repos.entities.get(seat["entity_id"])
        names[seat["id"]] = entity.name
    text = f"{names[seats[0]['id']]}收起黄铜钥匙，走出收文房，沿街向铺子走去。"
    async with transaction_scope():
        departure = await events.append_event(
            cast,
            channel_id=sample["channel_id"],
            act_id=sample["act_id"],
            kind="action",
            author=Author.seat(seats[0]["id"]),
            content=Content(text=text),
        )
    subs = await container.repos.sub_channels.by_act(sample["act_id"], status="open")
    private = next(s for s in subs if s.kind == "private" and seats[0]["id"] in s.member_seat_ids)
    return departure, private, names


def _first_request(trace):
    return next(m for m in trace["messages"] if m["kind"] == "request")


def _user_prompt(request):
    return "\n".join(p["content"] for p in request["parts"] if p["part_kind"] == "user-prompt")


def _assert_roster_scope(text):
    assert "本幕参与角色（登记席位）：" in text
    assert "名单不表示人物当前同处一地，也不表示本次发言的受众。" in text
    assert "人物位置、离场及道具状态依据你可见的最近已发生动作续接" in text
    assert "在场的人：" not in text and "；在场：" not in text


@pytest.mark.parametrize(
    ("entry", "monologue"), (("preview", "on_demand"), ("main", "on_demand"), ("private", "every_turn"))
)
def test_registered_roster_is_not_physical_presence_in_actual_actor_inputs(
    client, run_waiter, monkeypatch, entry, monologue
):
    from fireside_llm import _pai

    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    cid, aid = sample["channel_id"], sample["act_id"]
    seats = [s for s in client.get(f"{API}/channels/{cid}/seats").json() if s["role"] == "character"]
    actor, partner, outsider = seats[:3]
    departure, private, names = client.portal.call(_seed_departed_actor, client.container, sample, seats)
    record_before = client.get(f"{API}/acts/{aid}").json()["record"]
    registered_ids = record_before["present_seat_ids"]
    permissions_before = client.get(f"{API}/channels/{cid}/permissions").json()
    configured = client.put(
        f"{API}/channels/{cid}/agents",
        json={
            "role": "actor",
            "seat_id": actor["id"],
            "tools": ["look_around"],
            "monologue": {"mode": monologue, "max_chars": 80},
        },
    )
    assert configured.status_code == 200, configured.text
    # 只安排离线提供方调用真实工具；不以其固定输出判断叙事连续性。
    monkeypatch.setattr(_pai, "TEST_MODEL_TOOL_PLAN", ("look_around", "inner_monologue"))
    inner_inputs = []
    original = _pai.MeteredModel.request
    original_stream = _pai.MeteredModel.request_stream

    def record_inner(model, messages):
        if model.metering.purpose == "inner_monologue" and model.metering.ctx.seat_id == actor["id"]:
            inner_inputs.append(
                "\n".join(
                    p.content
                    for m in messages
                    for p in m.parts
                    if p.part_kind == "user-prompt" and isinstance(p.content, str)
                )
            )

    async def capture_inner(self, messages, model_settings, params):
        record_inner(self, messages)
        return await original(self, messages, model_settings, params)

    def capture_inner_stream(self, messages, model_settings, params, run_context=None):
        # 演出中的念头边写边显示（D-070），走流式请求
        record_inner(self, messages)
        return original_stream(self, messages, model_settings, params, run_context)

    monkeypatch.setattr(_pai.MeteredModel, "request", capture_inner)
    monkeypatch.setattr(_pai.MeteredModel, "request_stream", capture_inner_stream)
    if entry == "preview":
        response = client.post(f"{API}/channels/{cid}/agents/invoke", json={"seat_id": actor["id"]})
        assert response.status_code == 200, response.text
        trace_id = response.json()["trace"]["id"]
        run_id = None
    else:
        if entry == "private":
            response = client.post(f"{API}/sub-channels/{private.id}/run", json={"rounds": 1})
        else:
            response = client.post(
                f"{API}/acts/{aid}/runs",
                json={"plan": {"phases": [{"scope": "main", "rounds": 1, "seat_order": [actor["id"]]}]}},
            )
        assert response.status_code == 202, response.text
        run_id = response.json()["id"]
        run = run_waiter(run_id)
        assert run["status"] == "succeeded", run
        expected_order = list(private.member_seat_ids) if entry == "private" else [actor["id"]]
        assert run["plan"]["phases"][0]["seat_order"] == expected_order
        traces = client.get(f"{API}/channels/{cid}/agent-traces", params={"run_id": run_id}).json()
        trace_id = next(t["id"] for t in traces if t["purpose"] == "actor_turn" and t["seat_id"] == actor["id"])
        if entry == "main":
            director_id = next(t["id"] for t in traces if t["purpose"] == "director_instruct")
            director_trace = client.get(f"{API}/agent-traces/{director_id}").json()
            _assert_roster_scope(_user_prompt(_first_request(director_trace)))
    trace = client.get(f"{API}/agent-traces/{trace_id}").json()
    initial = _first_request(trace)
    prompt = _user_prompt(initial)
    _assert_roster_scope(prompt)
    roster = next(line for line in prompt.splitlines() if line.startswith("本幕参与角色（登记席位）："))
    assert all(f"{names[sid]}（席位 {sid}）" in roster for sid in registered_ids)
    assert all(s["id"] not in roster for s in seats if s["id"] not in registered_ids)
    assert f"#{departure.seq} [动作·公开] {names[actor['id']]}：{departure.content.text}" in prompt
    assert all(hidden not in prompt for hidden in HIDDEN_TEXTS)
    instructions = initial["instructions"]
    assert "不重置物件位置或人物行动" in instructions
    scope = f"与{names[partner['id']]}的私下谈话中" if entry == "private" else "公开场合"
    assert f"当前交流范围：{scope}" in instructions
    private_rule = "不要申请私下说话。" if entry == "private" else "只能申请，不能自己开"
    assert private_rule in instructions

    look = [t for t in trace["tool_calls"] if t["name"] == "look_around"]
    assert len(look) == 1 and look[0]["args"] == {} and not look[0]["error"]
    tool_returns = [
        p["content"]
        for m in trace["messages"]
        for p in m.get("parts", [])
        if p["part_kind"] == "tool-return" and p["tool_name"] == "look_around"
    ]
    assert tool_returns
    for text in tool_returns:
        _assert_roster_scope(text)
        assert f"当前交流范围：{scope}" in text
        assert all(names[sid] in text for sid in registered_ids)
    assert inner_inputs
    for text in inner_inputs:
        _assert_roster_scope(text)
        assert f"当前交流范围：{scope}" in text
        assert departure.content.text in text and OWN_THOUGHT in text
        assert all(hidden not in text for hidden in HIDDEN_TEXTS)
    assert client.get(f"{API}/acts/{aid}").json()["record"]["present_seat_ids"] == record_before["present_seat_ids"]
    assert client.get(f"{API}/channels/{cid}/permissions").json() == permissions_before
    assert client.get(f"{API}/sub-channels/{private.id}", params={"as_seat": outsider["id"]}).status_code == 403
    screen = client.get(f"{API}/channels/{cid}/screen", params={"branch": sample["branch_id"]}).json()
    events = [e for a in screen["acts"] for e in a["events"]]
    original_departure = next(e for e in events if e["id"] == departure.id)
    assert set(original_departure["audience_seat_ids"]) == set(departure.audience_seat_ids)
    if run_id:
        actions = [e for e in events if e.get("run_id") == run_id and e["kind"] in ("speech", "action")]
        assert actions
        audience = set(private.member_seat_ids) if entry == "private" else set(departure.audience_seat_ids)
        assert all(set(e["audience_seat_ids"]) == audience for e in actions)
    else:
        assert trace["dry_run"] and not any(e.get("run_id") for e in events)


def test_empty_roster_does_not_assert_solitude():
    from fireside_agents.contracts import participating_cast_text

    text = participating_cast_text("")
    assert "未提供" in text and "只有你" not in text
    assert StateDigest().as_text() == ""


async def _install_mock_http_preview(container, handler):
    """只替换出站传输；沿用正式预览、hydrate、角色镜头、AgentHost 与 SQLite 记录。"""
    import httpx
    from fireside_agents import AgentHost
    from fireside_llm import InMemorySecretsStore, LlmConfig, build_gateway
    from fireside_llm.config import CompatibleEndpoint, ModelDefaults, ModelOverride, ProvidersConfig
    from fireside_rehearsal.application.preview import RehearsalPreviewService

    model = "continuity-test:deepseek-flash"
    config = LlmConfig(
        providers=ProvidersConfig(
            compatible=[CompatibleEndpoint(name="continuity-test", base_url="https://api.deepseek.com", discover=False)]
        ),
        models={
            model: ModelOverride(
                provider="openai_compatible:continuity-test",
                model_name="deepseek-flash",
                capabilities=["tools"],
                context_window=65536,
                local=False,
            )
        },
    )
    gateway = build_gateway(
        config,
        repos=container.repos,
        transaction=transaction_scope,
        clock=container.clock,
        secrets=InMemorySecretsStore({"continuity-test": "offline-test-key"}),
        transport=httpx.MockTransport(handler),
    )
    gateway.router.set_defaults(ModelDefaults(default=model))
    preview = await container.load(RehearsalPreviewService)
    host = preview.host
    preview.gateway = gateway
    preview.host = AgentHost(
        gateway,
        profiles=host.profiles,
        templates=host.templates,
        traces=host.traces,
        config=host.config,
        skill_roots=host.skill_roots,
    )
    return gateway


@pytest.mark.parametrize("mode", ["every_turn", "on_demand"])
def test_inner_thoughts_and_tool_topic_are_not_new_events_on_actual_http(client, mode):
    import json

    import httpx

    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    cid = sample["channel_id"]
    seats = [s for s in client.get(f"{API}/channels/{cid}/seats").json() if s["role"] == "character"]
    actor = seats[0]
    departure, _private, names = client.portal.call(_seed_departed_actor, client.container, sample, seats)
    worldview = "人都爱借规矩困住我。"
    topic = "王五又把我按回案边，我该怎么办？"
    thought = "我总觉得又被规矩按回案边了，可那只是我的顾虑。"
    configured = client.put(
        f"{API}/channels/{cid}/agents",
        json={
            "role": "actor",
            "seat_id": actor["id"],
            "worldview": worldview,
            "style": "短句，口语。",
            "tools": ["look_around"],
            "monologue": {"mode": mode, "max_chars": 100},
        },
    )
    assert configured.status_code == 200, configured.text
    before = client.get(f"{API}/channels/{cid}/screen", params={"branch": sample["branch_id"]}).json()
    requests = []
    purposes = []

    def handle(request):
        body = json.loads(request.content)
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        functions = {t["function"]["name"]: t["function"] for t in body["tools"]}
        output = functions["final_result"]["parameters"]["properties"]
        purpose = "inner" if "text" in output else "actor"
        requests.append(body)
        purposes.append(purpose)
        if purpose == "inner":
            name, arguments = "final_result", {"text": thought}
        elif mode == "on_demand" and purposes.count("actor") == 1:
            name, arguments = "inner_monologue", {"about": topic}
        else:
            name, arguments = "final_result", {"speech": "先沿街走，想清楚再说。"}
        return httpx.Response(
            200,
            json={
                "id": f"offline-{len(requests)}",
                "object": "chat.completion",
                "created": 1700000000,
                "model": "deepseek-flash",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": f"call-{len(requests)}",
                                    "type": "function",
                                    "function": {"name": name, "arguments": json.dumps(arguments)},
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 30, "completion_tokens": 10, "total_tokens": 40},
            },
        )

    gateway = client.portal.call(_install_mock_http_preview, client.container, handle)
    try:
        response = client.post(f"{API}/channels/{cid}/agents/invoke", json={"seat_id": actor["id"]})
        assert response.status_code == 200, response.text
        result = response.json()
        assert purposes == (["inner", "actor"] if mode == "every_turn" else ["actor", "inner", "actor"])
        assert result["inner_monologues"] == [thought], "主观比喻不删除、不改写为客观状态"
        trace = client.get(f"{API}/agent-traces/{result['trace']['id']}").json()
        assert len(trace["tool_calls"]) == (1 if mode == "on_demand" else 0)
        if mode == "on_demand":
            assert trace["tool_calls"][0]["args"] == {"about": topic}
        event_line = f"#{departure.seq} [动作·公开] {names[actor['id']]}：{departure.content.text}"
        for purpose, body in zip(purposes, requests, strict=True):
            messages = body["messages"]
            systems = "\n".join(m["content"] for m in messages if m["role"] == "system")
            users = "\n".join(m["content"] for m in messages if m["role"] == "user")
            assert event_line in users and OWN_THOUGHT in users
            assert "[导演指令·导演沟通] 导演：" + SAME_TEXT in users
            assert all(hidden not in users for hidden in HIDDEN_TEXTS)
            assert worldview in systems and "短句，口语。" in systems
            assert body["thinking"] == {"type": "disabled"}
            if purpose == "inner":
                assert "可见事件中标为动作的内容是已经发生的经过" in systems
                assert "导演指令、思考话题和既有独白不代表新事件已经发生" in systems
                assert "可以猜测、误解或用心理比喻表达感受" in systems
                assert "不要把它们写成已核实的经过" in systems
                assert "你之前心里想过：\n- " + OWN_THOUGHT in users
                expected_topic = topic if mode == "on_demand" else "此刻"
                assert users.endswith("思考话题（不作为新增事件证据）：" + expected_topic)
            else:
                assert "独白只是念头，包括猜测、误解和心理比喻" in systems
                assert "不能仅凭念头改变已经发生的动作、人物位置或物件状态" in systems
        final = requests[-1]["messages"]
        assert any(thought in (m.get("content") or "") for m in final)
        usage = client.get(f"{API}/usage", params={"act": sample["act_id"], "limit": 100}).json()["records"]
        assert sorted(row["purpose"] for row in usage) == ["actor_turn", "inner_monologue"]
        assert all(row["outcome"] == "ok" for row in usage)
        assert sum(row["tokens_in"] for row in usage) == 30 * len(requests)
        after = client.get(f"{API}/channels/{cid}/screen", params={"branch": sample["branch_id"]}).json()
        assert after == before, "只试调用，不把话题、念头或模型响应写为新事件"
    finally:
        gateway.close()
