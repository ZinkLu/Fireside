"""Dynamic play tests. No credentials, subprocess model calls or external connections."""

import asyncio
from contextlib import nullcontext
from dataclasses import replace
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx2
import pytest
import fireside_play.offline as offline
from fireside_llm.testing import TestProviderControl
from fireside_models.llm import Purpose
from scripts.eval import dynamic, live, strategy
from scripts.eval.__main__ import _dump, _verified, main
from scripts.eval.rubric import score
from scripts.eval.suite import load_suite, play, window_json
from scripts.eval.telemetry import _progress, telemetry
from tests.support.public_output import narration


def event(seq, kind, text, *audience, author="gm", **detail):
    return dict(
        seq=seq,
        kind=kind,
        text=text,
        author_seat_id=author,
        detail=detail,
        visibility=dict(kind="seats" if audience else "gm_only", seat_ids=list(audience)),
    )


def test_projection_preserves_own_clue_and_excludes_unrelated_metadata():
    seat = dict(
        view={"kind": "seat", "seat_id": "me"},
        seats=[dict(id="me", name="Iris")],
        events=[event(3, "reveal", "An old key", "me", knowledge_title="Key", mechanics={"hidden": "trap"})],
        state=[{"value": "trap"}],
        traces=[{"text": "trap"}],
    )
    history = dynamic.table_history(seat, "me")
    assert history[0]["text"] == "An old key" and history[0]["title"] == "Key"
    assert "trap" not in json.dumps(history)
    with pytest.raises(ValueError, match="perspective"):
        dynamic.table_history(seat, "another")
    for leak in [
        event(4, "note", "private"),
        event(4, "reveal", "private", "another"),
        event(4, "roll", "private", "me", roll={"secret": True}),
        event(4, "note", "private", "me", mechanics={"document": "director_brief"}),
    ]:
        with pytest.raises(ValueError, match="Private event"):
            dynamic.table_history({**seat, "events": [leak]}, "me")


@pytest.mark.parametrize(
    "leak", ["private note", "private clue", "private brief", "earlier brief", "hidden scene", "host seed"]
)
def test_prompt_preflight_rejects_injected_material(leak):
    owner = dict(
        events=[
            event(1, "note", "earlier brief", "me", mechanics={"document": "director_brief"}),
            event(2, "note", "private note"),
            event(3, "reveal", "private clue", "another"),
            event(4, "narration", "At dusk", "me"),
        ],
        seat_views={"me": dict(event_seqs=[4])},
        runtime=dict(director_brief="private brief"),
    )
    truth = dict(seed="host seed", documents=[dict(id="own", body="my secret"), dict(id="other", body="hidden scene")])
    payload = dict(
        character=dict(name="Iris", body="my secret", summary="", attributes={}),
        title="Gallery",
        scene="Rooftop",
        time="",
        events=[dict(seq=4, text="At dusk")],
    )

    def verify(data, instructions="instructions"):
        return dynamic.verify_prompt(instructions, json.dumps(data), owner, truth, "me", "own")

    assert verify(payload)["hidden_events"] == 3
    with pytest.raises(ValueError, match="Private payload"):
        verify({**payload, "character": dict(payload["character"], body=leak)})
    with pytest.raises(ValueError, match="sequence"):
        verify({**payload, "events": [dict(seq=1)]})
    with pytest.raises(ValueError, match="fields"):
        verify({**payload, "oracle": ["not for players"]})

    # The same clue is now delivered independently to the player.
    owner["events"].append(event(5, "reveal", "private clue", "me"))
    owner["seat_views"]["me"]["event_seqs"].append(5)
    payload["events"].append(dict(seq=5, text="private clue"))
    assert verify(payload)["hidden_events"] == 3
    for field in ("title", "scene"):
        with pytest.raises(ValueError, match="Private payload"):
            verify({**payload, field: leak})
    with pytest.raises(ValueError, match="Private payload"):
        verify(payload, instructions=leak)
    with pytest.raises(ValueError, match="Private payload"):
        verify({**payload, "events": [payload["events"][0], dict(seq=5, text="private clue", title=leak)]})
    with pytest.raises(ValueError, match="Seat event text mismatch"):
        verify({**payload, "events": [dict(seq=4, text=leak), payload["events"][1]]})
    # Even an owner index that incorrectly includes an internal event cannot authorize its text.
    for seq in (1, 2, 3):
        owner["seat_views"]["me"]["event_seqs"] = [seq]
        with pytest.raises(ValueError, match="Private event in seat view"):
            verify({**payload, "events": [dict(seq=seq, text=owner["events"][seq - 1]["text"])]})


