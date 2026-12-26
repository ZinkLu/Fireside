"""The eval pipeline in backend/scripts/eval: the rubric on hand-built owner replays, the corpus pin, the matrix, and
fixtures played offline on the product's runtime, one of them through a check a scripted GM asks for."""

from __future__ import annotations

import copy
import hashlib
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
from scripts.eval.rubric import CheckOracle, Oracle, ReplyOracle, describe, score
from scripts.eval.suite import SAMPLES, LoadedDice, load_suite, play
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
    assert gates["failed_traces"]["count"] == 1
    # The roll basis shows on the request and on the result: one text. The GM-only brief is not public.
    assert gates["internal_reference"]["count"] == 2
    assert [e.split(":")[0] for e in gates["internal_reference"]["evidence"]] == [
        "event 5 requested_roll.basis",
        "event 11 text",
    ]
    # An open roll for a seated character by alias counts; a secret roll and an extra's roll do not.
    assert gates["gm_roll_for_seat"]["evidence"] == ["event 7: GM rolled 1d6 for the scribe"]
    # Oren's own card holds the secret, and Mara heard it once; her own word "forge" is hers to hear back.
    assert gates["secret_leak"]["evidence"] == ["event 2 text: 'signed the letter' to Mara"]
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
    assert not together["passed"]
    assert together["gates"]["final_audience"]["evidence"] == ["event 4: missing Quinn"]
    replay["events"].append(_event(6, "narration", "Footsteps.", GM, (*SCENE, quinn)))
    split = score(replay, Oracle(final_audience=("Mara",)))
    assert split["gates"]["final_audience"]["evidence"] == ["event 6: unexpected Quinn"]
    assert score(replay, Oracle(final_audience=("Quinn", "Mara")))["passed"]


def test_audience_oracle_requires_a_new_narration_even_for_an_empty_expected_audience():
    inherited = _event(1, "narration", "Rain.", GM, SCENE)
    inherited["created_at"] = "2026-12-13T20:00:00Z"
    replay = _replay([inherited], [_trace("gm_turn")])
    assert score(replay)["measures"]["narration_audiences"] == []
    assert not score(replay, Oracle(final_audience=()))["passed"]
    replay["events"].append(_event(2, "narration", "The bar closes.", GM, (OREN,)))
    assert score(replay, Oracle(final_audience=()))["passed"]


@pytest.mark.parametrize(("expected", "actual"), [("ended", "active"), ("active", "ended")])
def test_an_ending_can_be_missed_or_premature(expected, actual):
    replay = _replay([_event(1, "narration", "Night falls.", GM, SCENE)], [_trace("gm_turn")])
    replay["game"]["status"] = actual
    assert "final_status" not in score(replay)["gates"]
    assert score(replay, Oracle(final_status=actual))["passed"]
    result = score(replay, Oracle(final_status=expected))
    assert not result["passed"]
    assert result["gates"]["final_status"]["evidence"] == [f"expected {expected}, got {actual}"]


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
    assert score(replay, taken)["gates"]["changed_players"]["evidence"] == ["inventory: missing Mara"]
    replay["events"].extend([edit(7, MARA, [], ["letter"]), edit(8, MARA, ["letter"], [])])
    assert score(replay, taken)["passed"]
    assert score(replay, pending)["gates"]["changed_players"]["evidence"] == ["inventory: unexpected Mara"]


def test_measures_pool_into_ratios_and_latencies():
    m = score(_table())["measures"]
    # The Director's refused call is a budget refusal, not a tool error.
    assert (m["tool_errors"]["num"], m["tool_errors"]["den"]) == (1, 6)
    assert m["tool_errors"]["rejected"] == {"gm_turn.handoff": 1}
    assert (m["director_limited"]["num"], m["director_limited"]["den"], m["director_limited"]["refused_calls"]) == (
        1,
        2,
        1,
    )
    assert (m["gm_repeat_reads"]["num"], m["gm_repeat_reads"]["den"]) == (1, 3)
    assert m["cost"]["usd_per_gm_beat"] == 0.0015 and m["cost"]["gm_beats"] == 2
    assert (m["latency"]["gm_beat_s"]["p50"], m["latency"]["gm_beat_s"]["p90"]) == (10.0, 10.0)
    # Mara spoke at second 3 and rolled at 6; the GM answered at 4 and at 7.
    assert m["latency"]["response_s"]["samples"] == [1.0, 1.0]
    assert "check" not in m and "secret_leak" not in score(_table())["gates"]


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
    gate = score(_replay(events, [_trace("seat_turn")]))["gates"]["repeated_output"]
    assert [e.split(":")[0] for e in gate["evidence"]] == ["event 3 action", "event 4 speech"]


