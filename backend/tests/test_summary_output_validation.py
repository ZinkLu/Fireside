"""HTTP / HostedSummaryAgent / AgentHost / SQLite 上的总结占位修复与失败保留。"""

import json

import pytest
from fireside_agents import AgentHost
from fireside_llm.testing import TestProviderControl
from fireside_rehearsal.agents.hosted import HostedSummaryAgent
from fireside_rehearsal.application.runs import RunExecutor

API = "/api/v1"
STATEMENT = "地下储藏室的铜门已经锁闭。"
REASON = "铜门锁闭会约束之后进入地下储藏室的行动。"
SPEECH = "我听见了铜门的落锁声。"
ACTION = "她停在地下储藏室门外。"


@pytest.fixture(autouse=True)
def _reset_provider():
    previous = {purpose: TestProviderControl.responder(purpose) for purpose in ("summary", "actor_turn")}
    TestProviderControl.reset()
    yield
    for purpose, responder in previous.items():
        TestProviderControl.unregister_responder(purpose)
        if responder is not None:
            TestProviderControl.register_responder(purpose, responder)
    TestProviderControl.reset()


async def _assert_real_summary_path(container):
    executor = await container.load(RunExecutor)
    assert isinstance(executor.summarizer, HostedSummaryAgent)
    assert isinstance(executor.summarizer.host, AgentHost)


@pytest.fixture()
def scene(client):
    installed = client.post(f"{API}/samples/gray-harbor/install")
    assert installed.status_code == 201, installed.text
    ids = installed.json()
    added = client.post(f"{API}/acts/{ids['act_id']}/narration", json={"text": STATEMENT})
    assert added.status_code == 201, added.text
    seats = client.get(f"{API}/channels/{ids['channel_id']}/seats").json()
    seat = next(s for s in seats if s["role"] == "character")
    profile = client.put(
        f"{API}/channels/{ids['channel_id']}/agents",
        json={"role": "actor", "seat_id": seat["id"], "monologue": {"mode": "off"}},
    )
    assert profile.status_code == 200, profile.text
    client.portal.call(_assert_real_summary_path, client.container)
    return {**ids, "source_event_id": added.json()["id"], "seat_id": seat["id"]}


def _output(scene, *, placeholder=False):
    # 有效的真实事件 id：若没有新校验，这个占位确实能进入候选注册路径。
    return {
        "candidates": [
            {
                "statement": "（candidates）" if placeholder else STATEMENT,
                "gate1_reason": "（gate1_reason）" if placeholder else REASON,
                "source_event_ids": [scene["source_event_id"]],
            }
        ]
    }


def _respond_with(*outputs):
    emitted = []

    def respond(messages, seed):
        item = outputs[min(len(emitted), len(outputs) - 1)]
        emitted.append(item)
        return json.dumps(item, ensure_ascii=False)

    TestProviderControl.register_responder("summary", respond)
    return emitted


def _summarize(client, scene):
    response = client.post(f"{API}/acts/{scene['act_id']}/summary")
    assert response.status_code == 202, response.text
    return response.json()["run_id"]


def _detail(client, scene):
    response = client.get(f"{API}/acts/{scene['act_id']}")
    assert response.status_code == 200, response.text
    return response.json()


def _candidates(client, scene):
    response = client.get(f"{API}/acts/{scene['act_id']}/candidates")
    assert response.status_code == 200, response.text
    return response.json()


async def _stored_state(container, act_id):
    return {
        "events": await container.repos.events.by_acts([act_id]),
        "summary": (await container.repos.act_records.get(act_id)).summary,
        "candidates": await container.repos.candidates.list_for_act(act_id),
    }


def _trace_and_usage(client, scene, run_id):
    listed = client.get(f"{API}/channels/{scene['channel_id']}/agent-traces", params={"run_id": run_id, "limit": 100})
    assert listed.status_code == 200, listed.text
    summaries = [trace for trace in listed.json() if trace["purpose"] == "summary"]
    assert len(summaries) == 1
    detail = client.get(f"{API}/agent-traces/{summaries[0]['id']}")
    assert detail.status_code == 200, detail.text
    usage = client.get(f"{API}/usage", params={"act": scene["act_id"], "limit": 100})
    assert usage.status_code == 200, usage.text
    records = [r for r in usage.json()["records"] if r["run_id"] == run_id and r["purpose"] == "summary"]
    assert len(records) == 1  # 两个模型响应属于一个逻辑总结调用。
    return detail.json(), records[0]


