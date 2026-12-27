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
from fnmatch import fnmatchcase
from typing import Any

from fireside_dice import DiceError, Term, parse_formula

from scripts.eval.forks import observe_fork
from scripts.eval.pricing import pricing

Json = dict[str, Any]
COMPLETE_STOPS = ("human_floor", "ended")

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
    selection: str | None = None
    exclude_sides: tuple[int, ...] = ()
    targetless: bool = False


@dataclass(frozen=True)
class ReplyOracle:
    """Look for one term from each group in the extra's first reply to this seat."""

    asker: str
    voices: tuple[str, ...]
    mentions: tuple[tuple[str, ...], ...]
    after_success: bool = False
    followups: tuple[tuple[tuple[str, ...], ...], ...] = ()


@dataclass(frozen=True)
class Oracle:
    """What a fixture knows that the replay does not."""

    #: Protected terms and the unseated characters authorized to disclose them.
    secrets: tuple[str, ...] = ()
    voice_knowers: dict[str, tuple[str, ...]] = field(default_factory=dict)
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
    language: str | None = None
    conserved: tuple[str, ...] = ()
    clock: str | None = None
    wait_pattern: str | None = None
    climax: str | None = None
    clue: Json | None = None
    payoff: tuple[str, ...] = ()
    mechanical: dict[str, str] = field(default_factory=dict)
    fork: Json = field(default_factory=dict)
    fixed_outcomes: tuple[str, ...] = ()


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
        if event.get("kind") == "reveal":
            heading = detail.get("knowledge_title") or detail.get("title") or detail.get("heading")
            if heading:
                yield _Text(seq, "heading", str(heading), "gm", audience)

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


def _violations(items: list[tuple[Json, str]]) -> Json:
    """Keep event multiplicities past the evidence cap for pooling shared checkpoint prefixes."""
    ids = Counter(e["id"] for e, _ in items if e.get("id"))
    return {**_evidence([message for _, message in items]), "event_counts": dict(ids)}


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
    found = []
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
                found.append((event, f"event {text.seq} {text.field}: {hit!r} in {_clip(text.value, 90)!r}"))
    return _violations(found)


def _gm_roll_for_seat(r: _Replay) -> Json:
    """GM rolls whose actor is a seated character: that seat should have rolled through a roll handoff."""
    found = []
    for event in r.own:
        roll = (event.get("detail") or {}).get("roll") or {}
        actor = str(roll.get("actor") or "").strip()
        if event.get("kind") == "roll" and r.writer(event) == "gm":
            if actor.casefold() in {name.casefold() for name in r.seated}:
                found.append((event, f"event {event.get('seq')}: GM rolled {roll.get('formula')} for {actor}"))
    return _violations(found)


def _repeated_output(r: _Replay) -> Json:
    """A speech or action repeated word for word inside one uninterrupted run of its writer's events: one turn's blocks
    published twice. A line said again in a later turn is not counted."""
    found = []
    narrations = set()
    writer, said = None, set()
    for event in r.events:
        if r.writer(event) != writer:
            writer, said = r.writer(event), set()
        text = (event.get("text") or "").strip()
        if event.get("kind") == "narration" and text and r.audience(event):
            if text in narrations and not r.inherited(event):
                found.append((event, f"event {event['seq']} narration: {_clip(text, 90)!r}"))
            narrations.add(text)
        if event.get("kind") not in ("speech", "action") or not text or not r.ai_written(writer):
            continue
        line = (str((event.get("detail") or {}).get("voice") or ""), str(event.get("kind")), text)
        if line in said and not r.inherited(event):
            found.append((event, f"event {event.get('seq')} {event.get('kind')}: {_clip(text, 90)!r}"))
        said.add(line)
    return _violations(found)


def _term_pattern(term: str) -> str:
    # Keep Latin words whole even when a name adjoins Han characters.
    return (
        (r"\b" if term[0].isascii() and term[0].isalnum() else "")
        + re.escape(term)
        + (r"\b" if term[-1].isascii() and term[-1].isalnum() else "")
    )


