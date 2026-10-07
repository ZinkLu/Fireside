"""真实离线 12 幕观测：固定对照、全文出处、整张账本与连续可见对话。"""

import json
from collections import Counter
from pathlib import Path

import pytest
from fireside_cli.bench import run_bench, run_foundation
from fireside_kernel.errors import DomainError
from fireside_llm import UsageQuery
from fireside_server import Container, load_settings


def test_report_names_preserve_dotted_model_and_do_not_collide_within_a_second(tmp_path, monkeypatch):
    from fireside_cli.bench import _write_report

    monkeypatch.setattr("fireside_cli.bench.time.strftime", lambda _: "20261006-000001")
    report = {"meta": {"spec": {}, "models_used": ["openai:gpt-4.1"]}, "metrics": {}, "usage": {}, "artifacts": {}}
    first = _write_report(tmp_path, "foundation", report)
    second = _write_report(tmp_path, "foundation", report)
    assert len(set(first + second)) == 4
    assert all(Path(path).is_file() for path in first + second)
    assert all(Path(path).name.startswith("20261006-000001-foundation-openai-gpt-4.1-") for path in first + second)


async def test_foundation_12_acts_is_controlled_reproducible_and_full_ledger(tmp_path):
    c = Container(load_settings([], home=tmp_path / "home", overrides={"model": "test", "memory": {"prewarm": True}}))
    await c.start()
    try:
        report = await run_foundation(
            c,
            sample="gray-harbor",
            acts=12,
            fork_at=3,
            budget_usd_micros=5_000_000,
            out_dir=tmp_path / "reports",
            confirm=True,
        )
        assert report["truncated"] is False
        assert report["meta"]["offline"] is True
        assert report["meta"]["spec"]["memory_prewarm"] is False and c.config.memory.prewarm is True
        assert [d["axis_value"] for d in report["meta"]["divergence"]] == ["说了", "没说"]
        branch_a, branch_b = report["artifacts"]["branch_ids"]
        a = [a for a in report["raw"]["acts"] if a["branch_id"] == branch_a]
        b = [a for a in report["raw"]["acts"] if a["branch_id"] == branch_b]
        assert [a["depth"] for a in a] == list(range(1, 13))
        assert [a["depth"] for a in b] == list(range(4, 13))
        fork_a = await c.repos.acts.get(a[3]["act_id"])
        fork_b = await c.repos.acts.get(b[0]["act_id"])
        assert fork_a.parent_act_id == fork_b.parent_act_id == report["metrics"]["fork_act_id"]
        assert a[3]["actual_direction"] != b[0]["actual_direction"]
        assert a[4]["actual_direction"] == b[1]["actual_direction"]
        for row in (a[3], b[0]):
            record = await c.repos.act_records.get(row["act_id"])
            assert record.direction.axis == "information"
        total = await c.repos.usage.aggregate(UsageQuery())
        assert total.calls == report["usage"]["calls"] == len(report["ledger"])
        assert total.tokens_in == report["usage"]["tokens_in"]
        assert total.cost_usd_micros == report["usage"]["cost_usd_micros"]
        assert all(r["world_id"] and r["channel_id"] for r in report["ledger"])
        assert any(r["purpose"] == "embed" for r in report["ledger"])
        # 压缩也记为 distill；先确认实际命中两种用途，避免错写名称后 all([]) 空通过。
        memory_rows = [r for r in report["ledger"] if r["purpose"] in {"distill", "monologue"}]
        assert {r["purpose"] for r in memory_rows} == {"distill", "monologue"}
        assert all(r["run_id"] for r in memory_rows)
        assert report["metrics"]["early_fact_recall"]
        assert len(report["metrics"]["intra_over_inter"]) == 21
        assert len(report["metrics"]["hydration_tokens"]) == len(report["raw"]["turns"]) == 168
        assert all(t["tokens_in"] is not None for t in report["metrics"]["hydration_tokens"])
        assert all(1 <= t["depth"] <= 12 for t in report["metrics"]["hydration_tokens"])
        assert all(t["context_text"] for t in report["raw"]["turns"])
        persisted = json.loads(Path(report["files"][0]).read_text())
        assert isinstance(persisted["raw"]["acts"][0]["direction"], dict)
        assert persisted["raw"]["acts"][0]["events"][0]["content"]["text"]
        markdown = Path(report["files"][1]).read_text()
        assert "结论" not in markdown and "通过" not in markdown and "评分" not in markdown
    finally:
        await c.shutdown()


