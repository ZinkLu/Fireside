"""Dynamic play diagnostics. These observations never contribute to the Rubric v2 pass flag."""

import math
import re
from difflib import SequenceMatcher
from itertools import groupby
from statistics import median

from scripts.eval.rubric import Json, _decisions, _mechanics, _Replay, _same_formula


def _similar_check(a: Json, b: Json) -> bool:
    def reason(check):
        return re.sub(r"[\W_]+", "", check.get("reason", "").casefold())

    return (
        _same_formula(a["formula"], b["formula"])
        and a.get("target") == b.get("target")
        and a.get("comparator", ">=") == b.get("comparator", ">=")
        and SequenceMatcher(None, reason(a), reason(b), autojunk=False).ratio() >= 0.7
    )


def _progress(events: list[Json]) -> tuple[set[int], list[Json]]:
    """Count discrete receipts only. A time-only change is not a new location."""
    progress, repeats = set(), []
    failed = {}
    clues = set()
    scene = None
    for event in events:
        kind, seq, detail = event["kind"], event["seq"], event["detail"]
        if kind == "scene":
            current = (detail.get("scene_title"), detail.get("doc"))
            if current != scene:
                failed.clear()
                progress.add(seq)
            scene = current
        elif kind == "state":
            progress.add(seq)
            state = detail.get("state") or {}
            if not state or state.get("previous") != state.get("value"):
                failed.clear()
        elif kind == "reveal":
            clue = (event["text"], frozenset(event["visibility"]["seat_ids"]))
            if clue not in clues:
                progress.add(seq)
                clues.add(clue)
        elif kind == "roll":
            progress.add(seq)
            sid, roll = event["author_seat_id"], detail["roll"]
            if roll.get("success") is False:
                failed[sid] = (seq, roll)
            else:
                failed.pop(sid, None)
        elif request := _mechanics(event).get("requested_roll"):
            sid = request["seat_id"]
            if sid in failed and _similar_check(failed[sid][1], request):
                repeats.append(dict(failure=failed[sid][0], request=seq, seat_id=sid))
    return progress, repeats


def _verbosity(replay: _Replay) -> Json:
    """Group contiguous speech and action blocks by AI character. Screen for crowded speech, not topic identity."""

    def actor(e):
        if e["kind"] not in ("speech", "action"):
            return None
        if voice := e["detail"].get("voice"):
            return ("voice", voice)
        sid = e["author_seat_id"]
        if sid in replay.seats and sid not in replay.humans | replay.gm_ids:
            return (replay.seats[sid]["role"], sid)
        return None

    lengths, crowded = [], []
    for speaker, blocks in groupby(replay.own, key=actor):
        if speaker is None:
            continue
        turn = list(blocks)
        lengths.append(sum(len(e["text"].strip()) for e in turn))
        speech = "\n".join(e["text"] for e in turn if e["kind"] == "speech")
        if sum(bool(re.search(r"\w", s)) for s in re.split(r"[。！？.!?；;\n]+", speech)) >= 3:
            crowded.append(turn[0]["seq"])
    return dict(
        turns=len(lengths),
        median=median(lengths) if lengths else None,
        p90=sorted(lengths)[math.ceil(0.9 * len(lengths)) - 1] if lengths else None,
        crowding_candidates=crowded,
    )


def telemetry(owner: Json, window: Json) -> Json:
    r = _Replay(owner)
    dynamic = window["dynamic"]
    decisions = _decisions(r, window)
    progress, repeats = _progress(r.own)
    longest = streak = 0
    stalled = []
    for d in decisions:
        if d.closed and not any(e["seq"] in progress for e in d.after):
            streak += 1
            longest = max(longest, streak)
            stalled.append(d.event["seq"])
        else:
            streak = 0
    return dict(
        archetype=dynamic["archetype"],
        turns_completed=sum(d.closed for d in decisions),
        ended_naturally=window["stop"] == "ended" and owner["game"]["status"] == "ended",
        stall_streak_max=longest,
        stalled_decisions=stalled,
        repeat_roll_loops=len(repeats),
        repeat_evidence=repeats,
        compaction_count=dynamic["compaction_count"],
        player_secret_isolation_verified=dynamic["player_secret_isolation_verified"],
        npc_turn_verbosity=_verbosity(r),
    )
