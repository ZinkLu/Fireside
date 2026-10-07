"""真实 AgentHost / Gateway / MockHTTP / SQLite：失败 trace 仍计入已返回响应的用量。"""

import json

import httpx
import pytest
from fireside_agents import AgentHost
from fireside_agents.application import AgentProfileService, RepoProfileSource, RepoTraceSink
from fireside_agents.contracts import SeatInfo, TurnHints
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llm import CallContext, InMemorySecretsStore, LlmConfig, UsageQuery, build_gateway
from fireside_llm.config import CompatibleEndpoint, ModelDefaults, ModelOverride, ProvidersConfig
from fireside_store import transaction_scope
from fireside_store.orm.session import close_current_session
from fireside_store.testing import make_env, seed

MODEL = "trace-test:deepseek-flash"
INVALID = {"speech": '请等等。</speech>\n<parameter name="action">转身离开'}
VALID = {"speech": "请等等。", "action": "停在门边。"}


class FailingLens:
    def __init__(self, seeded, failure):
        self.seat_id = seeded.seat_ids["张三"]
        self.entity_id = seeded.entity_ids["张三"]
        self.name = "张三"
        self.failure = failure

    async def recent_inner(self, limit=3):
        return []

    async def recall(self, query, limit=6):
        raise self.failure

    async def known_about(self, name, limit=8):
        return []

    async def surroundings(self):
        return "门边。"


@pytest.mark.parametrize(
    ("case", "ledger_fails"),
    [
        ("success", False),
        ("repair_success", False),
        ("repair_failure", False),
        ("tool_failure", False),
        ("tool_cancel", False),
        ("before_cancel", False),
        ("before_model_failure", False),
        ("tool_failure", True),
        ("repair_failure", True),
    ],
)
async def test_trace_uses_finalized_meter_even_when_run_raises(tmp_path, monkeypatch, case, ledger_fails):
    env = await make_env(tmp_path)
    gateway = None
    try:
        seeded = await seed(env)
        seat_id = seeded.seat_ids["张三"]
        async with transaction_scope():
            profile = await (await env.load(AgentProfileService)).upsert_profile(
                seeded.channel_id, role="actor", seat_id=seat_id, tools=["recall"], monologue={"mode": "off"}
            )
        requests = []

        def handle(request):
            assert not write_transaction.get()
            body = json.loads(request.content)
            requests.append(body)
            assert body["thinking"] == {"type": "disabled"}
            if case.startswith("tool_"):
                name, arguments = "recall", {"query": "钥匙"}
            else:
                invalid = case == "repair_failure" or (case == "repair_success" and len(requests) == 1)
                name, arguments = "final_result", INVALID if invalid else VALID
            return httpx.Response(
                200,
                json={
                    "id": f"trace-{len(requests)}",
                    "object": "chat.completion",
                    "created": 0,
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
                    "usage": {"prompt_tokens": 100, "completion_tokens": 7, "total_tokens": 107},
                },
            )

        config = LlmConfig(
            providers=ProvidersConfig(
                compatible=[CompatibleEndpoint(name="trace-test", base_url="https://api.deepseek.com", discover=False)]
            ),
            models={
                MODEL: ModelOverride(
                    provider="openai_compatible:trace-test",
                    model_name="deepseek-flash",
                    capabilities=["tools"],
                    context_window=65536,
                    price_in=1_000_000,
                    price_out=2_000_000,
                    local=False,
                )
            },
        )
        gateway = build_gateway(
            config,
            repos=env.repos,
            transaction=transaction_scope,
            clock=env.clock,
            secrets=InMemorySecretsStore({"trace-test": "offline-test-key"}),
            transport=httpx.MockTransport(handle),
        )
        gateway.router.set_defaults(ModelDefaults(default=MODEL))
        ledger_attempts = []
        record = gateway.ledger.record

        async def persist(rec):
            ledger_attempts.append(rec)
            if ledger_fails:
                raise RuntimeError("synthetic ledger persistence failure")
            await record(rec)

        monkeypatch.setattr(gateway.ledger, "record", persist)
        host = AgentHost(
            gateway, profiles=await env.load(RepoProfileSource), traces=await env.load(RepoTraceSink), skill_roots=()
        )
        actor = await host.actor(seeded.channel_id, seat_id)
        cancelled = case in {"tool_cancel", "before_cancel"}
        primary = (
            DomainError(ErrorCode.E_CANCELLED, "synthetic cancellation")
            if cancelled
            else RuntimeError("synthetic tool failure")
        )

        def cancel_check():
            if case == "before_cancel":
                raise primary

        context = CallContext(
            world_id=seeded.world_id,
            channel_id=seeded.channel_id,
            branch_id=seeded.branch_id,
            act_id=seeded.act_id,
            seat_id=seat_id,
            model_override="missing:model" if case == "before_model_failure" else None,
            cancel_check=cancel_check,
        )
        hints = TurnHints(lens=FailingLens(seeded, primary), dry_run=True)
        seat = SeatInfo(seat_id=seat_id, entity_id=seeded.entity_ids["张三"], name="张三")
        error = None
        result = None
        try:
            result = await actor.take_turn("【本幕】\n#1 [动作·公开] 张三：站在门边。", seat, hints, context)
        except Exception as exc:
            error = exc

        succeeded = case in {"success", "repair_success"}
        if succeeded:
            assert error is None and result.output.model_dump()["speech"] == VALID["speech"]
        elif case == "repair_failure":
            assert isinstance(error, DomainError) and error.code == ErrorCode.E_MODEL_OUTPUT_INVALID
        elif case == "before_model_failure":
            assert isinstance(error, DomainError) and error.code == ErrorCode.E_VALIDATION
            assert error.details["reason"] == "unknown_model"
        else:
            assert error is primary, "计量和账本收尾不得覆盖原工具异常或取消"
        expected_requests = 0 if case.startswith("before_") else (2 if case.startswith("repair_") else 1)
        assert len(requests) == expected_requests
        traces = await env.repos.agent_traces.list(channel_id=seeded.channel_id)
        assert len(traces) == 1
        trace = traces[0]
        assert trace.outcome == ("ok" if succeeded else "cancelled" if cancelled else "failed")
        assert trace.requests == expected_requests
        assert (trace.tokens_in, trace.tokens_out, trace.cost_usd_micros) == (
            100 * expected_requests,
            7 * expected_requests,
            114 * expected_requests,
        )
        assert trace.output == (result.output.model_dump(mode="json") if succeeded else None)
        assert trace.profile_id == profile.id and trace.seat_id == seat_id and trace.dry_run
        stored = await env.repos.usage.list(UsageQuery(channel_id=seeded.channel_id), limit=100)
        if case == "before_model_failure":
            assert ledger_attempts == [] and stored == []  # 尚未创建计量会话，也没发出请求。
        else:
            assert len(ledger_attempts) == 1
            metered = ledger_attempts[0]
            assert (metered.tokens_in, metered.tokens_out, metered.cost_usd_micros) == (
                trace.tokens_in,
                trace.tokens_out,
                trace.cost_usd_micros,
            )
            expected_outcome = "repaired" if case == "repair_success" else trace.outcome
            assert metered.outcome == expected_outcome
            assert stored == ([] if ledger_fails else ledger_attempts)
        assert await env.repos.events.by_acts([seeded.act_id]) == []
    finally:
        if gateway is not None:
            gateway.close()
        await close_current_session()
        await env.db.dispose()