async def test_dynamic_human_rolls_on_the_real_floor_then_stops_at_end(monkeypatch):
    suite = load_suite()
    fixture = replace(suite.fixtures["A-glass"], steps=(), public_seed=295, gm_secret_seed=295)
    request = dict(seat="Iris", formula="1d6", reason="Force the hatch", basis="Stuck", target=7, comparator=">=")
    handoffs = iter(
        [
            dict(kind="speak", speakers=["Iris"]),
            dict(kind="roll", rolls=[request]),
            dict(kind="roll", rolls=[request]),
            dict(kind="speak", speakers=["Iris"]),
            dict(kind="end", outcome="The watch ends."),
        ]
    )

    responses = iter(
        reply
        for i, handoff in enumerate(handoffs)
        for reply in (json.dumps(dict(tool_name="handoff", arguments=handoff)), narration(f"Beat {i}."))
    )

    def gm(messages, seed):
        return next(responses)

    default = offline.install

    def install():
        default()
        TestProviderControl.register_responder(Purpose.gm_turn, gm)

    monkeypatch.setattr(offline, "install", install)
    original = dynamic.DynamicPlayer.step

    async def think(self, c, games, game_id, sid):
        room = c.rooms.get(game_id)
        assert room is not None and room._release is None
        return await original(self, c, games, game_id, sid)

    monkeypatch.setattr(dynamic.DynamicPlayer, "step", think)
    player = dynamic.DynamicPlayer("wildcard", 8, offline=True)
    try:
        replay, window = await play(fixture, suite.arms["offline"], player=player, timeout_s=20)
    finally:
        default()
    stats = telemetry(replay, window_json(window))
    assert window.stop == "ended" and stats["ended_naturally"]
    assert stats["turns_completed"] == len(player.receipts) == window.rolled == 2
    assert stats["repeat_roll_loops"] == 1 and stats["stall_streak_max"] == 1
    assert stats["player_secret_isolation_verified"]
    assert [draw["source"] for draw in window.dice["draws"]] == ["public_seed"] * 2
    assert all(e["seq"] in player.receipts[-1]["seqs"] for e in replay["events"] if e["kind"] == "roll")


def test_retries_need_the_same_failed_check_without_a_state_or_scene_change():
    roll = dict(formula="1d20+3", target=12, reason="Open door", success=False)
    failed = event(1, "roll", "miss", "me", author="me", roll=roll)
    retry = event(
        3, "system", "retry", "me", mechanics={"requested_roll": {**roll, "seat_id": "me", "reason": "Open door!"}}
    )
    assert _progress([failed, retry])[1] == [dict(failure=1, request=3, seat_id="me")]
    for change in [
        event(2, "scene", "Elsewhere", "me", scene_title="Elsewhere"),
        event(2, "state", "Broken", "me", state={"previous": 1, "value": 0}),
    ]:
        assert not _progress([failed, change, retry])[1]
    for key, value in [("seat_id", "other"), ("target", 15), ("reason", "Run away")]:
        req = retry["detail"]["mechanics"]["requested_roll"]
        assert not _progress(
            [failed, event(3, "system", "retry", "me", mechanics={"requested_roll": {**req, key: value}})]
        )[1]
    assert _progress(
        [
            event(1, "scene", "A", "me", scene_title="A", scene_time="noon"),
            event(2, "scene", "A", "me", scene_title="A", scene_time="night"),
            event(3, "reveal", "key", "me"),
            event(4, "reveal", "key", "me"),
        ]
    )[0] == {1, 3}