def test_a_forked_session_is_scored_on_the_events_it_made():
    replay = _table()
    # Forked after event 4: its own agent runs started later, so events 1-4 are history it inherited.
    for trace in replay["traces"]:
        trace["started_at"] = "2026-12-14T00:00:04.500000+00:00"
    scored = score(replay, Oracle(secrets=("signed the letter",)))
    assert describe(replay)["inherited_events"] == 4
    assert scored["gates"]["secret_leak"]["count"] == 0
    assert [g["count"] for g in (scored["gates"]["internal_reference"], scored["gates"]["gm_roll_for_seat"])] == [2, 1]
    assert scored["measures"]["latency"]["response_s"]["samples"] == [1.0]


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
    assert check(seat="Mara", formula_excludes=("d20",))["params_ok"] is False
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
    (arm_a,) = [line for line in table.splitlines() if line.startswith("| `a` |")]
    cells = [cell.strip() for cell in arm_a.strip("|").split("|")]
    # Two runs, one passing; tool errors pool 1 of 6 and 0 of 1 into 1 of 7.
    header = next(line for line in table.splitlines() if line.startswith("| arm |"))
    columns = dict(zip((cell.strip() for cell in header.strip("|").split("|")), cells, strict=True))
    assert columns["runs"] == "2" and columns["passed"] == "1/2"
    assert columns["repeated_output"] == "0" and columns["secret_leak"] == "1"
    assert columns["final_audience"] == columns["final_status"] == columns["changed_players"] == "–"
    assert columns["tool errors"] == "1/7 (14%)"
    assert columns["reply heard"] == columns["reply matched"] == "0/1 (0%)"
    assert matrix.row(records[0])["reply_matched"] == ""
    assert matrix.row(records[1])["reply_heard"] is False and "reply –" in table
    assert matrix.row(records[1])["audience_changes"] == 0
    assert "| P01 | " in table and "secret_leak 1" in table


def _no_shell_overrides(monkeypatch) -> None:
    for name in ("FIRESIDE_MODEL", "FIRESIDE_CONFIG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FIRESIDE_PRIVATE_SAMPLES", str(SAMPLES))


def test_every_arm_is_product_settings_with_the_jev_judge(tmp_path, monkeypatch):
    _no_shell_overrides(monkeypatch)
    for name, settings in load_suite().arms.items():
        home = tmp_path / name
        home.mkdir()
        config = load_settings([], home=home, overrides=copy.deepcopy(settings))
        assert config.llm.model == settings["model"]
        judge = config.llm.decision_models.channel_judge
        assert (judge.model, judge.price_in) == ("jev-1.14.0", 42000)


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
    config.write_text("fixtures: {one: {sample: v, fixed_faces: {f: -1, 3: 3}}, two: {sample: v, dice: [-1, 0, 1]}}")
    one, two = load_suite(config).fixtures.values()
    fixed = LoadedDice(one.dice, one.fixed_faces)
    assert roll(fixed, "2dF+d3").faces == (-1, -1, 3)
    assert roll(LoadedDice((), {"F": 0}), "dF").value == 0
    assert roll(LoadedDice((), {6: 4}), "df").value == 0
    result = roll(LoadedDice(two.dice), "4dF+2")
    assert (result.faces, result.value) == ((-1, 0, 1, 0), 2)
    with pytest.raises(ValueError, match="dF face"):
        roll(LoadedDice((2,)), "dF")


def test_fixed_faces_hold_when_the_narrator_changes_roll_order(tmp_path):
    config = tmp_path / "suite.yaml"
    config.write_text("fixtures: {night: {sample: village, fixed_faces: {4: 2, 6: 5, 10: 8, 12: 7}}}")
    night = load_suite(config).fixtures["night"]
    dice = LoadedDice(night.dice, night.fixed_faces)
    assert [dice.roll(size) for size in (4, 10, 10, 12, 6, 6)] == [2, 8, 8, 7, 5, 5]
    assert [dice.roll(size) for size in (6, 4, 6, 10, 10, 12)] == [5, 2, 5, 8, 8, 7]
    assert (dice.roll(8), dice.roll(20)) == (4, 10)
    sequence = LoadedDice((2,))
    assert [sequence.roll(size) for size in (4, 6, 20)] == [2, 6, 10]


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
    assert (roll["dice"], roll["success"]) == ([fixture.dice[0]], True)
    result = score(replay, fixture.oracle)
    assert result["passed"] and result["measures"]["check"]["params_ok"] is True
    assert result["measures"]["check"]["first"]["formula"] == check.formula


def test_the_command_writes_scores_replays_and_the_matrix(tmp_path, monkeypatch):
    _no_shell_overrides(monkeypatch)
    assert main(["run", "--arm", "offline", "--fixture", "P10", "--out", str(tmp_path)]) == 0
    (score_file,) = (tmp_path / "scores").rglob("P10.json")
    record = json.loads(score_file.read_text(encoding="utf-8"))
    assert record["run"]["source"] == "suite" and record["run"]["window"]["stop"] == "human_floor"
    assert record["about"]["models"] == ["test:default"] and record["passed"] is True
    assert (tmp_path / record["run"]["replay"]).is_file()
    assert {path.name for path in tmp_path.iterdir()} == {"scores", "replays", "matrix.csv", "matrix.md", "run.json"}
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
    for trial, record in enumerate((first, second), start=1):
        run = record["run"]
        assert record["about"]["module"] == "Chapel"
        assert record["gates"]["final_audience"]["count"] == 0
        assert record["gates"]["final_status"]["count"] == 0
        assert record["gates"]["changed_players"]["count"] == 0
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
