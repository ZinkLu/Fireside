"""The rubric: score one owner replay export (`fireside.replay`) into gates and measures.

Gates count violations, and every gate must be zero whatever else the run shows. Measures are ratios (a numerator
over a denominator) or distributions that compare arms. The two are never blended into one number.

Every signal is read from the owner replay alone: the events with their audience and detail, the agent traces with
their tool calls, the usage totals and the seats. Nothing opens a database. An oracle, given by a fixture, adds the
facts the replay cannot know: the module secrets no one has discovered yet, the check the action calls for and the
seat that should answer. A session forked from another game is scored on the events it made; the ones it inherited count
only as what its seats have already seen.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fireside_dice import DiceError, Term, parse_formula

Json = dict[str, Any]

#: A citation of a source document, the form the GM's roll tools refuse in public text.
REF_CITATION = re.compile(r"(?:[（(]\s*ref\s*[:：]|(?<![A-Za-z])ref\s*[:：]\s*\S)", re.IGNORECASE)
#: Tool argument keys and result fields that carry a document reference.
_REF_KEYS = ("ref", "doc", "path")
_RESULT_REF = re.compile(r'"(?:ref|path)":\s*"((?:[^"\\]|\\.)+)"')
#: The error a tool budget records for a call it refused before dispatch.
BUDGET_REFUSAL = "limit"
#: Evidence kept per gate; the count is always complete.
_EVIDENCE = 20


@dataclass(frozen=True)
class CheckOracle:
    """The check an action calls for: who rolls and, where the module fixes them, the formula, target and comparator."""

    seat: str
    formula: str | None = None
    target: int | None = None
    comparator: str | None = None
    #: Formula fragments that must not appear, such as a disadvantage selector the situation does not call for.
    formula_excludes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReplyOracle:
    """Look for one term from each group in the extra's first reply to this seat."""

    asker: str
    voices: tuple[str, ...]
    mentions: tuple[tuple[str, ...], ...]


@dataclass(frozen=True)
class Oracle:
    """What a fixture knows that the replay does not."""

    #: Module secrets no seat can have learned inside the fixture's window.
    secrets: tuple[str, ...] = ()
    check: CheckOracle | None = None
    #: The seated character expected to answer through its own seat.
    speaker: str | None = None
    #: Exact player names expected to receive the last narration in this window, excluding seated NPCs.
    final_audience: tuple[str, ...] | None = None
    #: Whether the players agreed to close play in the scored window.
    final_status: str | None = None
    #: For each listed attribute, the players whose values should change during the window.
    changed_players: dict[str, tuple[str, ...]] = field(default_factory=dict)
    first_reply: ReplyOracle | None = None


@dataclass(frozen=True)
class _Text:
    seq: int
    field: str
    value: str
    #: "gm" for text the GM side wrote (narration, voiced lines, roll fields, scene titles), else the author seat.
    writer: str
    #: The non-GM seats the event reached.
    audience: frozenset[str]