def test_offline_loop_and_blind_audit_never_change_the_rubric(tmp_path, monkeypatch):
    out = tmp_path / "play"
    argv = ["run", "--arm", "offline", "--fixture", "A-glass", "--dynamic", "passive", "--out", str(out)]
    assert main(argv) == 0
    (path,) = (out / "scores").rglob("*.json")
    record = json.loads(path.read_bytes())
    run = record["run"]
    owner = json.loads((out / run["replay"]).read_bytes())
    stats = record["dynamic"]
    assert stats["turns_completed"] == stats["stall_streak_max"] == 8
    assert stats["player_secret_isolation_verified"] and stats["compaction_count"] == 0
    assert stats["npc_turn_verbosity"]["turns"] > 0
    assert run["window"]["dice"]["public_seed"] == run["window"]["dice"]["gm_secret_seed"] == 295
    raw = score(owner, load_suite().fixtures["A-glass"].oracle, window=run["window"])
    assert all(record[key] == value for key, value in raw.items())
    before = path.read_bytes()
    assert main([*argv, "--resume"]) == 0 and path.read_bytes() == before
    assert main(["run", "--include", str(out), "--out", str(tmp_path / "rescore")]) == 0
    assert "stall_streak_max" in (tmp_path / "rescore/matrix.csv").read_text()

    async def mock_auditor(instructions, prompt, schema):
        evidence = json.loads(prompt)
        assert "offline" not in prompt and "passive" not in prompt
        assert evidence["owner_only"] and evidence["module"]["documents"]
        assert schema == strategy.Audit and "adaptive_pivot" in instructions
        judgments = [
            strategy.Judgment(
                human_seq=d["human_seq"],
                response_seq=d["allowed"][-1],
                strategy="rigid_railroad",
                pressure=True,
                explanation="Nothing changes.",
            )
            for d in evidence["decisions"]
        ]
        review = strategy.Audit(decisions=judgments, crowded_speech=[])
        with pytest.raises(ValueError, match="Missing"):
            strategy.validate(review.model_copy(update={"decisions": judgments[:-1]}), evidence)
        judgments[0].response_seq = 9999
        with pytest.raises(ValueError, match="Citation"):
            strategy.validate(strategy.Audit(decisions=judgments, crowded_speech=[]), evidence)
        judgments[0].response_seq = evidence["decisions"][0]["allowed"][-1]
        return review, {"provider": "offline"}

    monkeypatch.setattr(dynamic, "subscription_call", mock_auditor)
    monkeypatch.setattr(live, "dynamic_login", lambda *args, **kwargs: nullcontext())
    assert main(["audit-strategy", "--runs", str(out), "--out", str(tmp_path / "audit")]) == 0
    report = (tmp_path / "audit/strategy.md").read_text()
    assert "offline | passive | 0 | 0 | 8 | 0 | 0" in report and "#3 → #" in report
    assert path.read_bytes() == before


def test_strategy_keeps_valid_reviews_and_accounts_for_exclusions(tmp_path, monkeypatch):
    source = tmp_path / "plays"
    out = tmp_path / "audit"
    argv = ["audit-strategy", "--runs", str(source), "--out", str(out)]
    # Minimal packets keep the batch test independent of the table. The full export is exercised above.
    for name, stop in [("a", "ended"), ("b", "human_floor"), ("empty", "ended"), ("cut", "player_error")]:
        path = f"{name}.json"
        digest = _dump(source / path, {"name": name})
        run = dict(
            settings="offline",
            fixture=name,
            window=dict(dynamic=dict(archetype="passive"), stop=stop),
            replay=path,
            replay_sha256=digest,
            seats=[dict(path=path, sha256=digest)],
            truth=path,
            truth_sha256=digest,
        )
        _dump(source / "scores" / path, {"run": run})

    def packet(owner, seat, truth, window):
        decisions = [] if owner["name"] == "empty" else [dict(human_seq=1, allowed=[2])]
        return dict(player=owner["name"], seat=[], decisions=decisions)

    calls = []

    async def review(instructions, prompt, schema):
        name = json.loads(prompt)["player"]
        calls.append(name)
        decision = strategy.Judgment(
            human_seq=1,
            response_seq=999 if name == "a" else 2,
            strategy="adaptive_pivot",
            pressure=True,
            explanation="The table follows the new lead.",
        )
        return schema(decisions=[decision], crowded_speech=[]), {"provider": "offline"}

    monkeypatch.setattr(strategy, "packet", packet)
    monkeypatch.setattr(dynamic, "subscription_call", review)
    monkeypatch.setattr(live, "dynamic_login", lambda *args, **kwargs: nullcontext())
    assert main(argv) == 0 and calls == ["a", "b"]
    report = (out / "strategy.md").read_text()
    assert "Audited 1/4 games. Excluded 3/4 games." in report and "#1 → #2" in report
    assert "Citation outside" in report and "No closed decisions" in report and "player_error" in report
    (saved,) = (out / "strategy").glob("*.json")
    before = saved.read_bytes()
    assert main([*argv, "--strict"]) == 1 and calls == ["a", "b", "a"]
    assert saved.read_bytes() == before
    tampered = json.loads(before)
    tampered["decisions"][0]["response_seq"] = 999
    _dump(saved, tampered)
    calls.clear()
    assert main(argv) == 0 and calls == ["a", "b"] and saved.read_bytes() == before
    calls.clear()
    assert main([*argv, "--overwrite"]) == 0 and calls == ["a", "b"]
    (source / "scores/b.json").unlink()
    assert main(argv) == 1
    assert "Audited 0/3 games. Excluded 3/3 games." in (out / "strategy.md").read_text()