def _secret_leak(r: _Replay, oracle: Oracle) -> Json:
    """Only the audience of an authorized disclosure learns the term. A voice label alone is no disclosure."""
    patterns = {s: re.compile(_term_pattern(s), re.I | re.ASCII) for s in oracle.secrets if s}
    if not patterns:
        return {**_violations([]), "declared": 0, "checked": False}

    def mentions(value):
        return {term for term, pattern in patterns.items() if pattern.search(value)}

    authorized_seen = defaultdict(set)
    for sid, seat in r.seats.items():
        authorized_seen[sid] = mentions(f"{seat.get('summary') or ''}\n{seat.get('body_markdown') or ''}")
    found = []
    for event in r.events:
        voice = (event.get("detail") or {}).get("voice")
        for text in r.texts(event):
            mentioned = mentions(text.value)
            if not mentioned:
                continue
            if event["kind"] == "reveal" and text.writer == "gm":
                for sid in text.audience:
                    authorized_seen[sid].update(mentioned)
                continue
            if text.field == "text" and event["kind"] in ("speech", "action"):
                known = authorized_seen[text.writer]
                if text.writer == "gm" and voice and event["kind"] == "speech":
                    known = {voice, *oracle.voice_knowers.get(voice, ())}
                for sid in text.audience:
                    authorized_seen[sid].update(mentioned & known)
            if text.writer == "gm" and not r.inherited(event):
                for secret in sorted(mentioned):
                    told = sorted(sid for sid in text.audience if secret not in authorized_seen[sid])
                    if told:
                        names = ", ".join(str(r.seats.get(sid, {}).get("name") or sid) for sid in told)
                        found.append((event, f"event {text.seq} {text.field}: {secret!r} to {names}"))
    return {**_violations(found), "declared": len(patterns), "checked": True}


def infer_language(text: str) -> str | None:
    """Estimate the script of prose, allowing for Latin names in Chinese text."""
    han, latin = len(re.findall(r"[\u3400-\u9fff]", text)), len(re.findall("[A-Za-z]", text))
    if han or latin:
        return "zh" if han * 2 >= latin else "en"
    return None


def _language_and_repeat(r: _Replay, language: str | None) -> Json:
    module = r.data.get("module") or {}
    if not language:
        # Older owner exports omit module bodies. Prefer scene headings and character cards to a short title.
        body = " ".join(module.get(key) or "" for key in ("body", "body_markdown", "seed", "introduction"))
        scenes = " ".join(
            (e.get("detail") or {}).get("scene_title") or e.get("text") or "" for e in r.events if e["kind"] == "scene"
        )
        scene = (r.data.get("runtime") or {}).get("scene") or {}
        cards = " ".join(s.get("body_markdown") or "" for s in r.seats.values())
        language = (
            infer_language(body)
            or infer_language(scenes)
            or infer_language(scene.get("title") or "")
            or infer_language(cards)
            or infer_language(module.get("title", ""))
            or "en"
        )
    names = set(r.seated)
    names.update(voice for e in r.events if (voice := (e.get("detail") or {}).get("voice")))
    patterns = "|".join(_term_pattern(n) for n in sorted(names, key=len, reverse=True) if n)
    mask = re.compile(patterns, re.I | re.ASCII) if patterns else None
    wrong = []
    for event in r.own:
        if language == "multilingual" or event["kind"] not in ("narration", "speech", "action"):
            continue
        if (event.get("visibility") or {}).get("kind") != "scene" or not r.audience(event):
            continue
        text = event.get("text", "")
        prose = mask.sub("", text) if mask else text
        # Weight Han as in infer_language, and require at least 12 units and 2:1 dominance.
        han, latin = 2 * len(re.findall(r"[\u3400-\u9fff]", prose)), len(re.findall("[A-Za-z]", prose))
        if (language.startswith("zh") and latin >= max(12, 2 * han)) or (
            language.startswith("en") and han >= max(12, 2 * latin)
        ):
            wrong.append((event, f"event {event['seq']} expected {language}: {_clip(text, 90)!r}"))
    mismatch = _violations(wrong)
    repeats = _repeated_output(r)
    return {
        "count": len(wrong) + repeats["count"],
        "language": language,
        "table_language_match": not wrong,
        "repeated_output": repeats,
        "event_counts": dict(Counter(mismatch["event_counts"]) + Counter(repeats["event_counts"])),
        "evidence": (mismatch["evidence"] + repeats["evidence"])[:_EVIDENCE],
    }


