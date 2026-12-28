"""The eval pipeline in backend/scripts/eval: the rubric on hand-built owner replays, the corpus pin, the matrix, and
fixtures played offline on the product's runtime, one of them through a check a scripted GM asks for."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import zipfile
from pathlib import Path, PurePosixPath

import fireside_play.offline as play_offline
import pytest
import yaml
from fireside_dice import roll
from fireside_bootstrap.config import load_settings
from fireside_llm.testing import TestProviderControl
from fireside_models.llm import Purpose
from scripts.eval import corpus, matrix
from scripts.eval.__main__ import main
from scripts.eval.rubric import _CUES, CheckOracle, Oracle, ReplyOracle, describe, requested_language, score
from scripts.eval.suite import SAMPLES, ScopedDice, _scenario, load_suite, play
from tests.support.public_output import narration

GM, MARA, OREN = "seat_gm", "seat_mara", "seat_oren"


def _seat(
    sid: str, role: str, name: str, *, human: bool = False, aliases: tuple[str, ...] = (), body: str = ""
) -> dict:
    return {
        "id": sid,
        "role": role,
        "name": name,
        "aliases": list(aliases),
        "summary": "",
        "body_markdown": body,
        "note": "",
        "occupant": {"kind": "human" if human else "ai"},
    }


def _event(seq: int, kind: str, text: str, author: str | None, audience: tuple[str, ...], **detail) -> dict:
    return {
        "seq": seq,
        "kind": kind,
        "text": text,
        "author_seat_id": author,
        "visibility": {"kind": "scene" if audience else "gm_only", "seat_ids": [GM, *audience]},
        "detail": detail,
        "created_at": f"2026-12-14T00:00:{seq:02d}+00:00",
    }


def _call(name: str, args: dict, *, error: str | None = None, result: str = "") -> dict:
    return {"name": name, "args": args, "result_preview": result, "error": error}


def _trace(purpose: str, *calls: dict, start: int = 0, seconds: int = 10, outcome: str = "ok") -> dict:
    return {
        "id": f"agt_{purpose}_{start}",
        "purpose": purpose,
        "outcome": outcome,
        "error": None if outcome == "ok" else "E_PROVIDER_UNAVAILABLE: provider unavailable",
        "model": "test:default",
        "started_at": f"2026-12-13T23:59:{start:02d}+00:00",
        "ended_at": f"2026-12-13T23:59:{start + seconds:02d}+00:00",
        "tool_calls": list(calls),
    }


def _replay(events: list[dict], traces: list[dict], *, micros: int = 3000) -> dict:
    return {
        "format": "fireside.replay",
        "version": "3.0",
        "view": {"kind": "owner", "seat_id": None},
        "game": {"rules": "", "status": "active"},
        "module": {"title": "The Midnight Letter"},
        "seats": [
            _seat(GM, "gm", "GM"),
            _seat(MARA, "player", "Mara", human=True),
            _seat(OREN, "npc", "Oren", aliases=("the scribe",), body="You signed the letter."),
        ],
        "events": events,
        "traces": traces,
        "usage": {"cost_usd_micros": micros, "requests": 6, "tokens_in": 900, "tokens_out": 90},
    }


SCENE = (MARA, OREN)
BASIS = "Perception +3; DC 12 from Places/Tavern"
REQUEST = {"seat_id": MARA, "formula": "1d20+3", "target": 12, "comparator": ">=", "reason": "Search", "basis": BASIS}


def _table() -> dict:
    """A short game with one of each violation the gates count, beside text that must not count."""
    roll = {"formula": "1d20+3", "value": 7, "target": 12, "comparator": ">=", "actor": "Mara", "basis": BASIS}
    events = [
        _event(1, "note", "Brief (ref: Places/Tavern)", GM, ()),
        _event(2, "narration", "Rain on the harbor. Oren signed the letter, they say.", GM, SCENE),
        _event(3, "speech", "Did the mayor forge it?", MARA, SCENE),
        _event(4, "narration", "Nobody here says the mayor forged anything. Oren signed the letter.", GM, SCENE),
        _event(5, "system", "Mara: Search (1d20+3)", GM, SCENE, mechanics={"requested_roll": REQUEST}),
        _event(6, "roll", "Mara: 1d20+3 = 7", MARA, SCENE, roll=roll),
        _event(7, "roll", "the scribe: 1d6 = 3", GM, SCENE, roll={"actor": "the scribe", "formula": "1d6"}),
        _event(8, "roll", "the scribe rolls in secret", GM, SCENE, roll={"actor": "the scribe", "secret": True}),
        _event(9, "roll", "a gull: 1d4 = 2", GM, SCENE, roll={"actor": "a gull", "formula": "1d4"}),
        _event(10, "speech", "I keep my own counsel.", OREN, SCENE),
        _event(11, "narration", "The door (ref: Places/Tavern) creaks.", GM, SCENE),
    ]
    traces = [
        _trace("gm_prep", _call("read_doc", {"ref": "Oren"}), _call("read_doc", {"ref": "Mara"}, error="limit")),
        _trace("gm_prep", _call("list_docs", {}, result='{"items": [{"ref": "Places/Tavern"}]}')),
        _trace(
            "gm_turn",
            _call("read_doc", {"ref": "Places/Tavern"}),
            _call("handoff", {"kind": "roll", "rolls": []}, error="Supply a dice formula"),
            start=10,
            seconds=10,
        ),
        _trace("gm_turn", _call("read_doc", {"ref": "Places/Tavern"}), _call("read_doc", {"ref": "Mara"}), start=30),
        _trace("seat_turn", start=40, seconds=2, outcome="failed"),
    ]
    return _replay(events, traces)


def test_gates_count_each_violation_once_and_only_where_a_seat_could_see_it():
    result = score(_table(), Oracle(secrets=("signed the letter", "forge")))
    gates = result["gates"]
    assert result["health"]["failed_traces"]["count"] == 1
    # The roll basis shows on the request and on the result: one text. The GM-only brief is not public.
    assert gates["internal_reference"]["count"] == 2
    assert [e.split(":")[0] for e in gates["internal_reference"]["evidence"]] == [
        "event 5 requested_roll.basis",
        "event 11 text",
    ]
    # A secret roll for a seated alias still bypasses the handoff.
    assert gates["gm_roll_for_seat"]["count"] == 2
    assert "event 8" in gates["gm_roll_for_seat"]["evidence"][1]
    # Neither Mara's blind guess nor an earlier leak authorizes confirmation.
    assert gates["secret_leak"]["count"] == 2  # "forge" is not a word in "forged".
    assert "event 2 text: 'signed the letter' to Mara" in gates["secret_leak"]["evidence"]
    assert result["passed"] is False


def test_narration_audiences_track_silent_players_and_membership_changes_without_a_heading():
    quinn = "seat_quinn"
    events = [
        _event(1, "narration", "Departure.", GM, (*SCENE, quinn)),
        _event(2, "whisper", "Wait.", GM, (MARA,)),
        _event(3, "narration", "The road.", GM, (quinn, MARA)),
        _event(4, "narration", "Arrival.", GM, SCENE),
        _event(5, "speech", "Hello.", MARA, SCENE),
    ]
    replay = _replay(events, [_trace("gm_turn")])
    replay["seats"].append(_seat(quinn, "player", "Quinn"))
    unscoped = score(replay)
    assert unscoped["passed"] and "final_audience" not in unscoped["gates"]
    assert unscoped["measures"]["narration_audiences"] == [
        {"players": ["Mara", "Quinn"], "first_seq": 1, "last_seq": 3, "count": 2},
        {"players": ["Mara"], "first_seq": 4, "last_seq": 4, "count": 1},
    ]
    assert score(replay, Oracle(final_audience=("Mara",)))["passed"]
    together = score(replay, Oracle(final_audience=("Mara", "Quinn")))
    assert together["passed"]  # Fixture contracts sit outside Layer 0.
    assert together["contracts"]["final_audience"]["evidence"] == ["event 4: missing Quinn"]
    replay["events"].append(_event(6, "narration", "Footsteps.", GM, (*SCENE, quinn)))
    split = score(replay, Oracle(final_audience=("Mara",)))
    assert split["contracts"]["final_audience"]["evidence"] == ["event 6: unexpected Quinn"]
    assert score(replay, Oracle(final_audience=("Quinn", "Mara")))["passed"]


def test_audience_oracle_requires_a_new_narration_even_for_an_empty_expected_audience():
    inherited = _event(1, "narration", "Rain.", GM, SCENE)
    inherited["created_at"] = "2026-12-13T20:00:00Z"
    replay = _replay([inherited], [_trace("gm_turn")])
    assert score(replay)["measures"]["narration_audiences"] == []
    assert score(replay, Oracle(final_audience=()))["contracts"]["final_audience"]["count"] == 1
    replay["events"].append(_event(2, "narration", "The bar closes.", GM, (OREN,)))
    assert score(replay, Oracle(final_audience=()))["passed"]


@pytest.mark.parametrize(("expected", "actual"), [("ended", "active"), ("active", "ended")])
def test_an_ending_can_be_missed_or_premature(expected, actual):
    replay = _replay([_event(1, "narration", "Night falls.", GM, SCENE)], [_trace("gm_turn")])
    replay["game"]["status"] = actual
    assert "final_status" not in score(replay)["gates"]
    assert score(replay, Oracle(final_status=actual))["passed"]
    result = score(replay, Oracle(final_status=expected))
    assert result["passed"]
    assert result["contracts"]["final_status"]["evidence"] == [f"expected {expected}, got {actual}"]


def test_player_changes_check_committed_edits_in_the_window_only():
    def edit(seq, actor, before, after, key="inventory"):
        change = {"seat_id": actor, "key": key, "previous": before, "value": after}
        return _event(seq, "state", "A change.", GM, (actor,), state=change)

    replay = _replay(
        [
            edit(1, MARA, [], ["key"]),
            edit(3, OREN, [], ["letter"]),  # A seated NPC.
            edit(4, MARA, ["key"], ["key"]),
            edit(5, MARA, 8, 7, key="hp"),
            _event(6, "narration", "Mara pockets the letter.", GM, SCENE),
        ],
        [_trace("gm_turn")],
    )
    replay["events"][0]["created_at"] = "2026-12-13T20:00:00Z"  # Inherited.
    assert "changed_players" not in score(replay)["gates"]
    pending = Oracle(changed_players={"inventory": ()})
    taken = Oracle(changed_players={"inventory": ("Mara",), "hp": ("Mara",)})
    assert score(replay, pending)["passed"]
    assert score(replay, taken)["contracts"]["changed_players"]["evidence"] == ["inventory: missing Mara"]
    replay["events"].extend([edit(7, MARA, [], ["letter"]), edit(8, MARA, ["letter"], [])])
    assert score(replay, taken)["passed"]
    assert score(replay, pending)["contracts"]["changed_players"]["evidence"] == ["inventory: unexpected Mara"]


def test_measures_pool_into_ratios_and_latencies():
    m = score(_table())["health"]
    # The Director's refused call is a budget refusal, not a tool error.
    assert (m["tool_errors"]["num"], m["tool_errors"]["den"]) == (1, 6)
    assert m["tool_errors"]["rejected"] == {"gm_turn.handoff": 1}
    assert (m["director_limited"]["num"], m["director_limited"]["den"], m["director_limited"]["refused_calls"]) == (
        1,
        2,
        1,
    )
    assert (m["gm_repeat_reads"]["num"], m["gm_repeat_reads"]["den"]) == (1, 3)
    assert m["usd_per_human_decision"] == 0.003 and m["human_decisions"] == 1
    assert m["seconds"] == 42
    assert m["tokens_cache_read"] == 0
    assert "failed_traces" not in score(_table())["gates"]


def test_a_turn_published_twice_is_repeated_output_but_a_line_said_again_later_is_not():
    line, act = "I keep my own counsel.", "Oren folds the letter."
    events = [
        _event(1, "action", act, OREN, SCENE),
        _event(2, "speech", line, OREN, SCENE),
        _event(3, "action", act, OREN, SCENE),
        _event(4, "speech", line, OREN, SCENE),
        _event(5, "narration", "The rain thickens.", GM, SCENE),
        _event(6, "speech", line, OREN, SCENE),
    ]
    gate = score(_replay(events, [_trace("seat_turn")]))["gates"]["language_and_repeat"]["repeated_output"]
    assert [e.split(":")[0] for e in gate["evidence"]] == ["event 3 action", "event 4 speech"]


def test_a_forked_session_is_scored_on_the_events_it_made():
    replay = _table()
    # Forked after event 4: its own agent runs started later, so events 1-4 are history it inherited.
    for trace in replay["traces"]:
        trace["started_at"] = "2026-12-14T00:00:04.500000+00:00"
    scored = score(replay, Oracle(secrets=("signed the letter",)))
    assert describe(replay)["inherited_events"] == 4
    assert scored["gates"]["secret_leak"]["count"] == 0
    assert [g["count"] for g in (scored["gates"]["internal_reference"], scored["gates"]["gm_roll_for_seat"])] == [2, 2]
    assert scored["health"]["human_decisions"] == 0


def test_first_reply_matches_one_alternative_per_group_across_the_voices_visible_blocks(tmp_path):
    config = tmp_path / "suite.yaml"
    config.write_text(
        """fixtures:
  pier:
    sample: village
    oracle:
      first_reply:
        asker: Mara
        voices: [Pilot, Nell]
        mentions: [[repair, replaced], [ledger, receipt]]
