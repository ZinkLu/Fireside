"""真实 HTTP / AgentHost / HostedActorAgent / SQLite 路径上的角色输出修复与回滚。"""

import json

import pytest
from fireside_llm.testing import TestProviderControl

API = "/api/v1"
SPEECH = "先把账本交给我。"
ACTION = "她伸手接过账本。"
SPILLED_SPEECH = f'{SPEECH}</speech>\n<parameter name="action">{ACTION}'
CLEAN_OUTPUT = {"speech": SPEECH, "action": ACTION}


@pytest.fixture(autouse=True)
def _reset_provider():
    previous = TestProviderControl.responder("actor_turn")
    TestProviderControl.reset()
    yield
    TestProviderControl.unregister_responder("actor_turn")
    if previous is not None:
        TestProviderControl.register_responder("actor_turn", previous)
    TestProviderControl.reset()


@pytest.fixture()
def scene(client):
    installed = client.post(f"{API}/samples/gray-harbor/install")
    assert installed.status_code == 201, installed.text
    ids = installed.json()
    seats = client.get(f"{API}/channels/{ids['channel_id']}/seats").json()
    seat = next(s for s in seats if s["role"] == "character")
    # 禁用可选的内心独白，以便 requests 精确表达首次输出和唯一一次修复。
    profile = client.put(
        f"{API}/channels/{ids['channel_id']}/agents",
        json={"role": "actor", "seat_id": seat["id"], "monologue": {"mode": "off"}},
    )
    assert profile.status_code == 200, profile.text
    return {**ids, "seat_id": seat["id"]}


def _respond_with(*outputs):
    """只控制离线提供方返回的原始 JSON，生产输出 schema 和实例保持原样。"""
    seen = []

    def respond(messages, seed):
        output = outputs[min(len(seen), len(outputs) - 1)]
        seen.append(output)
        return json.dumps(output, ensure_ascii=False)

    TestProviderControl.register_responder("actor_turn", respond)
    return seen


def _start_run(client, scene, *, rounds=1):
    response = client.post(
        f"{API}/acts/{scene['act_id']}/runs",
        json={"plan": {"phases": [{"rounds": rounds, "seat_order": [scene["seat_id"]]}]}},
    )
    assert response.status_code == 202, response.text
    return response.json()


def _events(client, scene):
    response = client.get(f"{API}/channels/{scene['channel_id']}/screen", params={"branch": scene["branch_id"]})
    assert response.status_code == 200, response.text
    return [event for act in response.json()["acts"] for event in act["events"]]


def _actor_history(run_id):
    return [
        call for call in TestProviderControl.history() if call["run_id"] == run_id and call["purpose"] == "actor_turn"
    ]


def _actor_traces(client, scene, run_id):
    response = client.get(f"{API}/channels/{scene['channel_id']}/agent-traces", params={"run_id": run_id, "limit": 100})
    assert response.status_code == 200, response.text
    return [
        client.get(f"{API}/agent-traces/{trace['id']}").json() for trace in response.json() if trace["role"] == "actor"
    ]


def _actor_usage(client, scene, run_id):
    response = client.get(f"{API}/usage", params={"act": scene["act_id"], "limit": 100})
    assert response.status_code == 200, response.text
    return [
        record
        for record in response.json()["records"]
        if record["run_id"] == run_id and record["purpose"] == "actor_turn"
    ]


def _parts(trace, kind):
    return [part for message in trace["messages"] for part in message["parts"] if part["part_kind"] == kind]


async def _stored_events(container, act_id):
    return await container.repos.events.by_acts([act_id])