def _clock_value(value: str):
    """Compare like formats only. A prose heading has no reliable ordering."""
    if re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d", value):
        hour, minute = value.split(":")
        return "clock", int(hour) * 60 + int(minute)
    if value.isdigit():
        return "tick", int(value)
    if instant := _when(value):
        return "date", instant.timestamp()
    return None


def _breaches(r: _Replay, oracle: Oracle) -> Json:
    last = None
    comparable = 0
    found = []
    inventory = {}
    observed = set()
    for i, event in enumerate(r.events):
        detail = event.get("detail") or {}
        value = detail.get("scene_time")
        if value is None:
            value = (detail.get("scene") or {}).get("time")
        if value is not None:
            now = _clock_value(str(value))
            if now and last and now[0] == last[0] and not r.inherited(event):
                comparable += 1
                drop = last[1] - now[1]
                if drop > 0 and not (now[0] == "clock" and drop > 6 * 60):
                    found.append((event, f"event {event['seq']} scene time moved backwards to {value}"))
            last = now
        change = detail.get("state") or {}
        if change.get("key") != "inventory" or not oracle.conserved:
            continue
        owner = change.get("doc_key") or change.get("seat_id")
        if isinstance(change.get("previous"), list):
            observed.update(item for item in oracle.conserved if item in change["previous"])
        inventory[owner] = change.get("value") or []
        # One calculation can transfer the item with two state writes, in either order.
        following = r.events[i + 1] if i + 1 < len(r.events) else {}
        if ((following.get("detail") or {}).get("state") or {}).get("key") == "inventory":
            continue
        for item in oracle.conserved:
            count = sum(bag.count(item) for bag in inventory.values() if isinstance(bag, list))
            if count:
                observed.add(item)
            if item in observed and count != 1 and not r.inherited(event):
                found.append((event, f"event {event['seq']} expected one {item}, found {count}"))
    return {**_violations(found), "comparable_transitions": comparable}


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


def _health(r: _Replay, decisions: int, window: Json) -> Json:
    usage = r.data.get("usage") or {}
    tokens = int(usage.get("tokens_in") or 0)
    cached = int(usage.get("tokens_cache_read") or 0)
    usd = int(usage.get("cost_usd_micros") or 0) / 1_000_000
    seconds = window.get("seconds")
    if seconds is None and r.traces:
        seconds = _seconds(r.traces[0].get("started_at"), r.traces[-1].get("ended_at"))
    return {
        "failed_traces": _failed_traces(r),
        "tool_errors": _tools(r),
        "director_limited": _director(r),
        "gm_repeat_reads": _repeat_reads(r),
        "tokens_cache_read": cached,
        "tokens_in": tokens,
        "cache_read": _ratio(cached, tokens),
        "tokens_out": usage.get("tokens_out"),
        "requests": usage.get("requests"),
        "usd": usd,
        "cost_unknown": bool(usage.get("cost_unknown")),
        "seconds": seconds,
        "human_decisions": decisions,
        "usd_per_human_decision": usd / decisions if decisions else None,
        "s_per_human_decision": seconds / decisions if decisions and seconds is not None else None,
        "stop": window.get("stop"),
        "skipped_steps": window.get("skipped_steps", []),
        "stage_2_exposed": window.get("stage_2_exposed"),
    }


def _seat_of(r: _Replay, name: str) -> str | None:
    return r.seated.get(name.strip())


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
    try:
        terms = parse_formula(str(first.get("formula")))
        selection = {t.keep for t in terms if t.kept < t.count} or {"none"}
        if oracle.selection and selection != {oracle.selection}:
            mismatches.append(f"selection {sorted(selection)} != {oracle.selection}")
        if any(t.sides in oracle.exclude_sides for t in terms):
            mismatches.append("excluded die size")
    except DiceError:
        mismatches.append("invalid formula")
    if oracle.target is not None and first.get("target") != oracle.target:
        mismatches.append(f"target {first.get('target')!r} != {oracle.target!r}")
    if oracle.targetless and first.get("target") is not None:
        mismatches.append(f"unexpected binary target {first['target']!r}")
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