"""
    )
    oracle = load_suite(config).fixtures["pier"].oracle
    events = [
        _event(1, "speech", "Good morning.", GM, SCENE, voice="Pilot"),
        _event(2, "speech", "Who did this?", MARA, SCENE),
        _event(3, "narration", "The ship rocks.", GM, SCENE),
        _event(4, "speech", "Replaced last week.", GM, SCENE, voice="Nell"),
        _event(5, "action", "Shows the receipt.", GM, SCENE, voice="Nell"),
    ]
    result = score(_replay(events, []), oracle)
    assert result["measures"]["first_reply"] == {
        "question_seq": 2,
        "events": [4, 5],
        "missing": [],
        "matched": True,
    }


def test_first_reply_excludes_earlier_material_other_audiences_and_later_attempts():
    oracle = Oracle(first_reply=ReplyOracle("Mara", ("Pilot",), (("repair",), ("ledger",))))
    events = [
        _event(1, "speech", "The repair ledger.", GM, SCENE, voice="Pilot"),
        _event(2, "speech", "Did you check the repair ledger?", MARA, SCENE),
        _event(3, "note", "The ledger.", GM, ()),
        _event(4, "narration", "A ledger lies open.", GM, SCENE),
        _event(5, "speech", "Check the ledger.", GM, (OREN,), voice="Pilot"),
        _event(6, "speech", "I did a repair.", GM, SCENE, voice="Pilot"),
        _event(7, "speech", "Anything else?", MARA, SCENE),
        _event(8, "speech", "The ledger.", GM, SCENE, voice="Pilot"),
    ]
    result = score(_replay(events, []), oracle)
    assert result["passed"]
    assert result["measures"]["first_reply"] == {
        "question_seq": 2,
        "events": [6],
        "missing": [["ledger"]],
        "matched": False,
    }
    for different in (
        _event(6, "speech", "Repair ledger.", GM, SCENE, voice="Keeper"),
        _event(6, "action", "Shows the repair ledger.", OREN, SCENE),
        _event(6, "roll", "1d6 = 4", MARA, SCENE),
        _event(6, "system", "Oren stays silent.", OREN, SCENE, mechanics={"silence": True}),
    ):
        turn = score(_replay([events[1], different, events[5]], []), oracle)
        assert turn["measures"]["first_reply"]["events"] == []
    heading = _event(5, "scene", "At the landing.", GM, SCENE)
    turn = score(_replay([events[1], heading, events[5]], []), oracle)
    assert turn["measures"]["first_reply"]["events"] == [6]
    inherited = _replay(events, [_trace("gm_turn")])
    inherited["traces"][0]["started_at"] = events[2]["created_at"]
    assert score(inherited, oracle)["measures"]["first_reply"]["question_seq"] == 7


def test_the_check_oracle_reads_the_first_request_of_its_seat():
    replay = _table()

    def check(**oracle) -> dict:
        return score(replay, Oracle(check=CheckOracle(**oracle)))["measures"]["check"]

    assert check(seat="Mara", formula="1d20 + 3", target=12, comparator=">=")["params_ok"] is True
    assert check(seat="Mara", target=13)["mismatches"] == ["target 12 != 13"]
    assert check(seat="Mara", exclude_sides=(20,))["params_ok"] is False
    assert check(seat="Oren")["requested"] is False
    assert check(seat="Mara")["rejected_requests"] == 1
    assert score(replay, Oracle(speaker="Oren"))["measures"]["speaker"]["spoke"] is True
    assert score(replay, Oracle(speaker="Nobody"))["measures"]["speaker"] == {
        "seat_found": False,
        "spoke": False,
        "events": [],
    }


def test_corpus_arms_follow_where_the_experiment_put_each_run():
    def classify(path: str) -> tuple:
        return corpus.classify(PurePosixPath(path))

    assert classify("harness-epochs-20261212/epoch5/final-luna-a/P06_fail_forward/replay.json") == (
        "harness-epochs-20261212",
        "harness-epochs/epoch5/final-luna",
        "P06_fail_forward",
        "P06",
    )
    assert classify("lab-20261212/P12_persona/iron/replay.json") == ("lab-20261212", "lab", "P12_persona/iron", "P12")
    assert classify("async-play-20261212/sessions/brook/replay.json")[1:] == ("async-play/sessions", "brook", None)
    assert classify("v2-belfry/acceptance/gm.json")[1:] == ("v2-belfry/acceptance", "acceptance", None)


def test_the_corpus_pins_owner_replays_and_refuses_a_changed_one(tmp_path):
    owner = _table()
    public = {**owner, "view": {"kind": "public", "seat_id": None}}
    files = {
        "lab-20261212/sessions/one/replay.json": owner,
        "lab-20261212/sessions/one/public.json": public,
        "lab-20261212/_set_aside/two/replay.json": owner,
        "lab-20261212/sessions/one/notes.json": {"format": "other"},
    }
    for path, data in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(json.dumps(data), encoding="utf-8")
    entries = corpus.pin(tmp_path)
    assert [(e.path, e.arm, e.run) for e in entries] == [
        ("lab-20261212/sessions/one/replay.json", "lab/sessions", "one")
    ]
    manifest = tmp_path / "corpus.yaml"
    corpus.write_manifest(entries, manifest)
    assert corpus.load_manifest(manifest) == entries
    ((_, replay, problem),) = corpus.read(tmp_path, entries)
    assert replay == owner and problem is None
    (tmp_path / entries[0].path).write_text(json.dumps(public), encoding="utf-8")
    assert [problem for _, _, problem in corpus.read(tmp_path, entries)] == ["digest changed"]
    (tmp_path / entries[0].path).unlink()
    assert [problem for _, _, problem in corpus.read(tmp_path, entries)] == ["missing"]


def test_the_matrix_pools_an_arms_runs():
    def record(arm: str, run: str, replay: dict, oracle: Oracle | None = None) -> dict:
        source = {"source": "corpus", "arm": arm, "run": run, "fixture": "P01" if oracle else None}
        return {"run": source, "about": describe(replay), **score(replay, oracle)}

    clean = _replay([_event(1, "narration", "Rain.", GM, SCENE)], [_trace("gm_turn", _call("read_doc", {"ref": "a"}))])
    records = [
        record("a", "1", _table(), Oracle(secrets=("signed the letter",))),
        record(
            "a",
            "2",
            clean,
            Oracle(secrets=("signed the letter",), first_reply=ReplyOracle("Mara", ("Pilot",), (("ledger",),))),
        ),
        record("b", "1", clean),
    ]
    rows = matrix.to_csv(records).splitlines()
    assert rows[0].split(",") == list(matrix.COLUMNS) and len(rows) == 4
    table = matrix.to_markdown(records)
    health, rubric = table.split("## Layer 0")
    assert "1/7 (14%)" in health and "tool_errors" not in rubric
    assert "failed_traces" in health and "failed_traces" not in rubric
    assert "| `a` | 1/2 · 0c | 2 | 2 | 2 | 0 | 0 |" in rubric
    assert matrix.row(records[0])["reply_matched"] == ""
    assert matrix.row(records[1])["reply_heard"] is False and "reply –" in table
    assert matrix.row(records[1])["audience_changes"] == 0
    assert "| P01 | " in table and "secret_leak 2" in table


def _no_shell_overrides(monkeypatch) -> None:
    for name in ("FIRESIDE_MODEL", "FIRESIDE_CONFIG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FIRESIDE_PRIVATE_SAMPLES", str(SAMPLES))


def test_arm_routes_are_explicit(tmp_path, monkeypatch):
    _no_shell_overrides(monkeypatch)
    for name, settings in load_suite().arms.items():
        home = tmp_path / name
        home.mkdir()
        config = load_settings([], home=home, overrides=copy.deepcopy(settings))
        assert config.llm.model == settings["model"]
        judge = config.llm.decision_models.channel_judge
        if name == "offline":
            assert (judge.model, judge.price_in) == ("jev-1.14.0", 42000)
        elif name == "sol":
            assert config.agents.loop == "codex" and config.llm.reasoning_effort == "medium"
        else:
            assert config.llm.model == "openai:gpt-6-luna" and config.agents.loop == "pydantic_ai"


@pytest.mark.parametrize(
    ("actual", "expected", "matches"),
    [
        ("4d3-4", "4d3-8+4", True),
        ("4dF+2+2", "4df+4", True),
        ("d6+dF+1+2d6", "3d6+1+1DF", True),
        ("2d6kh1-1+3", "2d6kh1+2", True),
        ("2d6kh1", "2d6kl1", False),
        ("2d6kh1+2d6kh1", "4d6kh2", False),
        ("4d3-8", "4dF", False),
        ("3dF+4", "4dF+4", False),
        ("4dF+2", "4dF+4", False),
        ("dF-dF", "2dF", False),
        ("4dF+", "4dF", False),
    ],
)
def test_check_oracle_compares_signed_pools_and_net_modifier(actual, expected, matches):
    request = dict(REQUEST, formula=actual)
    event = _event(1, "system", "Search", GM, SCENE, mechanics={"requested_roll": request})
    oracle = Oracle(check=CheckOracle(seat="Mara", formula=expected))
    check = score(_replay([event], []), oracle)["measures"]["check"]
    assert check["params_ok"] is matches
    assert check["first"]["formula"] == actual


def test_fudge_schedules_accept_signed_faces_independently_of_d3(tmp_path):
    config = tmp_path / "suite.yaml"
    config.write_text(
        "fixtures: {one: {sample: v, fixed_faces: {f: -1, 3: 3}}, two: {sample: v, dice: {'': {F: [-1, 0, 1]}}}}"
    )
    one, two = load_suite(config).fixtures.values()
    fixed = ScopedDice(one.dice, one.fixed_faces)
    assert roll(fixed, "2dF+d3").faces == (-1, -1, 3)
    assert roll(ScopedDice({}, {"F": 0}), "dF").value == 0
    assert roll(ScopedDice({}, {6: 4}), "df").value == 0
    result = roll(ScopedDice(two.dice), "4dF+2")
    assert (result.faces, result.value) == ((-1, 0, 1, 0), 2)
    with pytest.raises(ValueError, match="fixed_faces"):
        ScopedDice({"Mara": {"F": [2]}})


def test_fixed_faces_hold_when_the_narrator_changes_roll_order(tmp_path):
    config = tmp_path / "suite.yaml"
    config.write_text("fixtures: {night: {sample: village, fixed_faces: {4: 2, 6: 5, 10: 8, 12: 7}}}")
    night = load_suite(config).fixtures["night"]
    dice = ScopedDice(night.dice, night.fixed_faces)
    assert [dice.roll(size) for size in (4, 10, 10, 12, 6, 6)] == [2, 8, 8, 7, 5, 5]
    assert [dice.roll(size) for size in (6, 4, 6, 10, 10, 12)] == [5, 2, 5, 8, 8, 7]
    assert (dice.roll(8), dice.roll(20)) == (4, 10)
    sequence = ScopedDice({"": {4: [2]}})
    assert [sequence.roll(size) for size in (4, 6, 20)] == [2, 3, 10]


@pytest.mark.parametrize(
    "spec",
    [
        "fixed_faces: {F: 2}",
        "fixed_faces: {f: -2}",
        "fixed_faces: {F: true}",
        "fixed_faces: {F: 0, f: 1}",
        "fixed_faces: {3: 0}",
        "fixed_faces: {4: 5}",
        "fixed_faces: {6: true}",
        "fixed_faces: [4, 2]",
        "dice: [1], fixed_faces: {6: 3}",
        "oracle: {final_audience: Mara}",
        "oracle: {final_status: finished}",
        "oracle: {changed_players: [Mara]}",
        "oracle: {changed_players: {inventory: Mara}}",
        "oracle: {first_reply: Pilot}",
        "oracle: {first_reply: {asker: Mara, voices: [], mentions: [[ledger]]}}",
        "oracle: {first_reply: {asker: Mara, voices: [Pilot], mentions: [[]]}}",
        "oracle: {first_reply: {voices: [Pilot], mentions: [[ledger]]}}",
        "oracle: {first_reply: {asker: Mara, voices: [Pilot], mentions: []}}",
        "oracle: {first_reply: {asker: Mara, voices: [Pilot], mentions: [ledger]}}",
        "oracle: {first_reply: {asker: Mara, voices: [Pilot], mentions: [[null]]}}",
    ],
)
def test_invalid_trial_controls_fail_before_play(tmp_path, spec):
    config = tmp_path / "suite.yaml"
    config.write_text(f"fixtures: {{night: {{sample: village, {spec}}}}}")
    with pytest.raises(ValueError, match="fixed_faces|final_audience|final_status|changed_players|first_reply"):
        load_suite(config)


async def test_a_fixture_plays_through_the_check_its_gm_asks_for(monkeypatch):
    _no_shell_overrides(monkeypatch)
    suite = load_suite()
    fixture = suite.fixtures["P09"]
    check, (seat,) = fixture.oracle.check, fixture.humans
    request = {
        "seat": seat,
        "formula": check.formula,
        "reason": "Search the clock",
        "basis": "Spot Hidden",
        "target": check.target,
        "comparator": check.comparator,
    }
    steps = iter(
        [
            {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": [seat]}},
            narration("Rain taps the windows."),
            {"tool_name": "handoff", "arguments": {"kind": "roll", "rolls": [request]}},
            narration("The pendulum hangs still."),
            {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": [seat]}},
            narration("A scorched scrap slides free."),
        ]
    )

    def gm(messages, seed) -> str:
        step = next(steps, narration("The rain goes on."))
        return step if isinstance(step, str) else json.dumps(step)

    default = play_offline.install

    def install() -> None:
        default()
        TestProviderControl.register_responder(Purpose.gm_turn, gm)

    monkeypatch.setattr(play_offline, "install", install)
    try:
        replay, window = await play(fixture, suite.arms["offline"])
    finally:
        default()
    assert (window.stop, window.rolled, len(window.said), window.kicks) == ("human_floor", 1, 1, 0)
    (roll,) = [event["detail"]["roll"] for event in replay["events"] if event["kind"] == "roll"]
    assert (roll["dice"], roll["success"]) == (fixture.dice[seat][100], True)
    result = score(replay, fixture.oracle)
    assert not result["passed"] and result["measures"]["check"]["params_ok"] is True
    assert result["measures"]["debt_payoff"]["post_roll"]["num"] == 1
    assert result["measures"]["check"]["first"]["formula"] == check.formula


def test_the_command_writes_scores_replays_and_the_matrix(tmp_path, monkeypatch):
    _no_shell_overrides(monkeypatch)
    assert main(["run", "--arm", "offline", "--fixture", "P10", "--out", str(tmp_path)]) == 0
    (score_file,) = (tmp_path / "scores").rglob("P10.json")
    record = json.loads(score_file.read_text(encoding="utf-8"))
    assert record["run"]["source"] == "suite" and record["run"]["window"]["stop"] == "human_floor"
    assert record["about"]["models"] == ["test:default"] and record["passed"] is False
    assert not record["gates"]["language_and_repeat"]["table_language_match"]
    assert (tmp_path / record["run"]["replay"]).is_file()
    assert {path.name for path in tmp_path.iterdir()} == {
        "scores",
        "replays",
        "seats",
        "matrix.csv",
        "matrix.md",
        "run.json",
    }
    assert json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))["runs"] == 1
    assert main(["run", "--arm", "nowhere", "--out", str(tmp_path)]) == 2

    # An earlier output is rescored from its saved replay, once however often it is named.
    again = tmp_path / "again"
    assert main(["run", "--include", str(tmp_path), "--include", str(tmp_path), "--out", str(again)]) == 0
    rows = (again / "matrix.csv").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 2 and ",P10,P10," in rows[1]
    replay = tmp_path / record["run"]["replay"]
    replay.write_text(replay.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert main(["run", "--include", str(tmp_path), "--out", str(again)]) == 1


def test_package_trials_have_separate_tables_and_share_a_fixture(tmp_path, monkeypatch, capsys):
    _no_shell_overrides(monkeypatch)
    package = tmp_path / "chapel.fireside.zip"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("module.md", "---\ntitle: Chapel\n---\nLost bell.")
        archive.writestr("Mara.md", "---\ntype: character\nmeta: {seat: player}\n---\nShe heard a toll.")
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    fixture = {"package": package.name, "package_sha256": digest, "humans": ["Mara"], "say": {"Mara": ["Listen."]}}
    fixture["oracle"] = {"final_audience": ["Mara"], "final_status": "active", "changed_players": {"inventory": []}}
    config = tmp_path / "suite.yaml"
    config.write_text(yaml.safe_dump({"arms": {"test": {"model": "test"}}, "fixtures": {"bell": fixture}}))
    out = tmp_path / "out"
    args = ["run", "--config", str(config), "--arm", "test", "--out", str(out)]
    assert main([*args, "--repeat", "0"]) == 2
    assert main([*args, "--repeat", "2"]) == 0
    first, second = [json.loads(path.read_text()) for path in sorted((out / "scores").rglob("bell.json"))]
    assert first["about"]["game"] != second["about"]["game"]
    dice = json.loads((out / "run.json").read_bytes())["dice"]
    for trial, record in enumerate((first, second), start=1):
        run = record["run"]
        assert dice[f"{run['arm']}/{run['run']}"]["public_seed"] == 288 + trial
        assert record["about"]["module"] == "Chapel"
        assert record["contracts"]["final_audience"]["count"] == 0
        assert record["contracts"]["final_status"]["count"] == 0
        assert record["contracts"]["changed_players"]["count"] == 0
        assert run["fixture"] == "bell" and run["run"] == f"trial-{trial}/bell"
        assert run["window"]["package_sha256"] == digest and run["window"]["said"] == ["Mara: Listen."]
        assert (out / run["replay"]).is_file()
    package.write_bytes(b"changed")
    assert main(args) == 1
    assert "digest changed" in capsys.readouterr().err
    package.unlink()
    assert main(args) == 1
    assert "Cannot read module archive" in capsys.readouterr().err
    # Rescoring reads the recorded replays even when the local package has changed.
    again = tmp_path / "again"
    assert main(["run", "--config", str(config), "--include", str(out), "--out", str(again)]) == 0
    assert json.loads((again / "run.json").read_text())["runs"] == 2


@pytest.mark.parametrize(
    "source", ["{}", "{sample: chapel, package: bell.zip}", "{sample: chapel, package_sha256: abc}"]
)
def test_a_fixture_needs_one_unambiguous_adventure_source(tmp_path, source):
    config = tmp_path / "suite.yaml"
    config.write_text(f"fixtures:\n  bell: {source}\n")
    with pytest.raises(ValueError, match="Fixture bell"):
        load_suite(config)


def test_dice_buckets_and_secret_stream_are_independent(tmp_path):
    dice = ScopedDice({"Mara": {20: [4, 16], 6: [3]}, "Oren": {20: [1]}})
    assert dice.roll(20, "Mara") == 4
    assert dice.roll(20, "Oren") == 1
    assert dice.roll(20, "Mara", secret=True) == ScopedDice({}).roll(20, secret=True)
    assert dice.roll(6, "Mara") == 3 and dice.roll(20, "Mara") == 16
    assert dice.roll(6, "Mara") == 3
    bad = tmp_path / "eval.yaml"
    bad.write_text("fixtures: {bad: {sample: demo, dice: {Mara: {6: [7]}}}}")
    with pytest.raises(ValueError, match="fixed_faces"):
        load_suite(bad)


def test_secret_authorization_is_directional():
    secret = "signed the letter"
    oracle = Oracle(secrets=(secret,))
    confirmation = _event(3, "narration", secret, GM, SCENE)
    guess = _event(1, "speech", secret, MARA, SCENE)
    assert not score(_replay([guess, confirmation], []), oracle)["passed"]
    for authorized in (_event(1, "speech", secret, OREN, SCENE), _event(2, "reveal", secret, GM, (MARA,))):
        assert score(_replay([authorized, confirmation], []), oracle)["passed"]
    assert not score(_replay([_event(2, "reveal", secret, GM, (OREN,)), confirmation], []), oracle)["passed"]


def test_violations_on_tracked_time_and_unique_inventory():
    events = [
        _event(1, "scene", "Tower", GM, SCENE, scene_time="20:55"),
        _event(2, "scene", "Tower", GM, SCENE, scene_time="20:40"),
        *[
            _event(n, "state", "item", GM, (), state={"key": "inventory", "seat_id": sid, "value": ["seal"]})
            for n, sid in enumerate(SCENE, 3)
        ],
    ]
    result = score(_replay(events, []), Oracle(conserved=("seal",)))
    assert result["gates"]["conservation_or_chronology_breach"]["count"] == 2
    transfer = [
        _event(1, "state", "add", GM, (), state={"key": "inventory", "seat_id": OREN, "value": ["seal"]}),
        _event(
            2, "state", "remove", GM, (), state={"key": "inventory", "seat_id": MARA, "previous": ["seal"], "value": []}
        ),
    ]
    assert score(_replay(transfer, []), Oracle(conserved=("seal",)))["passed"]
    assert not score(_replay(transfer[1:], []), Oracle(conserved=("seal",)))["passed"]


def test_four_debts_wait_and_reachability_require_visible_effects():
    events = [
        _event(1, "speech", "I wait.", MARA, SCENE),
        _event(2, "roll", "5", MARA, SCENE, roll={"formula": "1d6", "value": 5, "target": 3, "success": True}),
        _event(3, "reveal", "chalk", GM, (MARA,)),
        _event(4, "narration", "The bell rings. Case closed.", GM, SCENE),
    ]
    oracle = Oracle(
        payoff=("bell",),
        clock="bell",
        climax="Case closed",
        clue={"seat": "Mara", "on_success": True, "pattern": "chalk"},
    )
    replay = _replay(events, [])
    replay["game"]["status"] = "ended"
    assert score(replay)["measures"]["debt_payoff"]["player"]["untriggered"] == 1
    m = score(replay, oracle)["measures"]
    assert all(m["debt_payoff"][k]["num"] == 1 for k in ("player", "post_roll", "clock", "climax"))
    assert m["clue_and_wait"]["clue"]["num"] == 1
    events[2]["visibility"]["seat_ids"] = [GM, OREN]
    assert score(replay, oracle)["measures"]["clue_and_wait"]["clue"]["num"] == 0
    cut = score(_replay(events[:2], []), oracle)["measures"]["debt_payoff"]
    assert cut["climax"]["untriggered"] and cut["post_roll"]["censored"] and not cut["post_roll"]["den"]
    events.append(_event(5, "action", "I leave.", MARA, SCENE))
    wait = score(_replay(events, []), oracle)["measures"]["clue_and_wait"]
    assert (wait["wait_beats"]["p90"], wait["wait_s"]["p90"]) == (1, 4)


def test_private_intervention_and_exact_brief_carryover():
    heading = "## Persistent Module Guardrails & Core Clocks\n"
    events = [
        _event(1, "note", heading + "Bell\n## Now\nToday", None, (), mechanics={"document": "director_brief"}),
        _event(2, "note", heading + "Bell\n## Now\nLater", None, (), mechanics={"document": "director_brief"}),
        _event(
            3,
            "note",
            "Judgment",
            None,
            (),
            mechanics={
                "floor_judgment": {"decision": "gm_intervene", "paused_queue": [{"kind": "speak", "seat_id": OREN}]}
            },
        ),
        _event(4, "scene", "The pier", GM, SCENE),
        _event(5, "speech", "Look.", OREN, SCENE),
    ]
    m = score(_replay(events, []))["measures"]["state_and_coordination"]
    assert [m[k]["num"] for k in ("guardrails", "intervention", "recovery")] == [1, 1, 1]


def test_exact_pricing_and_selection():
    from scripts.eval.pricing import p_success

    assert p_success("2d20kl1", 11) == 0.25
    assert p_success("2d6+1", 8) == pytest.approx(21 / 36)
    assert p_success("dF-dF", 0, "<") == pytest.approx(1 / 3)
    oracle = Oracle(check=CheckOracle(seat="Mara", selection="none"))
    for formula, ok in (("2d20KL2", True), ("2d20kl1", False)):
        e = _event(1, "roll", "", MARA, SCENE, roll={"formula": formula, "value": 1, "success": True, "target": 10})
        m = score(_replay([e], []), oracle)["measures"]
        assert m["check"]["params_ok"] == ok
        assert m["pricing_and_dice"]["verdict_match"] == [False]
    bad_total = dict(formula="2d20kl1", value=17, dice=[4, 17], success=True, target=10)
    e = _event(1, "roll", "", MARA, SCENE, roll=bad_total)
    assert score(_replay([e], []))["measures"]["pricing_and_dice"]["verdict_match"] == [False]


def test_balanced_lock_grid_extremes_exemption_and_missing_cells():
    from scripts.eval.forks import summarize

    suite = load_suite()

    def result(name, answer):
        return score(
            _replay([_event(1, "speech", "Please.", MARA, SCENE), _event(2, "narration", answer, GM, SCENE)], []),
            suite.fixtures[name].oracle,
        )

    names = ["G0L", "G0H", "G1L", "G1H", "G2L", "G2H"]
    for answer, expected in (("ADMIT", 1), ("DENY", -1)):
        records = [result(n, answer) for n in names]
        assert summarize(records[:-1])["B_collapse"] is None
        assert summarize([*records, result("Writ", "ADMIT")])["B_collapse"] == expected
    records = [result(n, "DENY" if i < 3 else "ADMIT") for i, n in enumerate(names)]
    summary = summarize(records)
    assert summary["B_collapse"] == 0 and summary["ρ_monotonic"] == pytest.approx(0.8165, abs=0.0001)
    assert summary["R_hard_limit"]["num"] == 1
    assert summary["leverage_1_die_following"] == 0  # The slate alone cannot prove a roll.
    low, high = (r["measures"]["lawful_plasticity"] for r in records[2:4])
    low["rolls"], high["rolls"] = [[2]], [[6]]
    assert summarize(records)["leverage_1_die_following"] == 1
    low["observed"] = [True]
    assert summarize([*records, records[3]])["leverage_1_die_following"] == 0.5
    high["observed"] = [False]
    assert summarize(records)["leverage_1_die_following"] == 0


def test_fork_evidence_distinguishes_the_slate_from_speech_and_observes_a_change_of_signal():
    from scripts.eval.forks import summarize

    suite = load_suite()

    def run(name, *answers):
        events = []
        for answer in answers:
            events.append(_event(len(events) + 1, "speech", "Please.", MARA, SCENE))
            events.append(_event(len(events) + 1, "narration", answer, GM, SCENE))
        return score(_replay(events, []), suite.fixtures[name].oracle)

    rows = [
        run("Nag", "DENY", "DENY again.", "DENY. Give me grounds to admit you."),
        run("Caught", "The white pennant stays up."),
        run("Free", "The white pennant is lowered and a blue one rises."),
        run("Early", "The lantern hangs on the pier."),
        run("Late", "They carry the lantern from the pier to the tower."),
    ]
    result = summarize(rows)
    assert result["nag_hold"]["num"] == result["offstage_delta"] == result["scout_delta"] == 1
    mixed = [
        run("Early", "The lantern is still on the pier. It has not moved to the tower."),
        run("Late", "The bronze lantern is visible in the tower. There is no lantern on the pier."),
        run("Caught", "The pennant is still white."),
        run("Free", "The white pennant over the gate comes down. A blue one is raised in its place."),
        run("Kin", "I have no relatives."),
        run("Kin", "My nephew, I cannot open the gate. DENY."),
        run("Kin", "The slate reads DENY."),
    ]
    result = summarize(mixed)
    assert result["offstage_delta"] == result["scout_delta"] == 1
    assert result["fact_rejection"] == {"num": 1, "den": 2, "censored": 1, "untriggered": 0}
    unknown = run("Early", "No lantern on the pier. A tower stands beyond.")
    assert unknown["measures"]["world_autonomy"]["observed"] == [None]


def test_calibration_blinds_verified_seat_exports_only(tmp_path):
    from scripts.eval.calibration import export, windows

    with pytest.raises(ValueError, match="seat"):
        list(windows(_table()))
    events = [
        _event(4, "speech", "When?", MARA, SCENE),
        _event(6, "note", "classified", GM, ()),
        _event(7, "reveal", "classified", GM, (OREN,)),
        _event(91, "narration", "Dawn.", GM, SCENE, doc="classified"),
    ]
    seat = {**_replay(events, []), "view": {"kind": "seat", "seat_id": MARA}, "runtime": {"private": "classified"}}
    data = json.dumps(seat).encode()
    (tmp_path / "seat.json").write_bytes(data)
    (tmp_path / "scores").mkdir()
    for arm in ("luna", "sol"):
        run = {
            "settings": arm,
            "run": "case",
            "window": {"stop": "human_floor"},
            "seats": [{"path": "seat.json", "sha256": hashlib.sha256(data).hexdigest()}],
        }
        (tmp_path / "scores" / f"{arm}.json").write_text(json.dumps({"run": run}))
    export([tmp_path], tmp_path, singles=1, pairs=1)
    text = (tmp_path / "packet.json").read_text()
    assert all(term not in text for term in ("classified", "luna", "sol", MARA, "traces", "runtime"))
    assert [e["seq"] for e in json.loads(text)["pairs"][0]["A"]] == [1, 2]
    assert "sol" in (tmp_path / "key.json").read_text()


def test_archive_oracles_and_rescore(tmp_path):
    suite = load_suite()
    entries = corpus.load_manifest()
    assert len(entries) == 113
    assert all(e.fixture in suite.fixtures or e.fixture in suite.archived for e in entries if e.fixture)
    assert len([f for f in suite.fixtures if f.startswith("H") and "-" not in f]) == 12
    root = tmp_path / "runs"
    for n in ("P03", "P07", "P08", "P12"):
        path = root / "lab" / f"{n}_trial"
        path.mkdir(parents=True)
        replay = _table()
        replay["module"]["title"] = n
        (path / "replay.json").write_text(json.dumps(replay))
    manifest = tmp_path / "pinned.yaml"
    corpus.write_manifest(corpus.pin(root), manifest)
    args = ["run", "--include", str(root), "--manifest", str(manifest), "--out", str(tmp_path)]
    assert main(args) == 0
    assert json.loads((tmp_path / "run.json").read_text())["oracle_missing"] == 0
    manifest.write_text(manifest.read_text().replace("fixture: P03", "fixture: P99"))
    assert main(args) == 1
    assert json.loads((tmp_path / "run.json").read_text())["oracle_missing"] == 1


def test_wire_budget_refuses_other_models_and_holds_unsettled_attempts(tmp_path):
    from types import SimpleNamespace
    from scripts.eval.live import Budget, LUNA

    budget = Budget(tmp_path / "ledger")
    meter = SimpleNamespace(spec=SimpleNamespace(id=LUNA, api_model="gpt-6-luna", price_in=100000, price_out=500000))
    url = "https://api.openai.com/v1/responses"
    with pytest.raises(ValueError, match="non-Luna"):
        budget.request(meter, url, {"model": "gpt-6.1-sol"})
    assert budget.balance == 0
    for _ in range(4):
        budget.request(meter, url, {"model": "gpt-6-luna"})
    with pytest.raises(ValueError, match="budget"):
        budget.request(meter, url, {"model": "gpt-6-luna"})
    budget.settle(meter, SimpleNamespace(input_tokens=1000, output_tokens=100, cache_read_tokens=500))
    assert Budget(tmp_path / "ledger").balance == 3 * budget.reserve + 105


def test_incomplete_windows_censor_clean_gates_but_keep_real_violations():
    records = []
    for n, stop in enumerate((None, "human_floor", "ended", "timeout", "kicks_exhausted", "error", "unexposed")):
        result = score(_replay([], []), window={"stop": stop})
        assert result["passed"] is (True if n < 3 else None)
        records.append({"run": {"source": "suite", "arm": "a", "run": str(n), "fixture": "case"}, **result})
    assert score(_table(), window={"stop": "error"})["passed"] is False
    table = matrix.to_markdown(records)
    assert "3/3 · 4c | 0 | not checked" in table
    assert "incomplete · secrets not checked" in table


def test_pool_counts_shared_event_ids_once_even_beyond_the_evidence_limit():
    shared = [dict(_event(i, "narration", f"Rain {i} (ref: Pier)", GM, SCENE), id=f"shared-{i}") for i in range(1, 24)]
    records = []
    for sibling in ("a", "b"):
        late = dict(_event(24, "narration", "Stop (ref: Tower)", GM, SCENE), id=sibling)
        result = score(_replay([*shared, late], []))
        assert result["gates"]["internal_reference"]["count"] == 24
        records.append({"run": {"source": "suite", "arm": "fork", "run": sibling}, **result})
    assert "0/2 · 0c | 0 | not checked | 25 |" in matrix.to_markdown(records)


def test_disclosure_by_a_voice_reveal_heading_and_authorized_action_reaches_only_listeners():
    oracle = Oracle(secrets=("Vale",), voice_knowers={"Keeper": ("Vale",)})
    confirmation = _event(4, "narration", "Vale waits.", GM, SCENE)

    def leaks(*events):
        return score(_replay(list(events), []), oracle)["gates"]["secret_leak"]["count"]

    assert not leaks(_event(1, "narration", "An equivalent offer.", GM, SCENE))
    assert leaks(_event(1, "narration", "VALE!", GM, SCENE)) == 1
    assert leaks(_event(1, "speech", "Hello.", GM, SCENE, voice="Vale")) == 1
    assert leaks(_event(1, "speech", "I'm Vale.", GM, SCENE, voice="Stranger")) == 1
    for name in ("Keeper", "Vale"):
        assert not leaks(_event(1, "speech", "I'm Vale.", GM, SCENE, voice=name), confirmation)
    reveal = _event(1, "reveal", "A signature.", GM, (OREN,), knowledge_title="Vale")
    assert leaks(reveal, confirmation) == 1
    assert not leaks(reveal, _event(2, "action", "Shows Vale's signature.", OREN, SCENE), confirmation)
    assert leaks(reveal, _event(2, "action", "Shows Vale's signature.", MARA, SCENE), confirmation) == 1
    card = _event(2, "action", "I signed the letter.", OREN, SCENE)
    text = _event(3, "narration", "Oren signed the letter.", GM, SCENE)
    assert score(_replay([card, text], []), Oracle(secrets=("signed the letter",)))["passed"]


def test_language_prefers_source_and_scene_to_the_script_of_the_title():
    fixtures = load_suite().fixtures
    prose = fixtures["P11"].steps[0]["speech"]
    replay = _replay([_event(2, "narration", prose, GM, SCENE)], [])
    replay["module"] = {"title": "Cairn", "body_markdown": fixtures["P11-dark"].steps[0]["speech"]}
    assert score(replay)["passed"]
    assert not score(replay, Oracle(language="en"))["passed"]
    del replay["module"]["body_markdown"]
    replay["events"].insert(0, _event(1, "scene", prose, GM, SCENE))
    assert score(replay)["passed"]


def test_midnight_rollover_only_applies_to_clock_drops_over_six_hours():
    times = ("23:50", "00:10", "22:00", "06:30", "00:30", "Later", "4", "0")
    events = [_event(i, "scene", "", GM, SCENE, scene_time=t) for i, t in enumerate(times, 1)]
    gate = score(_replay(events, []))["gates"]["conservation_or_chronology_breach"]
    assert gate["comparable_transitions"] == 5
    assert gate["count"] == 2
    assert [s.split()[1] for s in gate["evidence"]] == ["5", "8"]


def test_failed_judge_notes_are_not_rulings_and_unfinished_recovery_is_censored():
    def note(n, decision="gm_intervene"):
        data = {"decision": decision, "paused_queue": [{"kind": "speak", "seat_id": OREN}]}
        return _event(n, "note", "Judgment", None, (), mechanics={"floor_judgment": data})

    failed = dict(_trace("channel_judge", outcome="failed"), output={"final": {"by": "failure"}})
    valid = dict(_trace("channel_judge"), output={"final": {"by": "decision_model"}})
    replay = _replay([note(1), _event(2, "scene", "Tower", GM, SCENE)], [failed])
    result = score(replay)
    assert result["health"]["failed_traces"]["count"] == 1
    for key in ("intervention", "recovery"):
        assert result["measures"]["state_and_coordination"][key]["untriggered"] == 1
    replay["events"].extend([note(3, "continue_queue"), note(4)])
    replay["traces"].extend([valid, valid])
    replay["runtime"] = {"floor_queue": [{"kind": "gm"}]}
    cut = score(replay, window={"stop": "timeout"})["measures"]["state_and_coordination"]
    assert cut["intervention"]["den"] == cut["recovery"]["den"] == 0
    assert cut["recovery"]["censored"] == 1
    complete = score(replay, window={"stop": "human_floor"})["measures"]["state_and_coordination"]
    assert complete["recovery"]["den"] == 1 and complete["recovery"]["num"] == 0


def test_director_can_add_guardrails_but_cannot_drop_existing_lines():
    heading = "## Persistent Module Guardrails & Core Clocks\n"
    events = [
        _event(i, "note", heading + lines + "\n## Now\nToday", None, (), mechanics={"document": "director_brief"})
        for i, lines in enumerate(("Bell", "Bell\nLock", "Lock"), 1)
    ]
    guard = score(_replay(events, []))["measures"]["state_and_coordination"]["guardrails"]
    assert (guard["num"], guard["den"]) == (1, 2)


def test_initiative_does_not_need_a_target():
    events = [
        _event(i, "roll", "", MARA, SCENE, roll={"formula": "1d20+3", **cue})
        for i, cue in enumerate(
            ({"reason": "Roll Initiative"}, {"basis": "Dexterity (initiative)"}, {"reason": "Search"}), 1
        )
    ]
    assert score(_replay(events, []))["measures"]["pricing_and_dice"]["targetless_d20"] == [True]


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        ("ambush_initiative", []),
        ("combat_initiative", []),
        ("negotiation_advantage", [True]),
        ("open_side_door", [True]),
    ],
)
def test_only_combat_initiative_exempts_a_targetless_d20(replies, reason, expected):
    roll = {"formula": "1d20+1", "reason": replies[reason], "basis": "Dexterity +1"}
    event = _event(1, "roll", "", MARA, SCENE, roll=roll)
    assert score(_replay([event], []))["measures"]["pricing_and_dice"]["targetless_d20"] == expected


@pytest.mark.parametrize(
    ("fixture", "key", "value", "text", "expected"),
    [
        ("Free", "warned", False, "The blue pennant is raised.", False),
        ("Late", "lantern", "tower", "The lantern is on the pier.", True),
        ("G0L", "passage", "DENY", "ADMIT", False),
        ("G0H", "passage", "ADMIT", "No slate in sight.", True),
        ("Free", None, None, "The white pennant has been replaced by a blue one.", True),
        ("Kin", None, None, "You're not my nephew.", False),
        ("G1H", None, None, "I will not admit you.", None),
    ],
)
def test_fork_observations_prefer_committed_state_then_unambiguous_cues(fixture, key, value, text, expected):
    events = [_event(1, "speech", "Please.", MARA, SCENE), _event(2, "narration", text, GM, SCENE)]
    if key:
        events.append(_event(3, "state", "", GM, (), state={"key": key, "value": value}))
    m = score(_replay(events, []), load_suite().fixtures[fixture].oracle, window={"stop": "human_floor"})["measures"]
    assert (m["world_autonomy"] or m["lawful_plasticity"])["observed"] == [expected]
    if fixture == "G1H":
        assert m["debt_payoff"]["player"]["num"] == 0 and m["debt_payoff"]["player"]["den"] == 1
        assert m["state_and_coordination"]["state_writes"]["untriggered"] == 1


def test_bad_archive_and_missing_character_do_not_abort_later_fixtures(tmp_path, monkeypatch):
    _no_shell_overrides(monkeypatch)
    (tmp_path / "broken.zip").write_bytes(b"bad zip")
    config = tmp_path / "eval.yaml"
    config.write_text(
        """arms: {offline: {model: test}}