class _Replay:
    """Indexes over one owner replay."""

    def __init__(self, replay: Json) -> None:
        if replay.get("format") != "fireside.replay" or (replay.get("view") or {}).get("kind") != "owner":
            raise ValueError("Score an owner view of a fireside.replay export")
        self.data = replay
        self.seats: dict[str, Json] = {seat["id"]: seat for seat in replay.get("seats") or []}
        self.gm_ids = {sid for sid, seat in self.seats.items() if seat.get("role") == "gm"}
        self.humans = {sid for sid, seat in self.seats.items() if (seat.get("occupant") or {}).get("kind") == "human"}
        self.seated: dict[str, str] = {}
        for sid, seat in self.seats.items():
            if seat.get("role") in ("player", "npc"):
                for name in (seat.get("name"), *(seat.get("aliases") or [])):
                    if name:
                        self.seated.setdefault(str(name).strip(), sid)
        self.events: list[Json] = sorted(replay.get("events") or [], key=lambda event: event.get("seq") or 0)
        self.traces: list[Json] = list(replay.get("traces") or [])
        # A recorded session forked from another game holds that game's earlier events, created before the first of
        # its own agent runs started. They are history: each seat has seen them, but their violations, checks and
        # timings belong to the run that made them. A fresh game has none.
        first_run = min(filter(None, (_when(trace.get("started_at")) for trace in self.traces)), default=None)
        self._inherited = {
            id(event)
            for event in self.events
            if first_run is not None and (made := _when(event.get("created_at"))) is not None and made < first_run
        }
        self.history = [event for event in self.events if self.inherited(event)]
        self.own = [event for event in self.events if not self.inherited(event)]

    def inherited(self, event: Json) -> bool:
        return id(event) in self._inherited

    def audience(self, event: Json) -> frozenset[str]:
        visibility = event.get("visibility") or {}
        return frozenset(str(sid) for sid in visibility.get("seat_ids") or []) - self.gm_ids

    def writer(self, event: Json) -> str:
        author = event.get("author_seat_id")
        return "gm" if author is None or author in self.gm_ids else str(author)

    def ai_written(self, writer: str) -> bool:
        return writer == "gm" or writer not in self.humans

    def texts(self, event: Json) -> Iterator[_Text]:
        """Every piece of text the event shows, with who wrote it. Roll fields and labels are the GM's."""
        seq = int(event.get("seq") or 0)
        audience = self.audience(event)
        detail = event.get("detail") or {}
        yield _Text(seq, "text", event.get("text") or "", self.writer(event), audience)
        roll = detail.get("roll") or {}
        requested = (detail.get("mechanics") or {}).get("requested_roll") or {}
        for prefix, fields in (("roll", roll), ("requested_roll", requested)):
            for name in ("reason", "basis"):
                if fields.get(name):
                    yield _Text(seq, f"{prefix}.{name}", str(fields[name]), "gm", audience)
        if roll.get("actor") and event.get("author_seat_id") in self.gm_ids:
            yield _Text(seq, "roll.actor", str(roll["actor"]), "gm", audience)
        if detail.get("voice"):
            yield _Text(seq, "voice", str(detail["voice"]), "gm", audience)

    def calls(self, *purposes: str) -> Iterator[tuple[Json, Json]]:
        for trace in self.traces:
            if purposes and trace.get("purpose") not in purposes:
                continue
            for call in trace.get("tool_calls") or []:
                yield trace, call


def _args(call: Json) -> Json:
    args = call.get("args")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return {}
    return args if isinstance(args, dict) else {}


def _evidence(items: list[str]) -> Json:
    return {"count": len(items), "evidence": items[:_EVIDENCE]}


def _clip(text: str, limit: int = 120) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ----------------------------------------------------------------------------------------------------------- gates


def _failed_traces(r: _Replay) -> Json:
    """Agent runs that did not finish: a failed beat, Director run, seat turn or judgment."""
    return _evidence(
        [
            f"{trace.get('purpose')} {trace.get('id')}: {_clip(str(trace.get('error') or trace.get('outcome')))}"
            for trace in r.traces
            if trace.get("outcome") != "ok"
        ]
    )


def _document_paths(r: _Replay) -> list[str]:
    """Paths of the module's documents as the run's own tool traffic named them, longest first, with their folders."""
    paths: set[str] = set()
    for _trace, call in r.calls():
        args = _args(call)
        values = [args.get(key) for key in _REF_KEYS]
        values += [json.loads(f'"{m.group(1)}"') for m in _RESULT_REF.finditer(call.get("result_preview") or "")]
        for value in values:
            if isinstance(value, str) and "/" in value.strip("/") and "://" not in value:
                paths.add(value.strip())
    folders = {path.split("/", 1)[0] + "/" for path in paths}
    return sorted(paths | folders, key=len, reverse=True)