async def test_summary_failure_retains_failed_turn_metrics_and_writes_truncated_report(tmp_path, monkeypatch):
    from fireside_kernel.errors import ErrorCode

    c = Container(
        load_settings(
            [],
            home=tmp_path / "home",
            overrides={
                "model": "test",
                "llm": {"models": {"test:default": {"price_in": 1_000_000, "price_out": 2_000_000}}},
            },
        )
    )
    await c.start()
    try:
        executor = await c.run_executor()
        summarize = executor.summarizer.summarize
        calls = 0

        async def fail_second_summary(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise DomainError(ErrorCode.E_MODEL_OUTPUT_INVALID, "offline injected summary failure")
            return await summarize(*args, **kwargs)

        monkeypatch.setattr(executor.summarizer, "summarize", fail_second_summary)
        report = await run_foundation(
            c,
            sample="gray-harbor",
            acts=4,
            fork_at=2,
            budget_usd_micros=5_000_000,
            out_dir=tmp_path / "reports",
            confirm=True,
        )
        assert report["truncated"] is True
        assert len(report["raw"]["acts"]) == 1  # 仅首幕已定稿。
        tasks = report["raw"]["tasks"]
        assert [task["status"] for task in tasks] == ["succeeded", "failed"]
        failed = await c.repos.runs.get(tasks[-1]["run_ids"][0])
        assert failed.error.stage == "summary" and failed.error.code == "E_MODEL_OUTPUT_INVALID"
        assert failed.usage.cost_usd_micros > 0
        turns = report["raw"]["turns"]
        metrics = report["metrics"]["hydration_tokens"]
        assert len(turns) == len(metrics) == 16
        failed_metrics = [row for row in metrics if row["act_id"] == failed.act_id]
        assert len(failed_metrics) == 8
        assert {row["depth"] for row in failed_metrics} == {2}
        assert all(row["tokens_in"] is not None for row in failed_metrics)
        assert any(row["run_id"] == failed.id for row in report["ledger"])
        total = await c.repos.usage.aggregate(UsageQuery())
        assert total.calls == report["usage"]["calls"] == len(report["ledger"])
        assert total.cost_usd_micros == report["usage"]["cost_usd_micros"]
        persisted = json.loads(Path(report["files"][0]).read_text())
        assert persisted["truncated"] is True
        assert len(persisted["metrics"]["hydration_tokens"]) == 16
        assert all(Path(path).is_file() for path in report["files"])
    finally:
        await c.shutdown()


async def test_hydration_fidelity_same_12_directions_seat_private_full_transcript(tmp_path):
    c = Container(load_settings([], home=tmp_path / "home", overrides={"model": "test", "memory": {"prewarm": False}}))
    await c.start()
    try:
        original = (await c.run_executor()).hydration
        report = await run_bench(
            c,
            mode="hydration-fidelity",
            sample="gray-harbor",
            acts=12,
            fork_at=0,
            budget_usd_micros=5_000_000,
            out_dir=tmp_path / "reports",
            confirm=True,
        )
        assert not report["truncated"]
        a_channel, b_channel = report["artifacts"]["channel_ids"]
        acts_a = [a for a in report["raw"]["acts"] if a["channel_id"] == a_channel]
        acts_b = [a for a in report["raw"]["acts"] if a["channel_id"] == b_channel]
        assert [a["actual_direction"] for a in acts_a] == [a["actual_direction"] for a in acts_b]
        assert len(report["metrics"]["state_diff_per_depth"]) == 12
        assert report["metrics"]["continuous_harness"] == "full_visible_transcript"
        assert Counter(t["channel_id"] for t in report["raw"]["turns"]) == {a_channel: 96, b_channel: 96}
        # B 组不消费派生记忆；其费用来自实际 actor/director/summary/bench embedding 调用。
        # 当前压缩复用 distill；A 组是正控，保证检索用途确实命中正式账本。
        memory_rows = [r for r in report["ledger"] if r["purpose"] in {"distill", "monologue"}]
        assert {r["purpose"] for r in memory_rows if r["channel_id"] == a_channel} == {"distill", "monologue"}
        assert not any(r["channel_id"] == b_channel for r in memory_rows)
        assert (await c.run_executor()).hydration is original
        total = await c.repos.usage.aggregate(UsageQuery())
        assert total.calls == report["usage"]["calls"] == len(report["ledger"])
        turns_b = [t for t in report["raw"]["turns"] if t["channel_id"] == b_channel]
        first = turns_b[0]
        last_same_seat = next(t for t in reversed(turns_b) if t["seat_id"] == first["seat_id"])
        assert len(last_same_seat["context_text"]) > len(first["context_text"])
    finally:
        await c.shutdown()


async def test_bench_budget_confirmation_invalid_data_and_report_nonoverwrite(tmp_path):
    c = Container(load_settings([], home=tmp_path / "home", overrides={"model": "test", "memory": {"prewarm": False}}))
    await c.start()
    try:
        args = dict(c=c, sample="gray-harbor", acts=4, fork_at=2, budget_usd_micros=0, out_dir=tmp_path / "reports")
        with pytest.raises(DomainError):
            await run_foundation(**args, confirm=False)
        assert await c.repos.worlds.list() == []
        with pytest.raises(DomainError):
            await run_foundation(**{**args, "acts": 13}, confirm=True)
        with pytest.raises(DomainError):
            await run_foundation(**{**args, "budget_usd_micros": -1}, confirm=True)
        with pytest.raises(DomainError):
            await run_foundation(**args, axis="agency", confirm=True)
        reports = [await run_foundation(**args, confirm=True) for _ in range(2)]
        assert all(r["truncated"] and not r["ledger"] for r in reports)
        assert len({f for r in reports for f in r["files"]}) == 4
        assert all(Path(f).is_file() for r in reports for f in r["files"])
    finally:
        await c.shutdown()


async def test_bench_none_budget_preserves_uncapped_advance_and_persona_with_nonzero_cost(tmp_path):
    c = Container(
        load_settings(
            [],
            home=tmp_path / "home",
            overrides={
                "model": "test",
                "memory": {"prewarm": False},
                "llm": {
                    "models": {
                        "test:default": {"price_in": 1_000_000, "price_out": 2_000_000},
                        "test:embed": {"price_in": 1_000_000},
                    }
                },
            },
        )
    )
    await c.start()
    try:
        report = await run_bench(
            c,
            mode="persona-drift",
            sample="gray-harbor",
            acts=1,
            fork_at=0,
            budget_usd_micros=None,
            out_dir=tmp_path / "reports",
            confirm=True,
        )
        assert report["truncated"] is False
        assert report["meta"]["spec"]["budget_usd_micros"] is None
        assert len(report["raw"]["acts"]) == len(report["metrics"]["intra_over_inter"]) == 1
        assert len(report["raw"]["turns"]) == 8
        assert len(report["raw"]["tasks"]) == 1
        assert report["raw"]["tasks"][0]["budget_usd_micros"] is None
        assert report["raw"]["tasks"][0]["status"] == "succeeded"
        assert report["usage"]["cost_usd_micros"] > 0
        assert any(row["purpose"] == "embed" and row["cost_usd_micros"] > 0 for row in report["ledger"])
        persisted = json.loads(Path(report["files"][0]).read_text())
        assert persisted["meta"]["spec"]["budget_usd_micros"] is None
        assert persisted["raw"]["tasks"][0]["budget_usd_micros"] is None
    finally:
        await c.shutdown()


async def test_continuous_harness_keeps_only_seat_visible_private_thoughts_and_facts(tmp_path):
    from fireside_channel.application import ChannelEventService
    from fireside_channel.domain.model import Author, Content
    from fireside_cli.bench_observations import ContinuousHydrationHarness
    from fireside_memory import Budget
    from fireside_rehearsal.application import RepoCastProvider
    from fireside_server.composition import CompositionService
    from fireside_store import transaction_scope
    from fireside_world.application import FactService
    from fireside_world.domain.model import FactDraft, Knowledge, Provenance

    c = Container(load_settings([], home=tmp_path, overrides={"model": "test", "memory": {"prewarm": False}}))
    await c.start()
    try:
        ids, _ = await (await c.load(CompositionService)).install_sample("gray-harbor", fresh=True)
        characters = [s for s in await c.repos.seats.by_channel(ids.channel_id) if s.entity_id]
        a, b, d = characters[:3]
        events = await c.load(ChannelEventService)
        cast = await c.load(RepoCastProvider)
        async with transaction_scope():
            own = await events.open_sub_channel(
                cast,
                channel_id=ids.channel_id,
                act_id=ids.act_id,
                kind="private",
                member_seat_ids=[a.id, b.id],
            )
            other = await events.open_sub_channel(
                cast,
                channel_id=ids.channel_id,
                act_id=ids.act_id,
                kind="private",
                member_seat_ids=[b.id, d.id],
            )
            for author, sub, text in ((a, own, "BENCH_OWN_PRIVATE"), (b, other, "BENCH_OTHER_PRIVATE")):
                await events.append_event(
                    cast,
                    channel_id=ids.channel_id,
                    act_id=ids.act_id,
                    kind="speech",
                    author=Author.seat(author.id),
                    content=Content(text=text),
                    sub_channel_id=sub.id,
                )
            for seat, text in ((a, "BENCH_OWN_THOUGHT"), (b, "BENCH_OTHER_THOUGHT")):
                await events.append_event(
                    cast,
                    channel_id=ids.channel_id,
                    act_id=ids.act_id,
                    kind="inner_monologue",
                    author=Author.seat(seat.id),
                    content=Content(text=text),
                )
            await (await c.load(FactService)).create_fact(
                FactDraft(
                    world_id=ids.world_id,
                    layer="world",
                    statement="BENCH_OTHER_FACT",
                    knowledge=Knowledge(scope="secret", known_by=(b.entity_id,)),
                    provenance=Provenance(kind="handwritten", author_role="driver"),
                )
            )
        harness = await c.load(ContinuousHydrationHarness)
        hctx = await harness.hydrate(a.id, ids.act_id, None, Budget(model_id="test", context_window=200), None)
        assert "BENCH_OWN_PRIVATE" in hctx.as_text() and "BENCH_OWN_THOUGHT" in hctx.as_text()
        assert all(
            marker not in hctx.as_text()
            for marker in ("BENCH_OTHER_PRIVATE", "BENCH_OTHER_THOUGHT", "BENCH_OTHER_FACT")
        )
        assert hctx.meta.llm_calls == 0 and hctx.meta.truncated == ()
        assert await c.repos.usage.list(UsageQuery()) == []
    finally:
        await c.shutdown()