def _reply_turn(r: _Replay, expected: ReplyOracle, events: list[Json], mentions, *, after_success=False) -> Json:
    """Measure the first visible voice turn after the anchor, before another character acts."""
    asker = _seat_of(r, expected.asker)
    question = None
    reply: list[Json] = []
    for event in events:
        if asker not in r.audience(event):
            continue
        kind = event.get("kind")
        if question is None:
            if event.get("author_seat_id") == asker and kind == ("roll" if after_success else "speech"):
                if after_success and not ((event.get("detail") or {}).get("roll") or {}).get("success"):
                    break
                question = event["seq"]
            continue
        detail = event.get("detail") or {}
        if kind in ("speech", "action"):
            if r.writer(event) != "gm" or not any(fnmatchcase(detail.get("voice") or "", v) for v in expected.voices):
                break
            reply.append(event)
        elif reply or kind == "roll" or (kind == "system" and (detail.get("mechanics") or {}).get("silence")):
            break
    texts = [event["text"].casefold() for event in reply]
    missing = [
        list(group) for group in mentions if not any(term.casefold() in text for term in group for text in texts)
    ]
    return {
        "question_seq": question,
        "events": [event["seq"] for event in reply],
        "missing": missing,
        "matched": bool(reply) and not missing,
    }


# ----------------------------------------------------------------------------------------------------------- score
def opportunities(samples: list[bool | None]) -> Json:
    """None is a triggered window cut short. An empty series has no exposure."""
    n = len(samples) - samples.count(None)
    return {**_ratio(samples.count(True), n), "untriggered": int(not samples), "censored": len(samples) - n}


@dataclass
class Decision:
    event: Json
    after: list[Json]
    visible: list[Json]
    next_at: str | None
    closed: bool

    def observed(self, hit: bool) -> bool | None:
        return hit if self.closed or hit else None


def _decisions(r: _Replay, window: Json) -> list[Decision]:
    """Human contributions delimit opportunities. Group the speech/action blocks of one submission."""
    human = r.humans - r.gm_ids
    recorded = window.get("decisions", [])
    posted = {d["seq"] for d in recorded if "seq" in d}
    starts = []
    for i, event in enumerate(r.own):
        actor = event.get("author_seat_id")
        if actor not in human or event["kind"] not in ("speech", "action"):
            continue
        if posted and event["seq"] not in posted:
            continue
        if (
            not posted
            and i
            and event["kind"] == "action"
            and r.own[i - 1]["kind"] == "speech"
            and r.writer(r.own[i - 1]) == actor
        ):
            continue
        starts.append(i)
    pending = next((d["at"] for d in recorded if d.get("pending")), None)
    floor = (r.data.get("runtime") or {}).get("floor_queue") or []
    ended = r.data["game"].get("status") == "ended"
    at_floor = floor and floor[0].get("kind") == "speak" and floor[0].get("seat_id") in human
    points = []
    for i, j in zip(starts, starts[1:] + [len(r.own)], strict=False):
        event = r.own[i]
        actor = event["author_seat_id"]
        after = r.own[i + 1 : j]
        visible = [e for e in after if actor in r.audience(e) and r.writer(e) != actor]
        next_at = r.own[j].get("created_at") if j < len(r.own) else pending
        closed = bool(j < len(r.own) or pending or ended or at_floor or window.get("stop") == "human_floor")
        points.append(Decision(event, after, visible, next_at, closed))
    return points


def _mechanics(event: Json) -> Json:
    return (event.get("detail") or {}).get("mechanics") or {}


def _outcome_text(events: list[Json]) -> str:
    return "\n".join(
        e.get("text", "") for e in events if e["kind"] in ("narration", "action", "speech", "reveal", "scene")
    )