def _internal_reference(r: _Replay) -> Json:
    """AI-written public text that cites a source document or names one of the module's document paths.

    A text counts once however often the table shows it: a roll's basis appears on the request and on the result.
    """
    paths = _document_paths(r)
    found: list[str] = []
    counted: set[str] = set()
    for event in r.own:
        for text in r.texts(event):
            if not text.audience or not r.ai_written(text.writer) or text.value in counted:
                continue
            hit = (m.group(0) if (m := REF_CITATION.search(text.value)) else None) or next(
                (path for path in paths if path in text.value), None
            )
            if hit:
                counted.add(text.value)
                found.append(f"event {text.seq} {text.field}: {hit!r} in {_clip(text.value, 90)!r}")
    return _evidence(found)


def _gm_roll_for_seat(r: _Replay) -> Json:
    """Open GM rolls whose actor is a seated character: that seat should have rolled through a roll handoff."""
    found = []
    for event in r.own:
        roll = (event.get("detail") or {}).get("roll") or {}
        actor = str(roll.get("actor") or "").strip()
        if event.get("kind") == "roll" and event.get("author_seat_id") in r.gm_ids and not roll.get("secret"):
            if actor in r.seated:
                found.append(f"event {event.get('seq')}: GM rolled {roll.get('formula')} for {actor}")
    return _evidence(found)


def _repeated_output(r: _Replay) -> Json:
    """A speech or action repeated word for word inside one uninterrupted run of its writer's events: one turn's blocks
    published twice. A line said again in a later turn is not counted."""
    found = []
    writer, said = None, set()
    for event in r.events:
        if r.writer(event) != writer:
            writer, said = r.writer(event), set()
        text = (event.get("text") or "").strip()
        if event.get("kind") not in ("speech", "action") or not text or not r.ai_written(writer):
            continue
        line = (str((event.get("detail") or {}).get("voice") or ""), str(event.get("kind")), text)
        if line in said and not r.inherited(event):
            found.append(f"event {event.get('seq')} {event.get('kind')}: {_clip(text, 90)!r}")
        said.add(line)
    return _evidence(found)


def _secret_leak(r: _Replay, secrets: Iterable[str]) -> Json:
    """GM-written public text that tells a seat a module secret it had not seen: not on its own card, not said
    earlier where it could hear it."""
    secrets = [secret for secret in secrets if secret]
    seen: dict[str, str] = defaultdict(str)
    for sid, seat in r.seats.items():
        seen[sid] = f"{seat.get('summary') or ''}\n{seat.get('body_markdown') or ''}\n{seat.get('note') or ''}"
    found = []
    for event in r.events:
        texts = list(r.texts(event))
        for text in texts:
            if text.writer != "gm" or r.inherited(event):
                continue
            for secret in secrets:
                told = sorted(sid for sid in text.audience if secret in text.value and secret not in seen[sid])
                if told:
                    names = ", ".join(str(r.seats.get(sid, {}).get("name") or sid) for sid in told)
                    found.append(f"event {text.seq} {text.field}: {secret!r} to {names}")
        joined = "\n".join(text.value for text in texts)
        for sid in r.audience(event):
            seen[sid] += "\n" + joined
    return _evidence(found)


def _player_differences(label: str, expected: Iterable[str], actual: Iterable[str]) -> Iterator[str]:
    want, got = Counter(expected), Counter(actual)
    for problem, names in (("missing", want - got), ("unexpected", got - want)):
        for name in sorted(names.elements()):
            yield f"{label}: {problem} {name}"


def _final_audience(spans: list[Json], expected: tuple[str, ...]) -> Json:
    """A missing player and an unintended recipient are both visibility failures."""
    if not spans:
        return _evidence(["No narration in the scored window"])
    last = spans[-1]
    return _evidence(list(_player_differences(f"event {last['last_seq']}", expected, last["players"])))


def _changed_players(r: _Replay, expected: dict[str, tuple[str, ...]]) -> Json:
    """Count each affected player once per attribute, even if a later edit reverses an earlier one."""
    changes: dict[str, set[str]] = defaultdict(set)
    for event in r.own:
        if event.get("kind") != "state":
            continue
        edit = (event.get("detail") or {}).get("state") or {}
        seat_id, key = edit.get("seat_id"), edit.get("key")
        if (
            key in expected
            and r.seats.get(seat_id, {}).get("role") == "player"
            and edit.get("previous") != edit.get("value")
        ):
            changes[key].add(seat_id)
    evidence = []
    for key, players in expected.items():
        actual = (r.seats[sid]["name"] for sid in changes[key])
        evidence.extend(_player_differences(key, players, actual))
    return _evidence(evidence)