@pytest.mark.parametrize("error,stop", [(ValueError, "player_error"), (TimeoutError, "player_timeout")])
def test_player_failure_saves_partial_replays(tmp_path, monkeypatch, error, stop):
    original = dynamic.DynamicPlayer.step

    async def fail_second_turn(self, *args):
        if self.receipts:
            raise error("Player interrupted")
        return await original(self, *args)

    monkeypatch.setattr(dynamic.DynamicPlayer, "step", fail_second_turn)
    assert (
        main(["run", "--arm", "offline", "--fixture", "A-glass", "--dynamic", "passive", "--out", str(tmp_path)]) == 1
    )
    (path,) = (tmp_path / "scores").rglob("*.json")
    record = json.loads(path.read_bytes())
    run = record["run"]
    assert run["window"]["stop"] == record["health"]["stop"] == stop
    assert "Player interrupted" in run["window"]["error"] and not record["passed"]
    assert record["dynamic"]["turns_completed"] == len(run["window"]["dynamic"]["prompts"]) == 1
    owner = _verified(tmp_path / run["replay"], run["replay_sha256"])
    (ref,) = run["seats"]
    seat = _verified(tmp_path / ref["path"], ref["sha256"])
    truth = _verified(tmp_path / run["truth"], run["truth_sha256"])
    assert len(strategy.packet(owner, seat, truth, run["window"])["decisions"]) == 1
    report = json.loads((tmp_path / "run.json").read_bytes())
    assert not report["skipped"] and report["incomplete"] == [f"{run['arm']}/{run['run']}"]


async def test_direct_budget_serializes_until_usage_settles(tmp_path):
    budget = live.DynamicBudget(tmp_path / "ledger")
    assert budget.cap == 350_000
    url = "https://api.openai.com/v1/responses"
    spec = SimpleNamespace(id=live.LUNA, api_model="gpt-6-luna", price_in=100000, price_out=500000)

    async def exchange(i):
        meter = SimpleNamespace(spec=spec)
        await budget.reserve_wire(meter, url, {"model": spec.api_model})
        await asyncio.sleep(0)
        assert len(budget.pending) == 1
        budget.settle(meter, SimpleNamespace(input_tokens=1000, output_tokens=10, cache_read_tokens=500))

    await asyncio.gather(*(exchange(i) for i in range(4)))
    assert budget.balance == 4 * 60 and not budget.pending
    meter = SimpleNamespace(spec=spec)
    with pytest.raises(ValueError, match="non-Luna"):
        await budget.reserve_wire(meter, url, {"model": dynamic.ASTRA})
    await budget.reserve_wire(meter, url, {"model": spec.api_model})
    restart = live.DynamicBudget(tmp_path / "ledger")
    with pytest.raises(ValueError, match="budget"):
        await restart.reserve_wire(meter, url, {"model": spec.api_model})