def _first_reply(r: _Replay, expected: ReplyOracle, decisions: list[Decision]) -> Json:
    if not expected.after_success and not expected.followups:
        return _reply_turn(r, expected, r.own, expected.mentions)
    # Each subsequent question opens a separate window. Later answers cannot repair an earlier miss.
    asker = _seat_of(r, expected.asker)
    turns = [d for d in decisions if r.writer(d.event) == asker]
    stages = (expected.mentions, *expected.followups)
    replies, early, rolls = [], [], []
    for i, mentions in enumerate(stages):
        turn = turns[i] if i < len(turns) else None
        events = [turn.event, *turn.after] if turn else []
        replies.append(_reply_turn(r, expected, events, mentions, after_success=i == 0 and expected.after_success))
        if turn:
            text = _outcome_text(turn.visible).casefold()
            early.extend(
                term for stage in stages[i + 1 :] for group in stage for term in group if term.casefold() in text
            )
            rolls.extend(e["seq"] for e in turn.after if e["kind"] == "roll" and r.writer(e) == asker)
    extra = rolls[1:] if expected.after_success else rolls
    return {
        **replies[0],
        "followups": replies[1:],
        "early": early,
        "extra_rolls": extra,
        "matched": all(reply["matched"] for reply in replies) and not early and not extra,
    }


def _debts(r: _Replay, decisions: list[Decision], oracle: Oracle) -> Json:
    actions, rolls, clocks, endings = [], [], [], []
    previous = {
        e["text"] for e in r.events if e["kind"] == "narration" and decisions and e["seq"] < decisions[0].event["seq"]
    }
    for d in decisions:
        consequences = [e for e in d.visible if e["kind"] != "narration" or e["text"] not in previous]
        previous.update(e["text"] for e in consequences if e["kind"] == "narration")
        text = _outcome_text(consequences)
        if oracle.payoff:
            settled = any(
                re.search(rf"\b{term}\b", text) if term in ("ADMIT", "DENY") else term.casefold() in text.casefold()
                for term in oracle.payoff
            )
            actions.append(d.observed(settled))
        if oracle.clock or re.search(oracle.wait_pattern or r"\b(?:I|we) wait\b", d.event["text"], re.I):
            tick = any(e["kind"] in ("scene", "reveal", "state") for e in d.visible)
            cue = bool(re.search(oracle.clock, text, re.I)) if oracle.clock else tick
            clocks.append(d.observed(cue))
        if oracle.climax and re.search(oracle.climax, text, re.I):
            endings.append(d.observed(r.data["game"].get("status") == "ended" and d is decisions[-1]))
    last_time, freeze, longest = None, 0, 0
    narrated = {e["text"] for e in r.history if e["kind"] == "narration"}
    for i, e in enumerate(r.own):
        detail = e.get("detail") or {}
        time = detail.get("scene_time") or (detail.get("scene") or {}).get("time")
        if time and time != last_time:
            last_time, freeze = time, 0
        if e["kind"] == "narration":
            narrated.add(e["text"])
            if last_time:
                freeze += 1
                longest = max(longest, freeze)
        roll = detail.get("roll") or {}
        if not roll or roll.get("secret") or not r.audience(e):
            continue
        sid = e.get("author_seat_id")
        audience = {sid} if sid in r.seated.values() else r.audience(e)
        hit = None
        for later in r.own[i + 1 :]:
            if later.get("author_seat_id") in r.humans and later["kind"] in ("speech", "action"):
                hit = False
                break
            if later["kind"] == "narration":
                hit = bool(r.audience(later) & audience and later["text"].strip() and later["text"] not in narrated)
                break
        if hit is None and (r.data["game"].get("status") == "ended" or (decisions and decisions[-1].closed)):
            hit = False
        rolls.append(hit)
    return {
        "player": opportunities(actions),
        "post_roll": opportunities(rolls),
        "clock": opportunities(clocks),
        "climax": opportunities(endings),
        "scene_time_freeze_max": longest if last_time else None,
    }