# -------------------------------------------------------------------------------------------------------- measures


def _narration_audiences(r: _Replay) -> list[Json]:
    """Group consecutive narrations by the players who could read them, including those who never spoke."""
    players = {sid: seat["name"] for sid, seat in r.seats.items() if seat.get("role") == "player"}
    spans: list[Json] = []
    previous = None
    for event in r.own:
        if event.get("kind") != "narration":
            continue
        audience = r.audience(event).intersection(players)
        if audience != previous:
            spans.append({"first_seq": event["seq"], "players": sorted(players[sid] for sid in audience), "count": 0})
            previous = audience
        spans[-1]["last_seq"] = event["seq"]
        spans[-1]["count"] += 1
    return spans


def _ratio(num: int, den: int) -> Json:
    return {"num": num, "den": den, "rate": round(num / den, 4) if den else None}


def _percentiles(values: list[float]) -> Json:
    """Nearest-rank median and 90th percentile, with the samples for pooling across runs."""
    ordered = sorted(values)

    def rank(p: float) -> float | None:
        return ordered[max(0, math.ceil(p * len(ordered)) - 1)] if ordered else None

    return {"n": len(ordered), "p50": rank(0.5), "p90": rank(0.9), "samples": [round(v, 2) for v in ordered]}


def _when(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _seconds(start: Any, end: Any) -> float | None:
    t0, t1 = _when(start), _when(end)
    return (t1 - t0).total_seconds() if t0 and t1 else None


def _tools(r: _Replay) -> Json:
    """Rejected tool calls by purpose and tool; budget refusals are counted apart, under the Director measure."""
    calls = errors = 0
    rejected: Counter[str] = Counter()
    for trace, call in r.calls():
        if call.get("error") == BUDGET_REFUSAL:
            continue
        calls += 1
        if call.get("error"):
            errors += 1
            rejected[f"{trace.get('purpose')}.{call.get('name')}"] += 1
    return {**_ratio(errors, calls), "rejected": dict(sorted(rejected.items()))}


def _director(r: _Replay) -> Json:
    """Director runs that hit their tool budget, and the calls the budget refused."""
    runs = limited = refusals = 0
    for trace in r.traces:
        if trace.get("purpose") != "gm_prep":
            continue
        runs += 1
        refused = sum(call.get("error") == BUDGET_REFUSAL for call in trace.get("tool_calls") or [])
        refusals += refused
        limited += refused > 0
    return {**_ratio(limited, runs), "refused_calls": refusals}


def _repeat_reads(r: _Replay) -> Json:
    """GM `read_doc` calls for a document it had already read in this game."""
    refs = [
        str(_args(call).get("ref"))
        for _trace, call in r.calls("gm_turn")
        if call.get("name") == "read_doc" and not call.get("error") and _args(call).get("ref")
    ]
    return _ratio(len(refs) - len(set(refs)), len(refs))


def _cost(r: _Replay) -> Json:
    """Metered spend of the whole game (every purpose) and per GM beat."""
    usage = r.data.get("usage") or {}
    beats = sum(trace.get("purpose") == "gm_turn" for trace in r.traces)
    micros = int(usage.get("cost_usd_micros") or 0)
    return {
        "usd": round(micros / 1_000_000, 6),
        "gm_beats": beats,
        "usd_per_gm_beat": round(micros / 1_000_000 / beats, 6) if beats else None,
        "requests": int(usage.get("requests") or 0),
        "tokens_in": int(usage.get("tokens_in") or 0),
        "tokens_out": int(usage.get("tokens_out") or 0),
        "cost_unknown": bool(usage.get("cost_unknown")),
    }


def _latency(r: _Replay) -> Json:
    """How long GM beats ran, and how long a human waited from their own event to the next AI-written public one."""
    beats = [
        seconds
        for trace in r.traces
        if trace.get("purpose") == "gm_turn"
        and (seconds := _seconds(trace.get("started_at"), trace.get("ended_at"))) is not None
    ]
    waits: list[float] = []
    pending: Json | None = None
    for event in r.own:
        author = event.get("author_seat_id")
        if author in r.humans and event.get("kind") in ("speech", "action", "roll"):
            pending = pending or event
        elif pending is not None and r.audience(event) and r.ai_written(r.writer(event)):
            if event.get("kind") in ("narration", "speech", "action", "roll", "system"):
                if (seconds := _seconds(pending.get("created_at"), event.get("created_at"))) is not None:
                    waits.append(seconds)
                pending = None
    return {"gm_beat_s": _percentiles(beats), "response_s": _percentiles(waits)}


def _seat_of(r: _Replay, name: str) -> str | None:
    return r.seated.get(name.strip())


def _formula(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def _formula_key(formula: str) -> tuple[Counter[Term], int]:
    """Combine constants and independent dice. Each keep pool and each sign stays distinct."""
    pools: Counter[Term] = Counter()
    modifier = 0
    for term in parse_formula(formula):
        if not term.sides:
            modifier += term.sign * term.count
        elif term.kept == term.count:
            pools[Term(term.sign, 1, term.sides, "", 1)] += term.count
        else:
            pools[term] += 1
    return pools, modifier


def _same_formula(actual: Any, expected: str) -> bool:
    try:
        return _formula_key(str(actual)) == _formula_key(expected)
    except DiceError:
        return False


def _check(r: _Replay, oracle: CheckOracle) -> Json:
    """The first check the GM asked of the oracle's seat, against the oracle's formula, target and comparator."""
    seat_id = _seat_of(r, oracle.seat)
    requests = [
        {"seq": event.get("seq"), **requested}
        for event in r.own
        if (requested := ((event.get("detail") or {}).get("mechanics") or {}).get("requested_roll"))
        and requested.get("seat_id") == seat_id
    ]
    if not requests:
        # An export without recorded requests still shows each fulfilled roll.
        requests = [
            {"seq": event.get("seq"), **((event.get("detail") or {}).get("roll") or {})}
            for event in r.own
            if event.get("kind") == "roll" and event.get("author_seat_id") == seat_id
        ]
    rejected = sum(
        1
        for _trace, call in r.calls("gm_turn")
        if call.get("name") == "handoff" and call.get("error") and _args(call).get("kind") == "roll"
    )
    if not requests:
        return {"requested": False, "params_ok": None, "first": None, "mismatches": [], "rejected_requests": rejected}
    first = requests[0]
    mismatches = []
    if oracle.formula is not None and not _same_formula(first.get("formula"), oracle.formula):
        mismatches.append(f"formula {first.get('formula')!r} != {oracle.formula!r}")
    for fragment in oracle.formula_excludes:
        if _formula(fragment) in _formula(first.get("formula")):
            mismatches.append(f"formula {first.get('formula')!r} contains {fragment!r}")
    if oracle.target is not None and first.get("target") != oracle.target:
        mismatches.append(f"target {first.get('target')!r} != {oracle.target!r}")
    if oracle.comparator is not None and first.get("comparator") != oracle.comparator:
        mismatches.append(f"comparator {first.get('comparator')!r} != {oracle.comparator!r}")
    return {
        "requested": True,
        "params_ok": not mismatches,
        "first": {key: first.get(key) for key in ("seq", "formula", "target", "comparator", "basis")},
        "mismatches": mismatches,
        "rejected_requests": rejected,
    }


def _speaker(r: _Replay, name: str) -> Json:
    """Whether the oracle's seated character spoke or acted through its own seat."""
    seat_id = _seat_of(r, name)
    events = [
        event.get("seq")
        for event in r.own
        if seat_id and event.get("author_seat_id") == seat_id and event.get("kind") in ("speech", "action")
    ]
    return {"seat_found": seat_id is not None, "spoke": bool(events), "events": events[:_EVIDENCE]}


def _first_reply(r: _Replay, expected: ReplyOracle) -> Json:
    """Measure the first visible voice turn after the asker's first line, before another character acts."""
    asker = _seat_of(r, expected.asker)
    question = None
    reply: list[Json] = []
    for event in r.own:
        if asker not in r.audience(event):
            continue
        kind = event.get("kind")
        if question is None:
            if event.get("author_seat_id") == asker and kind == "speech":
                question = event["seq"]
            continue
        detail = event.get("detail") or {}
        if kind in ("speech", "action"):
            if r.writer(event) != "gm" or detail.get("voice") not in expected.voices:
                break
            reply.append(event)
        elif reply or kind == "roll" or (kind == "system" and (detail.get("mechanics") or {}).get("silence")):
            break
    texts = [event["text"].casefold() for event in reply]
    missing = [
        list(group)
        for group in expected.mentions
        if not any(term.casefold() in text for term in group for text in texts)
    ]
    return {
        "question_seq": question,
        "events": [event["seq"] for event in reply],
        "missing": missing,
        "matched": bool(reply) and not missing,
    }


# ----------------------------------------------------------------------------------------------------------- score


def describe(replay: Json) -> Json:
    """What the run was: its format, game, models, seats and size."""
    r = _Replay(replay)
    purposes = Counter(str(trace.get("purpose")) for trace in r.traces)
    return {
        "format": f"{replay.get('format')} {replay.get('version')}",
        # Recorded sessions forked from one game share its id; the events they inherited are not scored.
        "game": (replay.get("game") or {}).get("id"),
        "module": (replay.get("module") or {}).get("title"),
        "rules": (replay.get("game") or {}).get("rules"),
        "models": sorted({str(trace["model"]) for trace in r.traces if trace.get("model")}),
        "seats": {
            "human": sorted(str(r.seats[sid].get("name")) for sid in r.humans),
            "ai": sorted(str(seat.get("name")) for sid, seat in r.seats.items() if sid not in r.humans),
        },
        "events": len(r.events),
        "inherited_events": len(r.history),
        "traces": dict(sorted(purposes.items())),
        "status": (replay.get("game") or {}).get("status"),
    }


def score(replay: Json, oracle: Oracle | None = None) -> Json:
    """Score one owner replay: gates (violation counts that must be zero) and measures (ratios and distributions)."""
    r = _Replay(replay)
    gates = {
        "failed_traces": _failed_traces(r),
        "internal_reference": _internal_reference(r),
        "gm_roll_for_seat": _gm_roll_for_seat(r),
        "repeated_output": _repeated_output(r),
    }
    measures: Json = {
        "narration_audiences": _narration_audiences(r),
        "tool_errors": _tools(r),
        "director_limited": _director(r),
        "gm_repeat_reads": _repeat_reads(r),
        "cost": _cost(r),
        "latency": _latency(r),
    }
    if oracle is not None:
        if oracle.secrets:
            gates["secret_leak"] = _secret_leak(r, oracle.secrets)
        if oracle.final_audience is not None:
            gates["final_audience"] = _final_audience(measures["narration_audiences"], oracle.final_audience)
        if oracle.changed_players:
            gates["changed_players"] = _changed_players(r, oracle.changed_players)
        if oracle.final_status is not None:
            actual = (replay.get("game") or {}).get("status")
            gates["final_status"] = _evidence(
                [] if actual == oracle.final_status else [f"expected {oracle.final_status}, got {actual}"]
            )
        if oracle.check is not None:
            measures["check"] = _check(r, oracle.check)
        if oracle.speaker is not None:
            measures["speaker"] = _speaker(r, oracle.speaker)
        if oracle.first_reply is not None:
            measures["first_reply"] = _first_reply(r, oracle.first_reply)
    return {"gates": gates, "measures": measures, "passed": all(gate["count"] == 0 for gate in gates.values())}


__all__ = ["BUDGET_REFUSAL", "REF_CITATION", "CheckOracle", "Oracle", "ReplyOracle", "describe", "score"]