@pytest.mark.parametrize("status", [401, 429])
async def test_unsettled_luna_attempt_refuses_later_requests_at_once(tmp_path, monkeypatch, status):
    from fireside_bootstrap.config import load_settings
    from fireside_kernel.errors import ProviderError
    from fireside_models.llm import CallContext, DecisionRequest
    from fireside_play.service.channel import DECISION_QUESTIONS
    from fireside_server.container import ServerContainer

    sent = []

    async def reject(transport, request):
        sent.append(request.url)
        return httpx2.Response(status, json={"error": {"message": "Rejected"}})

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", reject)
    monkeypatch.setattr(live, "dynamic_login", lambda *args, **kwargs: nullcontext())
    secrets = tmp_path / "providers.yaml"
    secrets.write_text("providers: {openai: fixture-credential}")
    settings = load_suite().arms["luna"]
    with live.route("luna", settings, tmp_path, secrets, dynamic=True):
        c = ServerContainer(load_settings([], home=tmp_path, overrides=settings))
        await c.start()
        try:
            monkeypatch.setattr(c.gateway, "sleep", AsyncMock())
            request = DecisionRequest(state={"turn": ["Hello"]}, questions=DECISION_QUESTIONS)
            async with asyncio.timeout(20):
                # A 429 retries on the same meter. A 401 ends it immediately.
                with pytest.raises(ProviderError if status == 401 else ValueError):
                    await c.gateway.decide(Purpose.channel_judge, request, ctx=CallContext())
                with pytest.raises(ValueError, match="Unsettled wire attempt"):
                    await c.gateway.decide(Purpose.channel_judge, request, ctx=CallContext())
        finally:
            await c.shutdown()
    assert len(sent) == 1
    budget = live.DynamicBudget(tmp_path / "luna.jsonl")
    assert budget.balance == live.Budget.reserve and budget.prior_outstanding == 1


async def test_late_luna_reservation_requires_bounded_inline_text(tmp_path):
    budget = live.DynamicBudget(tmp_path / "ledger")
    budget.balance = 200_000
    url = "https://api.openai.com/v1/responses"
    spec = SimpleNamespace(id=live.LUNA, api_model="gpt-6-luna", price_in=100000, price_out=500000)
    meter = SimpleNamespace(spec=spec, purpose="gm_turn")
    body = {"model": spec.api_model, "input": "A short question"}
    for context in [
        {"input": "a" * 256_000},
        {"input": [{"type": "input_image"}]},
        {"previous_response_id": "another"},
        {"tools": [{"type": "web_search"}]},
    ]:
        with pytest.raises(ValueError, match="budget"):
            await budget.reserve_wire(meter, url, body | context)
    await budget.reserve_wire(meter, url, body)
    assert budget.balance == 297_000
    budget.settle(meter, SimpleNamespace(input_tokens=1000, output_tokens=10, cache_read_tokens=500))
    assert budget.balance == 200_060
    # A fully reserved request can carry the balance over the late-campaign threshold.
    budget.balance = 169_999
    turn = [{"role": "user", "content": "a" * 222_000}]
    await budget.reserve_wire(meter, url, body | {"input": turn})
    assert budget.reserve == 180_000
    budget.settle(meter, SimpleNamespace(input_tokens=30_000, output_tokens=10, cache_read_tokens=0))
    long_turn = [*turn, {"role": "assistant", "content": "x" * 55_000}]
    with pytest.raises(ValueError, match="budget"):
        await budget.reserve_wire(meter, url, body | {"input": long_turn[::-1]})
    await budget.reserve_wire(meter, url, body | {"input": long_turn})
    assert budget.reserve == 97_000
    budget.settle(meter, SimpleNamespace(input_tokens=42_000, output_tokens=10, cache_read_tokens=32_000))
    # A turn may replace its ephemeral tail. Only the still identical leading items count.
    replacement = [*turn, {"role": "user", "content": "y" * 50_000}]
    await budget.reserve_wire(meter, url, body | {"input": replacement})
    assert budget.reserve == 97_000
    budget.settle(meter, SimpleNamespace(input_tokens=41_000, output_tokens=10, cache_read_tokens=30_000))
    budget.balance = budget.cap - 96_999
    with pytest.raises(ValueError, match="budget"):
        await budget.reserve_wire(meter, url, body)