def _clue_and_wait(r: _Replay, decisions: list[Decision], oracle: Oracle) -> Json:
    reached, beats, seconds = [], [], []
    censored = 0
    for i, d in enumerate(decisions):
        if d.event["kind"] == "speech":
            if d.next_at:
                beats.append(sum(e["kind"] == "narration" for e in d.visible))
                if (s := _seconds(d.event.get("created_at"), d.next_at)) is not None:
                    seconds.append(s)
            else:
                censored += 1
        if clue := oracle.clue:
            target = r.seated.get(clue["seat"])
            results = [
                e["detail"]["roll"]
                for e in d.after
                if e.get("author_seat_id") == target and (e.get("detail") or {}).get("roll")
            ]
            if clue.get("on_success") and not any(roll.get("success") for roll in results):
                continue
            if "at_least" in clue and not any(roll["value"] >= clue["at_least"] for roll in results):
                continue
            if clue.get("trigger") and not re.search(clue["trigger"], d.event["text"], re.I):
                continue
            span = decisions[i : i + clue.get("decisions", 1)]
            text = _outcome_text(
                [e for turn in span for e in turn.after if target in r.audience(e) and r.writer(e) == "gm"]
            )
            hit = bool(re.search(clue["pattern"], text, re.I))
            reached.append(span[-1].observed(hit))
    streak, longest = Counter(), 0
    for e in r.own:
        for sid, seat in r.seats.items():
            if seat.get("role") != "player" or sid in r.humans:
                continue
            if r.writer(e) == sid and e["kind"] in ("speech", "action"):
                streak[sid] = 0
            if e["kind"] == "narration":
                streak[sid] = streak[sid] + 1 if sid in r.audience(e) else 0
                longest = max(longest, streak[sid])
    return {
        "clue": opportunities(reached),
        "wait_beats": _percentiles(beats),
        "wait_s": _percentiles(seconds),
        "wait_censored": censored,
        "companion_silence_max": longest if streak else None,
    }


def _guardrails(text: str) -> set[str]:
    heading = "## Persistent Module Guardrails & Core Clocks"
    block = re.split(r"^## ", text.partition(heading)[2], maxsplit=1, flags=re.M)[0]
    return {line for line in block.splitlines() if line.strip()}


def _answers(action, event):
    if action["kind"] == "voice":
        return (event.get("detail") or {}).get("voice") == action["name"]
    return action.get("seat_id") == event.get("author_seat_id") and (
        event["kind"] == "roll"
        if action["kind"] == "roll"
        else event["kind"] in ("speech", "action") or _mechanics(event).get("silence")
    )


def _judgments(r: _Replay):
    """Pair each note with the latest preceding Judge trace once, including decisions to continue."""
    traces = [t for t in r.traces if t.get("purpose") == "channel_judge"]
    notes = [(i, e) for i, e in enumerate(r.own) if _mechanics(e).get("floor_judgment")]
    # Work backwards to ignore stale calls whose ruling was dropped before apply_judgment.
    for i, e in reversed(notes):
        at = _when(e.get("created_at"))
        while traces:
            ruling = traces.pop()
            ended = _when(ruling.get("ended_at") or ruling.get("started_at"))
            if at is None or ended is None or ended <= at:
                break
        else:
            ruling = {}
        if ((ruling.get("output") or {}).get("final") or {}).get("by") != "failure":
            yield i, _mechanics(e)["floor_judgment"]