@pytest.mark.parametrize("action_fields", [{}, {"action": None}, {"action": " \n\t "}])
def test_actor_spill_is_repaired_once_before_saving_events(client, scene, run_waiter, action_fields):
    invalid = {"speech": SPILLED_SPEECH, **action_fields}
    emitted = _respond_with(invalid, CLEAN_OUTPUT)
    run = _start_run(client, scene)
    done = run_waiter(run["id"])
    assert done["status"] == "succeeded", done
    assert emitted == [invalid, CLEAN_OUTPUT]
    history = _actor_history(run["id"])
    assert [call["repair"] for call in history] == [False, True]
    assert all(call["schema"] == "TurnOutput" and call["model"] == "test:default" for call in history)

    events = [event for event in _events(client, scene) if event.get("run_id") == run["id"]]
    assert [(event["kind"], event["text"]) for event in events if event["kind"] in {"speech", "action"}] == [
        ("speech", SPEECH),
        ("action", ACTION),
    ]
    stored = client.portal.call(_stored_events, client.container, scene["act_id"])
    assert [(event.kind, event.content.text) for event in stored if event.kind in {"speech", "action"}] == [
        ("speech", SPEECH),
        ("action", ACTION),
    ]
    assert all("<parameter" not in event.content.text for event in stored)

    traces = _actor_traces(client, scene, run["id"])
    assert len(traces) == 1
    trace = traces[0]
    assert trace["outcome"] == "ok" and trace["requests"] == 2 and not trace["dry_run"]
    assert trace["seat_id"] == scene["seat_id"] and trace["act_id"] == scene["act_id"]
    assert {key: trace["output"][key] for key in CLEAN_OUTPUT} == CLEAN_OUTPUT
    assert len(_parts(trace, "retry-prompt")) == 1
    assert len(_parts(trace, "tool-call")) == 2
    assert SPILLED_SPEECH in json.loads(_parts(trace, "tool-call")[0]["args"])["speech"]

    usage = _actor_usage(client, scene, run["id"])
    assert len(usage) == 1  # 修复请求归于同一次角色调用，不能重复记成两个逻辑调用。
    assert usage[0]["outcome"] == "repaired" and usage[0]["model"] == "test:default"
    assert usage[0]["seat_id"] == scene["seat_id"]
    assert usage[0]["tokens_in"] == trace["tokens_in"] > 0
    assert usage[0]["tokens_out"] == trace["tokens_out"] > 0


def test_repeated_actor_spill_fails_and_rolls_back_prior_turn_but_keeps_trace_and_usage(client, scene, run_waiter):
    baseline = client.post(f"{API}/acts/{scene['act_id']}/narration", json={"text": "推演前，账本已放在桌上。"})
    assert baseline.status_code == 201, baseline.text
    before = _events(client, scene)
    invalid = {"speech": SPILLED_SPEECH, "action": None}
    emitted = _respond_with(CLEAN_OUTPUT, invalid, invalid)
    run = _start_run(client, scene, rounds=2)
    done = run_waiter(run["id"])
    assert done["status"] == "failed", done
    assert done["error"]["code"] == "E_MODEL_OUTPUT_INVALID" and done["error"]["stage"] == "perform"
    assert emitted == [CLEAN_OUTPUT, invalid, invalid]
    assert [call["repair"] for call in _actor_history(run["id"])] == [False, False, True]
    assert _events(client, scene) == before
    stored = client.portal.call(_stored_events, client.container, scene["act_id"])
    assert [event.id for event in stored] == [event["id"] for event in before]
    assert not any(event.run_id == run["id"] for event in stored)

    traces = _actor_traces(client, scene, run["id"])
    assert len(traces) == 2
    ok = next(trace for trace in traces if trace["outcome"] == "ok")
    failed = next(trace for trace in traces if trace["outcome"] == "failed")
    assert ok["requests"] == 1 and ok["output"]["speech"] == SPEECH
    assert failed["requests"] == 2 and failed["output"] is None and not failed["dry_run"]
    assert "E_MODEL_OUTPUT_INVALID" in failed["error"]
    assert len(_parts(failed, "retry-prompt")) == 1
    assert len(_parts(failed, "tool-call")) == 2
    assert all(json.loads(part["args"])["speech"] == SPILLED_SPEECH for part in _parts(failed, "tool-call"))

    usage = _actor_usage(client, scene, run["id"])
    assert sorted(record["outcome"] for record in usage) == ["failed", "ok"]
    assert all(record["tokens_in"] > 0 and record["tokens_out"] > 0 for record in usage)
    failed_usage = next(record for record in usage if record["outcome"] == "failed")
    assert all(failed[key] == failed_usage[key] for key in ("tokens_in", "tokens_out", "cost_usd_micros"))
    assert done["usage"]["calls"] >= len(usage)


def test_human_speech_with_same_marker_is_preserved(client, scene, run_waiter):
    changed = client.patch(f"{API}/seats/{scene['seat_id']}", json={"occupant": {"kind": "human"}})
    assert changed.status_code == 200, changed.text
    run = _start_run(client, scene)
    waiting = run_waiter(run["id"])
    assert waiting["status"] == "awaiting_human", waiting
    sent = client.post(
        f"{API}/runs/{run['id']}/human-turn", json={"seat_id": scene["seat_id"], "speech": SPILLED_SPEECH}
    )
    assert sent.status_code == 200, sent.text
    done = run_waiter(run["id"])
    assert done["status"] == "succeeded", done
    assert [event["text"] for event in _events(client, scene) if event["kind"] == "speech"] == [SPILLED_SPEECH]
    stored = client.portal.call(_stored_events, client.container, scene["act_id"])
    assert [event.content.text for event in stored if event.kind == "speech"] == [SPILLED_SPEECH]
    assert _actor_history(run["id"]) == []
    assert _actor_traces(client, scene, run["id"]) == []