def _assert_two_summary_requests(client, scene, run_id, *, success, initial_output):
    history = [c for c in TestProviderControl.history() if c["run_id"] == run_id and c["purpose"] == "summary"]
    assert [c["repair"] for c in history] == [False, True]
    assert all(c["schema"] == "SummaryOut" and c["model"] == "test:default" for c in history)
    trace, usage = _trace_and_usage(client, scene, run_id)
    assert trace["requests"] == 2 and not trace["dry_run"]
    assert trace["outcome"] == ("ok" if success else "failed")
    assert usage["outcome"] == ("repaired" if success else "failed")
    assert usage["tokens_in"] > 0 and usage["tokens_out"] > 0
    assert usage["tokens_in"] == trace["tokens_in"]
    assert usage["tokens_out"] == trace["tokens_out"]
    assert usage["cost_usd_micros"] == trace["cost_usd_micros"]
    parts = [part for message in trace["messages"] for part in message["parts"]]
    assert sum(part["part_kind"] == "retry-prompt" for part in parts) == 1
    calls = [part for part in parts if part["part_kind"] == "tool-call"]
    assert len(calls) == 2
    assert json.loads(calls[0]["args"]) == initial_output
    if not success:
        assert json.loads(calls[1]["args"]) == initial_output
    return trace, usage


def test_placeholder_summary_repairs_once_and_only_registers_valid_candidate(client, scene, run_waiter):
    invalid, valid = _output(scene, placeholder=True), _output(scene)
    emitted = _respond_with(invalid, valid)
    run_id = _summarize(client, scene)
    done = run_waiter(run_id)
    assert done["status"] == "succeeded", done
    assert emitted == [invalid, valid]
    candidates = _candidates(client, scene)
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate["statement"] == STATEMENT and candidate["gate1_reason"] == REASON
    assert candidate["source_event_ids"] == [scene["source_event_id"]]
    assert candidate["status"] == "pending"
    detail = _detail(client, scene)
    assert [c["statement"] for c in detail["record"]["summary"]["candidates"]] == [STATEMENT]
    state = client.portal.call(_stored_state, client.container, scene["act_id"])
    assert [c.statement for c in state["candidates"]] == [STATEMENT]
    assert [c.statement for c in state["summary"].candidates] == [STATEMENT]
    trace, _usage = _assert_two_summary_requests(client, scene, run_id, success=True, initial_output=invalid)
    assert trace["output"]["candidates"][0]["statement"] == STATEMENT


def test_placeholder_summary_can_repair_to_no_candidates_without_inventing_facts(client, scene, run_waiter):
    invalid, empty = _output(scene, placeholder=True), {"candidates": []}
    emitted = _respond_with(invalid, empty)
    run_id = _summarize(client, scene)
    done = run_waiter(run_id)
    assert done["status"] == "succeeded", done
    assert emitted == [invalid, empty]
    assert _candidates(client, scene) == []
    assert _detail(client, scene)["record"]["summary"]["candidates"] == []
    trace, _usage = _assert_two_summary_requests(client, scene, run_id, success=True, initial_output=invalid)
    assert trace["output"]["candidates"] == []


@pytest.mark.parametrize("perform_first", [False, True], ids=["summary-only", "new-performance"])
def test_repeated_summary_placeholder_preserves_events_old_summary_candidates_and_audit(
    client,
    scene,
    run_waiter,
    perform_first,
):
    valid = _output(scene)
    _respond_with(valid)
    old_run_id = _summarize(client, scene)
    assert run_waiter(old_run_id)["status"] == "succeeded"
    before = client.portal.call(_stored_state, client.container, scene["act_id"])
    before_summary = _detail(client, scene)["record"]["summary"]
    before_candidates = _candidates(client, scene)
    assert len(before_candidates) == 1 and before_candidates[0]["status"] == "pending"

    invalid = _output(scene, placeholder=True)
    emitted = _respond_with(invalid, invalid)
    if perform_first:
        TestProviderControl.register_responder(
            "actor_turn",
            lambda _messages, _seed: json.dumps({"speech": SPEECH, "action": ACTION}, ensure_ascii=False),
        )
        started = client.post(
            f"{API}/acts/{scene['act_id']}/runs",
            json={"plan": {"phases": [{"rounds": 1, "seat_order": [scene["seat_id"]]}]}},
        )
        assert started.status_code == 202, started.text
        run_id = started.json()["id"]
    else:
        run_id = _summarize(client, scene)
    done = run_waiter(run_id)
    assert done["status"] == "failed", done
    assert done["error"]["code"] == "E_MODEL_OUTPUT_INVALID" and done["error"]["stage"] == "summary"
    assert emitted == [invalid, invalid]
    assert _detail(client, scene)["record"]["summary"] == before_summary
    assert _candidates(client, scene) == before_candidates
    after = client.portal.call(_stored_state, client.container, scene["act_id"])
    assert after["summary"] == before["summary"]
    assert after["candidates"] == before["candidates"]
    assert {event.id: event for event in before["events"]}.items() <= {
        event.id: event for event in after["events"]
    }.items()
    if perform_first:
        performed = [event for event in after["events"] if event.run_id == run_id]
        assert [(e.kind, e.content.text) for e in performed if e.kind in ("speech", "action")] == [
            ("speech", SPEECH),
            ("action", ACTION),
        ]  # D-033：总结失败保留本次演出产生的事件。
    else:
        assert after["events"] == before["events"]
    trace, usage = _assert_two_summary_requests(client, scene, run_id, success=False, initial_output=invalid)
    assert trace["output"] is None and "E_MODEL_OUTPUT_INVALID" in trace["error"]
    assert done["usage"]["calls"] >= 1
    assert usage["run_id"] != old_run_id