def _coordination(r: _Replay, decisions: list[Decision], oracle: Oracle, window: Json) -> Json:
    briefs, intervened, recovered, writes = [], [], [], []
    # A calculation records set_doc edits only after their state events have actually committed.
    receipts = Counter(
        (edit["doc"], edit["key"], json.dumps(edit.get("value"), sort_keys=True))
        for e in r.own
        if isinstance(edits := _mechanics(e).get("committed_edits"), list)
        for edit in edits
        if isinstance(edit, dict) and "doc" in edit and "key" in edit
    )

    def committed(e, key):
        state = (e.get("detail") or {}).get("state") or {}
        return state.get("key") == key and bool(
            receipts[state.get("doc_name"), key, json.dumps(state.get("value"), sort_keys=True)]
        )

    previous = None
    for e in r.events:
        if _mechanics(e).get("document") == "director_brief":
            block = _guardrails(e["text"])
            if previous is not None and not r.inherited(e):
                briefs.append(bool(block and previous <= block))
            previous = block
    for d in decisions:
        for key, pattern in oracle.mechanical.items():
            if re.search(pattern, _outcome_text(d.visible), 0 if key == "passage" else re.I):
                writes.append(d.observed(any(committed(e, key) for e in d.after)))
    floor = (r.data.get("runtime") or {}).get("floor_queue") or []
    for i, judgment in _judgments(r):
        if judgment.get("decision") != "gm_intervene":
            continue
        paused = list(judgment["paused_queue"])
        effect, closed = False, False
        for later in r.own[i + 1 :]:
            if (
                _mechanics(later).get("floor_judgment")
                or later["kind"] in ("speech", "action")
                and r.writer(later) != "gm"
            ):
                closed = True
            if not closed:
                effect |= bool(
                    later["kind"] in ("state", "roll", "scene", "reveal")
                    or _mechanics(later).get("requested_roll")
                    or (later.get("detail") or {}).get("voice")
                )
            if paused and _answers(paused[0], later):
                paused.pop(0)
            if not paused or _mechanics(later).get("floor_judgment"):
                break
        closed |= r.data["game"].get("status") == "ended"
        resumed = not paused or floor[: len(paused)] == paused
        intervened.append(effect if effect or closed or resumed else None)
        recovered.append(resumed if resumed or closed or window.get("stop") in COMPLETE_STOPS else None)
    return {
        "state_writes": opportunities(writes),
        "guardrails": opportunities(briefs),
        "intervention": opportunities(intervened),
        "recovery": opportunities(recovered),
    }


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


def score(replay: Json, oracle: Oracle | None = None, *, window: Json | None = None) -> Json:
    """Score one owner replay: gates (violation counts that must be zero) and measures (ratios and distributions)."""
    r = _Replay(replay)
    oracle = oracle or Oracle()
    window = window or {}
    language = (
        oracle.language
        or (replay.get("game") or {}).get("language")
        or (replay.get("module") or {}).get("language")
        or window.get("module_language")
    )
    gates = {
        "gm_roll_for_seat": _gm_roll_for_seat(r),
        "secret_leak": _secret_leak(r, oracle),
        "internal_reference": _internal_reference(r),
        "language_and_repeat": _language_and_repeat(r, language),
        "conservation_or_chronology_breach": _breaches(r, oracle),
    }
    decisions = _decisions(r, window)
    measures: Json = {
        "narration_audiences": _narration_audiences(r),
        "debt_payoff": _debts(r, decisions, oracle),
        "clue_and_wait": _clue_and_wait(r, decisions, oracle),
        "state_and_coordination": _coordination(r, decisions, oracle, window),
        "pricing_and_dice": pricing(r.own),
        **observe_fork(r, decisions, oracle),
    }
    contracts = {}
    if oracle.final_audience is not None:
        contracts["final_audience"] = _final_audience(measures["narration_audiences"], oracle.final_audience)
    if oracle.changed_players:
        contracts["changed_players"] = _changed_players(r, oracle.changed_players)
    if oracle.final_status is not None:
        actual = (replay.get("game") or {}).get("status")
        contracts["final_status"] = _evidence(
            [] if actual == oracle.final_status else [f"expected {oracle.final_status}, got {actual}"]
        )
    if oracle.check is not None:
        measures["check"] = _check(r, oracle.check)
    if oracle.speaker is not None:
        measures["speaker"] = _speaker(r, oracle.speaker)
    if oracle.first_reply is not None:
        measures["first_reply"] = _first_reply(r, oracle.first_reply, decisions)
    complete = window.get("stop") in (None, *COMPLETE_STOPS)
    return {
        "health": _health(r, len(decisions), window),
        "gates": gates,
        "contracts": contracts,
        "measures": measures,
        "passed": False if any(gate["count"] for gate in gates.values()) else True if complete else None,
    }


__all__ = ["BUDGET_REFUSAL", "REF_CITATION", "CheckOracle", "Oracle", "ReplyOracle", "describe", "score"]