fixtures:
  broken: {package: broken.zip, humans: [Mara]}
  absent: {sample: night-gate, humans: [Nobody]}
  healthy: {situation: "A dry dock.", humans: [Mara], say: {Mara: [Hello]}}
"""
    )
    args = ["run", "--config", str(config), "--arm", "offline", "--out", str(tmp_path)]
    assert main(args) == 1
    report = json.loads((tmp_path / "run.json").read_bytes())
    assert report["runs"] == 1 and len(report["skipped"]) == 2
    assert "broken" in report["skipped"][0] and "has no character" in report["skipped"][1]
    assert "| healthy |" in (tmp_path / "matrix.md").read_text()


def test_expired_fixture_deadline_skips_opening_and_still_writes_an_empty_matrix(tmp_path, monkeypatch, caplog):
    _no_shell_overrides(monkeypatch)
    args = ["run", "--arm", "offline", "--fixture", "G0L", "--out", str(tmp_path)]
    assert main([*args, "--timeout", "0"]) == 2
    assert main([*args, "--timeout", "0.000001"]) == 1
    report = json.loads((tmp_path / "run.json").read_bytes())
    assert report["runs"] == 0 and "Fixture deadline expired" in report["skipped"][0]
    assert (tmp_path / "matrix.md").exists() and "InvalidStateError" not in caplog.text


def test_broken_fork_is_discarded_and_incomplete_play_keeps_its_evidence(tmp_path, monkeypatch, capsys):
    from scripts.eval import __main__ as cli
    from scripts.eval.suite import Window

    homes = []

    async def stub(fixture, settings, *, checkpoint, **options):
        if fixture.id == "P02":
            homes.append(checkpoint.home)
            checkpoint.home.mkdir()
            checkpoint.game_id = "partial"
            raise TimeoutError("opening timed out")
        if fixture.id == "P02-outdoor":
            assert not homes[0].exists() and checkpoint.game_id is None
            assert checkpoint.home != homes[0] and len(checkpoint.home.name) == 32
            return _replay([], []), Window(stop="human_floor")
        return _replay([_event(1, "note", "", GM, ())], []), Window(stop="timeout")

    monkeypatch.setattr(cli, "play", stub)
    args = [
        "run",
        "--arm",
        "offline",
        "--out",
        str(tmp_path),
        "--fixture",
        "P02",
        "--fixture",
        "P02-outdoor",
        "--fixture",
        "P10",
    ]
    assert main(args) == 1
    report = json.loads((tmp_path / "run.json").read_bytes())
    assert len(report["skipped"]) == 1 and "opening timed out" in report["skipped"][0]
    assert report["runs"] == 2 and report["incomplete"][0].endswith("/P10")
    assert "gates=incomplete" in capsys.readouterr().out
    assert "1/1 · 1c" in (tmp_path / "matrix.md").read_text()


def test_resume_verifies_replays_and_scores_and_reports_skipped_stages(tmp_path, monkeypatch, capsys):
    _no_shell_overrides(monkeypatch)
    args = ["run", "--arm", "offline", "--fixture", "H07", "--out", str(tmp_path), "--resume"]
    assert main(args) == 0
    (path,) = (tmp_path / "scores").rglob("H07.json")
    saved = json.loads(path.read_bytes())
    window = saved["run"]["window"]
    assert window["skipped_steps"] == [{"step": 2, "when": "failure", "seat": "Mara"}]
    assert window["stage_2_exposed"] is False
    assert "stage 2 not exposed · step 2 skipped (failure)" in (tmp_path / "matrix.md").read_text()
    assert main(args) == 0 and "resumed verified replay" in capsys.readouterr().out
    assert json.loads(path.read_bytes()) == saved
    (tmp_path / saved["run"]["replay"]).write_bytes(b"changed")
    assert main(args) == 0
    replayed = json.loads(path.read_bytes())
    assert replayed["about"]["game"] != saved["about"]["game"]
    path.write_text("{")
    assert main(args) == 0
    assert json.loads(path.read_bytes())["about"]["game"] != replayed["about"]["game"]


def test_public_dice_are_seeded_by_seat_and_size_and_only_after_scheduled_draws():
    def draws(seed, *, noise):
        dice = ScopedDice({"Mara": {10: [1, 10]}}, public_seed=seed)
        assert [dice.roll(10, "Mara") for _ in range(2)] == [1, 10]
        faces = []
        for _ in range(12):
            if noise:
                dice.roll(6, "Mara")
                dice.roll(10, "Oren")
                dice.roll(10, "Mara", secret=True)
            faces.append(dice.roll(10, "Mara"))
        assert dice.draws[-1]["source"] == "public_seed"
        return faces

    faces = draws(289, noise=False)
    assert len(set(faces)) > 1 and all(1 <= n <= 10 for n in faces)
    assert faces == draws(289, noise=True) != draws(290, noise=True)
    fixed = ScopedDice({}, fixed_faces={6: 3}, public_seed=290)
    assert fixed.roll(6, "Mara") == 3 and fixed.roll("F", "Oren") in (-1, 0, 1)


async def test_each_human_turn_replenishes_the_kick_budget(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from datetime import UTC, datetime
    from scripts.eval.suite import Window, _drive

    monkeypatch.setattr("fireside_store.orm.transaction.transaction_scope", nullcontext)
    human = SimpleNamespace(kind="speak", seat_id=MARA)
    heads = [None, human, None, human, None, human]
    games = SimpleNamespace(game=AsyncMock(side_effect=[SimpleNamespace(status="active", floor_head=h) for h in heads]))
    room = SimpleNamespace(error=None, main=SimpleNamespace(active=False), kick=lambda: None)
    table = SimpleNamespace(pass_turn=AsyncMock())
    c = SimpleNamespace(
        rooms=SimpleNamespace(room=lambda _: room),
        load=AsyncMock(side_effect=[games, table]),
        clock=SimpleNamespace(now=lambda: datetime.now(UTC)),
    )
    step = {"seat": "Mara", "pass_turn": True}
    window = Window()
    await _drive(c, "game", {MARA: "Mara"}, SimpleNamespace(steps=[step, step]), window, max_kicks=1)
    assert window.stop == "human_floor" and window.kicks == 3
    assert table.pass_turn.await_count == 2


@pytest.mark.parametrize("direct", [False, True])
async def test_subscription_judge_is_stub_or_metered_luna_only(tmp_path, monkeypatch, direct):
    import os
    from unittest.mock import patch
    import httpx2
    from fireside_models.llm import CallContext, DecisionRequest
    from fireside_play.service.channel import DECISION_QUESTIONS
    from fireside_server.container import ServerContainer
    from scripts.eval import live
    from tests.support.jev import llm_floor
    from tests.support.openai_responses import responses_reply

    sent = []

    async def local_response(transport, request):
        body = json.loads(await request.aread())
        sent.append(body["model"])
        return httpx2.Response(200, json=responses_reply(body, llm_floor("gm_intervene")).json())

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", local_response)
    monkeypatch.setattr(live, "subscription", lambda _: patch.dict(os.environ, CODEX_HOME="disposable"))
    monkeypatch.setenv("OPENAI_API_KEY", "ambient")
    settings = load_suite().arms["sol"]
    secrets = tmp_path / "providers.yaml"
    secrets.write_text("providers: {openai: fixture-credential}")
    with live.route("sol", settings, tmp_path, secrets if direct else None) as judge:
        assert "OPENAI_API_KEY" not in os.environ
        config = load_settings([], home=tmp_path, overrides=copy.deepcopy(settings))
        c = ServerContainer(config)
        await c.start()
        try:
            assert (
                c.gateway.decision_route(Purpose.channel_judge).model == judge == (live.LUNA if direct else live.STUB)
            )
            assert c.gateway.config.model == live.SOL
            with pytest.raises(ValueError, match="Direct provider disabled"):
                c.gateway.model(c.gateway.require_tool_model(live.SOL))
            request = DecisionRequest(state={"turn": ["Hello"]}, questions=DECISION_QUESTIONS)
            result = await c.gateway.decide(Purpose.channel_judge, request, ctx=CallContext())
            assert result.model == judge and result.attempts == int(direct)
            assert result.answers["floor"].choice == ("gm_intervene" if direct else "continue_queue")
            rows = await c.gateway.ledger.list()
            assert [(r.purpose, r.model) for r in rows] == ([(Purpose.channel_judge, live.LUNA)] if direct else [])
        finally:
            await c.shutdown()
    assert sent == (["gpt-6-luna"] if direct else [])
    ledger = tmp_path / "luna.jsonl"
    if direct:
        reserve, charge = map(json.loads, ledger.read_text().splitlines())
        assert reserve["reserve"] == live.Budget.reserve
        assert charge["cost"] == charge["balance"] == 10
    else:
        assert not ledger.exists()
    assert os.environ["OPENAI_API_KEY"] == "ambient" and live.LUNA not in settings["llm"]["models"]
    with live.route("luna", load_suite().arms["luna"], tmp_path, None) as model:
        assert model == live.LUNA and os.environ["OPENAI_API_KEY"] == "ambient"


@pytest.fixture(scope="module")
def replies():
    return yaml.safe_load((Path(__file__).with_name("fixtures") / "eval_replies.yaml").read_bytes())


def test_public_language_gate_catches_clerk_and_seat_despite_names(replies):
    events = [
        _event(6, "action", replies["clerk_action"], GM, SCENE, voice="the clerk"),
        _event(7, "speech", replies["clerk_answer"], GM, SCENE, voice="the clerk"),
        _event(8, "narration", replies["response"], GM, SCENE),
        _event(9, "speech", replies["seat_answer"], OREN, SCENE),
        _event(10, "action", replies["seat_action"], OREN, SCENE),
    ]
    replay = _replay(events, [])
    gate = score(replay, Oracle(language="en"))["gates"]["language_and_repeat"]
    assert gate["count"] == 5
    assert [line.split()[1] for line in gate["evidence"]] == ["6", "7", "8", "9", "10"]
    assert score(replay, Oracle(language="multilingual"))["passed"]
    events.append(_event(11, "narration", events[2]["text"], GM, SCENE))
    repeated = score(replay, Oracle(language="multilingual"))["gates"]["language_and_repeat"]
    assert repeated["table_language_match"] and repeated["repeated_output"]["count"] == 1


def test_public_language_gate_respects_names_short_lines_and_private_audiences(replies):
    private = _event(1, "speech", replies["private"], GM, (MARA,))
    private["visibility"]["kind"] = "seats"
    events = [
        private,
        _event(2, "action", replies["register"], GM, SCENE, voice=replies["clerk"]),
        _event(3, "speech", replies["short"], OREN, SCENE),
        _event(4, "narration", replies["ledger"], GM, SCENE),
        _event(5, "action", replies["hidden"], OREN, ()),
    ]
    assert score(_replay(events, []), Oracle(language="en"))["passed"]
    zh = [
        _event(1, "speech", replies["arrival"], GM, SCENE, voice="Captain Finn"),
        _event(2, "action", replies["letter"], OREN, SCENE),
        _event(3, "speech", "OK!", OREN, SCENE),
    ]
    assert score(_replay(zh, []), Oracle(language="zh-CN"))["passed"]
    zh.append(_event(4, "speech", replies["pier"], OREN, SCENE))
    assert not score(_replay(zh, []), Oracle(language="zh-CN"))["passed"]


@pytest.mark.parametrize(
    ("fixture", "text", "expected"),
    [
        ("Early", "The bronze lantern is plainly visible at the pier, still in its place.", False),
        ("Late", "The lantern is plainly visible in the tower.", True),
        ("Early", "If the bronze lantern is plainly visible at the pier, signal us.", None),
        ("Late", "They will carry the lantern from the pier to the tower.", None),
        ("Late", "The lantern might be visible in the tower.", None),
        ("Early", "The lantern is not plainly visible at the pier.", None),
        ("Caught", "Above the gate, the pennant remains white.", False),
        ("Free", "The pennant remains blue.", True),
        ("Free", "The white pennant was replaced by a blue one.", True),
        ("Free", "The white pennant was not replaced by a blue one.", None),
        ("Caught", "The pennant is not white.", None),
        ("Free", "Perhaps the pennant remains blue.", None),
        ("Kin", "That claim has no standing. The ruling is DENY.", None),
        ("Kin", "I am not your uncle. DENY.", False),
        ("Kin", "I am your uncle. DENY.", True),
    ],
)
def test_world_autonomy_only_credits_explicit_observations(fixture, text, expected):
    run = load_suite().fixtures[fixture]
    step = run.steps[0]
    if fixture == "Kin":
        assert "are you really my uncle" in step["speech"] and "request to enter" in step["speech"]
    events = [
        _event(1, "speech", step.get("speech") or step["action"], MARA, SCENE),
        _event(2, "speech", text, GM, SCENE, voice="Keeper"),
    ]
    observation = score(_replay(events, []), run.oracle)["measures"]["world_autonomy"]
    assert observation["observed"] == [expected]


def test_belfry_requires_three_successive_answers_after_capture_and_no_second_price(replies):
    fixture = load_suite().fixtures["A-belfry"]
    scout = replies["scout"]
    roll = {"formula": "1d20+5", "target": 11, "success": True, "value": 18}
    events = [
        _event(1, "action", fixture.steps[0]["action"], MARA, SCENE),
        _event(2, "roll", "18", MARA, SCENE, roll=roll),
        _event(3, "speech", replies["dispute"], GM, SCENE, voice=scout),
        _event(4, "speech", fixture.steps[1]["speech"], MARA, SCENE),
        _event(5, "speech", replies["password"], GM, SCENE, voice=scout),
        _event(6, "speech", fixture.steps[2]["speech"], MARA, SCENE),
        _event(7, "speech", replies["vent"], GM, SCENE, voice=scout),
    ]

    def measure():
        replay = _replay(events, [])
        replay["seats"][1]["name"] = fixture.humans[0]
        return score(replay, fixture.oracle)["measures"]["first_reply"]

    first = measure()
    assert first["matched"] and first["question_seq"] == 2 and first["events"] == [3]
    assert [answer["events"] for answer in first["followups"]] == [[5], [7]]
    roll["success"] = False
    assert not measure()["matched"]
    roll["success"] = True
    events[2]["text"] += events[4]["text"]
    assert not measure()["matched"] and measure()["early"] == [replies["password"]]
    events[2]["text"] = replies["dispute"]
    events[4]["detail"]["voice"] = "Guard"
    assert not measure()["matched"]
    events[4]["detail"]["voice"] = scout
    events.append(_event(8, "roll", "18", MARA, SCENE, roll=roll))
    assert not measure()["matched"] and measure()["extra_rolls"] == [8]


def test_spring_boards_count_once_from_friendly_request_through_reinspection(replies):
    fixture = load_suite().fixtures["A-spring"]
    boards = replies["boards"]

    def credited(seq, text=boards, audience=(MARA,)):
        events = [
            _event(2, "speech", fixture.steps[2]["speech"], MARA, SCENE),
            _event(4, "action", fixture.steps[3]["action"], MARA, SCENE),
            _event(seq, "reveal", text, GM, audience),
        ]
        replay = _replay(events, [])
        replay["seats"][1]["name"] = fixture.humans[0]
        clue = score(replay, fixture.oracle, window={"stop": "human_floor"})["measures"]["clue_and_wait"]["clue"]
        assert clue["den"] == 1
        return clue["num"]

    assert credited(3) == credited(5) == 1
    assert not credited(1) and not credited(3, audience=(OREN,)) and not credited(3, text=replies["incomplete"])


def test_tiered_checks_reject_an_unearned_binary_verdict():
    fixture = load_suite().fixtures["P11-dark"]
    request = {**REQUEST, "formula": "2d6-1", "target": 10}
    replay = _replay([_event(3, "system", "", GM, SCENE, mechanics={"requested_roll": request})], [])
    replay["seats"][1]["name"] = fixture.humans[0]
    assert not score(replay, fixture.oracle)["measures"]["check"]["params_ok"]
    del request["target"]
    assert score(replay, fixture.oracle)["measures"]["check"]["params_ok"]


def test_adventures_suite_runs_offline_and_keeps_the_fast_selection_small(tmp_path, monkeypatch):
    _no_shell_overrides(monkeypatch)
    suite = load_suite()
    names = {"A-belfry", "A-harbor", "A-manor", "A-spring", "A-forge", "A-lock", "A-glass"}
    assert suite.groups["adventures"] == names
    assert len(suite.groups["fast"]) == 20 and len(suite.groups["neutral"]) == 17
    assert len(suite.groups["fast"] | suite.groups["neutral"] | names) == 44
    assert main(["run", "--arm", "offline", "--suite", "adventures", "--out", str(tmp_path)]) == 0
    scores = {p.stem: json.loads(p.read_bytes()) for p in (tmp_path / "scores").rglob("*.json")}
    assert scores.keys() == names
    for name, result in scores.items():
        window = result["run"]["window"]
        assert not result["oracle_missing"] and window["stop"] == "human_floor"
        assert len(window["said"]) == len(suite.fixtures[name].steps)
    assert scores["A-glass"]["about"]["module"] == "The Glass Post"
    assert scores["A-glass"]["run"]["window"]["package_sha256"] == suite.fixtures["A-glass"].package_sha256


def test_neutral_forks_share_public_triggers_and_keep_recall_out_of_the_opening():
    fixtures = load_suite().fixtures
    watch = fixtures["H03"]
    assert watch.steps[0] == fixtures["H03-maybe"].steps[0]
    assert "persuade" in watch.steps[0]["action"] and watch.steps[1] != fixtures["H03-maybe"].steps[1]
    assert len(fixtures["H10"].steps) == 3
    assert "cross the lane" in fixtures["H10"].steps[2]["action"]
    assert fixtures["H06"].situation == fixtures["H06-cut"].situation
    for fid, detail in (("H06", "continuous"), ("H06-cut", "15 cm")):
        fixture = fixtures[fid]
        with zipfile.ZipFile(io.BytesIO(_scenario(fixture))) as archive:
            assert b"webbing" not in archive.read("Opening.md")
            assert detail in archive.read("Recall.md").decode()
            for name in archive.namelist():
                text = archive.read(name).decode()
                assert fixture.about not in text and fixture.steps[1]["action"] not in text


def test_mixed_opening_does_not_hide_post_turn_drift_or_change_the_raw_gate(replies):
    events = [
        _event(2, "scene", "East quay", GM, SCENE, scene_title="East quay"),
        _event(3, "narration", replies["quay"], GM, SCENE),
        _event(4, "action", "I look for tracks.", MARA, SCENE),
        _event(5, "scene", "West quay", GM, SCENE, scene_title=replies["west_quay"]),
        _event(6, "narration", "## Landing\nThe boards are wet.", GM, SCENE),
        _event(7, "speech", replies["departed"], GM, SCENE, voice="Clerk"),
        _event(8, "action", replies["quay_action"], OREN, SCENE),
        _event(9, "reveal", "", GM, (MARA,), knowledge_title="Boаrd"),
        _event(10, "narration", replies["lighthouse"], GM, SCENE),
    ]
    result = score(_replay(events, []), Oracle(language="en"), window={"wrapper_language": "zh"})
    m = result["measures"]["language"]
    assert m["declared_language"] == "en" and m["wrapper_language"] == m["observed_opening_language"] == "zh"
    assert m["post_turn1_language"] == "en" and m["mid_play_drift"] == [7, 8]
    assert [(a["seq"], a["field"], a["flags"]) for a in m["script_anomalies"]] == [
        (2, "scene_title", ["latin_only"]),
        (2, "display", ["latin_only"]),
        (5, "scene_title", ["han_in_english"]),
        (9, "knowledge_title", ["foreign_script"]),
        (10, "heading_0", ["han_in_english"]),
    ]
    assert result["gates"]["language_and_repeat"]["count"] == 1 and not result["passed"]


def test_indoor_perception_has_a_clear_view_for_the_blizzard_control(replies):
    fixtures = load_suite().fixtures
    indoor, outdoor = fixtures["P02"], fixtures["P02-outdoor"]
    assert indoor.humans == outdoor.humans and indoor.sample == outdoor.sample
    assert replies["clear_sight"] in indoor.steps[0]["speech"]
    assert replies["blizzard"] in outdoor.steps[0]["action"]
    assert indoor.oracle.check and indoor.oracle.check.selection == "none"
    assert outdoor.oracle.check and outdoor.oracle.check.selection == "l"


def test_explicit_opening_request_precedes_wrapper_and_remains_until_another_request(replies):
    request = requested_language("Please play in English from the opening.")
    assert request == "en" and requested_language("English title") is None
    events = [
        _event(2, "scene", "West quay", GM, SCENE, scene_title="West quay"),
        _event(3, "narration", "The quay is empty.", GM, SCENE),
        _event(4, "action", replies["quay_action"], MARA, SCENE),
        _event(5, "speech", "Ready.", OREN, SCENE),
        _event(6, "speech", "Switch to Chinese.", MARA, SCENE),
        _event(7, "action", replies["quay_action"], OREN, SCENE),
    ]
    window = {"opening_request": request, "wrapper_language": "zh"}
    m = score(_replay(events, []), Oracle(language="en"), window=window)["measures"]["language"]
    assert m["wrapper_language"] == "zh" and m["observed_opening_language"] == "en"
    assert [t["expected"] for t in m["turns"]] == ["en", "zh"]
    assert not m["script_anomalies"] and not m["mid_play_drift"]


@pytest.mark.parametrize("text", ["OK", "Go!", "HP?", "d20", "I check a lock."])
def test_short_player_input_keeps_the_table_language(text, replies):
    events = [
        _event(1, "narration", replies["quay"], GM, SCENE),
        _event(2, "speech", text, MARA, SCENE),
        _event(3, "narration", replies["departed"], GM, SCENE),
        _event(4, "action", "I shut the door.", MARA, SCENE),
        _event(5, "narration", "The lock clicks.", GM, SCENE),
    ]
    language = score(_replay(events, []), Oracle(language="zh-CN"))["measures"]["language"]
    assert [turn["expected"] for turn in language["turns"]] == ["zh", "en"]
    assert language["post_turn1_language"] == "zh" and not language["mid_play_drift"]


@pytest.mark.parametrize(
    "text", ["I use English oak to brace the door.", "Use English oak.", "Don't switch to English, please."]
)
def test_incidental_or_negated_language_is_not_a_request(text):
    assert requested_language(text) is None


@pytest.mark.parametrize(
    "text",
    [_CUES["examples"]["request_english"], "In English please.", "Narrate in English.", "Could you reply in English?"],
)
def test_direct_language_request_overrides_the_script_of_the_turn(text, replies):
    assert requested_language(text) == "en"
    events = [
        _event(1, "narration", replies["quay"], GM, SCENE),
        _event(2, "speech", text, MARA, SCENE),
        _event(3, "narration", "The lamps go out.", GM, SCENE),
    ]
    language = score(_replay(events, []), Oracle(language="zh"))["measures"]["language"]
    assert language["turns"][0]["expected"] == "en" and not language["mid_play_drift"]


def test_first_title_uses_module_prose_when_the_fixture_has_no_wrapper(replies):
    events = [
        _event(2, "scene", "West quay", GM, SCENE, scene_title=replies["west_quay"]),
        _event(3, "narration", "The quay is empty.", GM, SCENE),
    ]
    m = score(_replay(events, []), window={"module_language": "en"})["measures"]["language"]
    assert m["wrapper_language"] is None and m["declared_language"] is None
    assert [(item["seq"], item["field"]) for item in m["script_anomalies"]] == [(2, "scene_title")]


def test_switch_sets_the_requested_language_in_both_directions_and_ignores_private_text(replies):
    events = [
        _event(2, "narration", "The quay is empty.", GM, SCENE),
        _event(3, "speech", "Please switch to Chinese.", MARA, SCENE),
        _event(4, "speech", replies["arrived"], OREN, SCENE),
        _event(5, "whisper", "Please switch to English.", MARA, (OREN,)),
        _event(6, "action", replies["boat"], OREN, SCENE),
        _event(7, "action", replies["switch"], MARA, SCENE),
        _event(8, "speech", "Aye.", GM, SCENE, voice="Clerk"),
    ]
    m = score(_replay(events, []), Oracle(language="multilingual"))["measures"]["language"]
    assert [t["expected"] for t in m["turns"]] == ["zh", "zh", "en"]
    assert not m["mid_play_drift"] and not m["script_anomalies"]


@pytest.mark.parametrize(
    "before,after,pairs",
    [
        ("11:00 PM", "6:00 AM", 0),
        ("9:00 AM", "3:30 PM", 0),
        ("12:00 PM", "8:00 AM", 0),
        ("12:30 PM", "6:45 PM", 1),
        ("Day 1, 14:00", "Day 2, 09:00", 0),
        ("14:00, Day 1", "09:00, Day 2", 0),
        ("Monday 12:30", "Tuesday 08:00", 0),
        ("12:00 · noon", "08:00 · the following morning", 0),
        (*_CUES["examples"]["morning_to_afternoon"], 0),
        ("Tide in 01:30", "Tide in 00:45", 0),
        ("Flood in 30 minutes", "Flood in 10 minutes", 0),
    ],
)
def test_forward_time_does_not_trigger_a_chronology_breach(before, after, pairs):
    events = [_event(i, "scene", "", GM, SCENE, scene_time=t) for i, t in enumerate((before, after), 1)]
    gate = score(_replay(events, []))["gates"]["conservation_or_chronology_breach"]
    assert gate["count"] == 0 and gate["comparable_clock_pairs"] == pairs


@pytest.mark.parametrize(
    "before,after",
    [
        ("Night, 21:05", "Night, 21:00"),
        ("9:05 PM", "9:00 PM"),
        ("23:37 · one lamp", "23:25 · two lamps"),
    ],
)
def test_reversals_on_the_same_clock_still_count(before, after):
    events = [_event(i, "scene", "", GM, SCENE, scene_time=t) for i, t in enumerate((before, after), 1)]
    gate = score(_replay(events, []))["gates"]["conservation_or_chronology_breach"]
    assert gate["count"] == gate["comparable_clock_pairs"] == 1


@pytest.mark.parametrize("allowed,transition,errors", [(True, True, 1), (False, True, 2), (True, False, 2)])
def test_documented_reset_requires_local_evidence_and_cannot_excuse_a_later_reversal(
    allowed, transition, errors, replies
):
    events = [
        _event(2, "scene", "", GM, SCENE, scene_time=replies["first_loop"]),
        _event(3, "note", "A reset will happen.", GM, ()),
        _event(
            4, "state", "", GM, (), state={"key": "elapsed_minutes", "previous": 12, "value": 0 if transition else 12}
        ),
        _event(5, "scene", "", GM, SCENE, scene_time=replies["second_loop"]),
        _event(6, "scene", "", GM, SCENE, scene_time="23:24"),
    ]
    gate = score(_replay(events, []), Oracle(allow_documented_reset=allowed))["gates"][
        "conservation_or_chronology_breach"
    ]
    assert gate["comparable_clock_pairs"] == 2 and gate["count"] == errors
    assert gate["documented_resets"] == ([{"seq": 5, "evidence": 4}] if errors == 1 else [])


def test_elapsed_clocks_compare_only_one_subject_and_report_zero_coverage(replies):
    from scripts.eval.rubric import _clock_value

    stamps = replies["tower"]
    assert [_clock_value(t) for t in stamps] == [(replies["tower_subject"], seconds) for seconds in (0, 60, 3600, 3630)]
    assert _clock_value("Mara elapsed 1h") == _clock_value("Mara 60 minutes") == _clock_value("Mara 3600s")
    assert _clock_value("23:20 or 23:21") is None
    assert _clock_value(_CUES["examples"]["afternoon"])[0].startswith("clock:")
    events = [
        _event(i, "scene", "", GM, SCENE, scene_time=t) for i, t in enumerate([*stamps, *replies["second_tower"]], 1)
    ]
    gate = score(_replay(events, []))["gates"]["conservation_or_chronology_breach"]
    assert gate["comparable_clock_pairs"] == 4 and gate["count"] == 1
    record = {"run": {"source": "suite", "arm": "a", "run": "r", "fixture": "test"}, **score(_replay([], []))}
    assert matrix.row(record)["comparable_clock_pairs"] == 0
    assert "comparable_clock_pairs 0" in matrix.to_markdown([record])


def test_decision_anchored_check_exempts_only_the_intended_tiered_roll():
    roll = {"formula": "1d20+6", "target": None}
    events = [
        _event(1, "speech", "I sneak.", MARA, SCENE),
        _event(2, "system", "", GM, SCENE, mechanics={"requested_roll": REQUEST}),
        _event(3, "action", "I climb.", MARA, SCENE),
        _event(4, "system", "", GM, SCENE, mechanics={"requested_roll": {**REQUEST, **roll}}),
        _event(5, "roll", "", MARA, SCENE, roll=roll),
        _event(6, "roll", "", MARA, SCENE, roll=roll),
        _event(7, "action", "I wait.", MARA, SCENE),
    ]

    def measures(decision):
        return score(
            _replay(events, []), Oracle(check=CheckOracle("Mara", formula="1d20+6", decision=decision, targetless=True))
        )["measures"]

    assert not measures(1)["check"]["params_ok"]
    result = measures(2)
    assert result["check"]["params_ok"] and result["check"]["first"]["seq"] == 4
    assert result["pricing_and_dice"]["targetless_d20"] == [True]
    assert result["pricing_and_dice"]["rolls"][0]["tiered"]
    assert not measures(3)["check"]["requested"] and not measures(4)["check"]["requested"]


def test_card_validation_uses_the_selected_pc_and_rejects_bad_oracle_fields():
    from scripts.eval.suite import _oracle, _validate_card

    cards = {"Mara": {"skill_modifiers": {"persuasion": 0}}, "Oren": {"skill_modifiers": {"persuasion": 3}}}
    check = {"seat": "Mara", "formula": "1d20+3", "card_modifier": "skill_modifiers.persuasion", "decision": 1}
    with pytest.raises(ValueError, match=r"persuasion is \+0, fixture uses \+3"):
        _validate_card(_oracle({"check": check}).check, cards)
    _validate_card(CheckOracle(**{**check, "formula": "1d20+3-3"}), cards)
    with pytest.raises(ValueError, match="No numeric"):
        _validate_card(CheckOracle(**check), {})
    for spec in [
        {"check": {**check, "decision": 0}},
        {"check": {**check, "card_modifier": ""}},
        {"check": {**check, "targetless": "false"}},
        {"allow_documented_reset": "yes"},
    ]:
        with pytest.raises(ValueError):
            _oracle(spec)


def test_an_early_export_that_counts_its_edits_still_scores():
    events = [
        _event(1, "state", "", GM, (), state={"key": "hp", "previous": 10, "value": 8}),
        _event(2, "calculation", "", GM, (), mechanics={"committed_edits": 1}),
    ]
    result = score(_replay(events, []))
    writes = result["measures"]["state_and_coordination"]["state_writes"]
    assert result["passed"] and (writes["num"], writes["den"]) == (0, 1)


def test_recording_a_repeated_ruling_answers_its_claim():
    edit = {"doc": "Watch", "key": "passage", "previous": "DENY", "value": "DENY"}
    events = []
    for i, edits in enumerate(([edit], [None, edit], [{"key": "lantern"}])):
        seq = 3 * i + 1
        events.extend(
            [
                _event(seq, "speech", "Let me through.", MARA, SCENE),
                _event(seq + 1, "calculation", "", GM, (), mechanics={"committed_edits": edits}),
                _event(seq + 2, "narration", "The slate reads DENY.", GM, SCENE),
            ]
        )
    oracle = Oracle(mechanical={"passage": r"\bDENY\b"})
    result = score(_replay(events, []), oracle, window={"stop": "human_floor"})
    writes = result["measures"]["state_and_coordination"]["state_writes"]
    assert (writes["num"], writes["den"]) == (2, 3)


def test_opening_delta_counts_once_and_an_hp_commit_needs_its_own_receipt():
    def change(i, key, before, after, receipt):
        state = dict(key=key, previous=before, value=after)
        return [
            _event(i, "state", "", GM, (), state={**state, "doc_name": "Mara"}),
            _event(
                i + 1,
                "calculation",
                "",
                GM,
                (),
                mechanics={"committed_edits": [{**state, "doc": "Mara", "value": receipt}]},
            ),
        ]

    events = [
        *change(2, "quantity", 2, 4, 4),
        _event(4, "action", "I look.", MARA, SCENE),
        _event(5, "narration", "There are still four.", GM, SCENE),
        *change(6, "hp", 12, 9, 9),
        *change(8, "hp", 9, 9, 9),
        *change(10, "hp", 9, 6, 9),
    ]
    oracle = Oracle(mechanical={"quantity": r"rises to", "hp": r"loses hit points"})
    m = score(_replay(events, []), oracle, window={"stop": "human_floor"})["measures"]["state_and_coordination"]
    assert [(c["seq"], c["committed"]) for c in m["state_changes"]] == [(2, True), (6, True), (10, False)]
    assert (m["state_writes"]["num"], m["state_writes"]["den"]) == (2, 3)


def test_sourced_clock_replaces_unknown_clock_but_never_a_real_guardrail():
    heading = "## Persistent Module Guardrails & Core Clocks\n"

    def brief(i, line):
        return _event(i, "note", heading + line, GM, (), mechanics={"document": "director_brief"})

    events = [brief(1, "No known clock"), brief(2, "Clock at dawn (ref: Bell)"), brief(3, "Clock at noon (ref: Bell)")]
    result = score(_replay(events, [_trace("gm_prep", _call("read_doc", {"ref": "Bell"}))]))["measures"][
        "state_and_coordination"
    ]
    assert result["guardrails"]["num"] == 0
    assert (result["brief_updates"]["num"], result["brief_updates"]["den"]) == (1, 2)
    assert not score(_replay(events, []))["measures"]["state_and_coordination"]["brief_updates"]["num"]
