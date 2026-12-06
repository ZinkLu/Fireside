"""Pure viewer-scoped game recap aggregation and Markdown transcript rendering."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import JsonValue

from fireside.models.ids import SeatId
from fireside.models.play import (
    EventKind,
    Game,
    GameEvent,
    GameRecap,
    KnowledgeEntry,
    RecapClue,
    RecapLine,
    RollOutcome,
    Seat,
)

STORY_EVENT_KINDS: frozenset[EventKind] = frozenset(
    {"narration", "speech", "action", "roll", "state", "scene", "system", "calculation"}
)
PRIVATE_EVENT_KINDS: frozenset[EventKind] = frozenset({"whisper", "reveal"})
RECAP_EVENT_KINDS: frozenset[EventKind] = STORY_EVENT_KINDS | PRIVATE_EVENT_KINDS

_DIE_SIDES_RE = re.compile(r"\b\d*d(\d+)", re.IGNORECASE)
_UNSAFE_FILENAME_RE = re.compile(r'[/\\"\r\n;]+')
_NON_ASCII_FILENAME_RE = re.compile(r"[^A-Za-z0-9_-]+")


def classify_roll_critical(roll: RollOutcome) -> Literal["crit-success", "crit-fail"] | None:
    """Classify a roll outcome as a critical success, critical failure, or ordinary check."""
    if not roll.dice:
        return None
    match = _DIE_SIDES_RE.search(roll.formula)
    sides = int(match.group(1)) if match else 0
    if sides == 20:
        if 20 in roll.dice and roll.success is not False:
            return "crit-success"
        if 1 in roll.dice and roll.success is not True:
            return "crit-fail"
        return None
    if sides >= 6 and len(roll.dice) == 1:
        if roll.dice[0] == sides and roll.success is True:
            return "crit-success"
        if roll.dice[0] == 1 and roll.success is False:
            return "crit-fail"
    return None


def format_duration_english(duration_seconds: int) -> str:
    """Format elapsed seconds into a concise English duration label for Markdown export."""
    if duration_seconds < 60:
        return "Under 1 min"
    total_minutes = duration_seconds // 60
    hours, minutes = divmod(total_minutes, 60)
    if hours == 0:
        return f"{minutes} min"
    if minutes == 0:
        return f"{hours} hr"
    return f"{hours} hr {minutes} min"


def transcript_filenames(title: str) -> tuple[str, str]:
    """Build safe ASCII and UTF-8 attachment filenames for a game transcript download."""
    utf8_stem = _UNSAFE_FILENAME_RE.sub("-", title).strip(" .") or "game"
    ascii_stem = _NON_ASCII_FILENAME_RE.sub("-", title).strip("-") or "game"
    return f"{ascii_stem}-transcript.md", f"{utf8_stem}-transcript.md"


def _time_bounds(game: Game, recap_events: Sequence[GameEvent], *, privileged: bool) -> tuple[datetime, datetime, int]:
    first_at = recap_events[0].created_at if recap_events else None
    last_at = recap_events[-1].created_at if recap_events else None
    started_at = first_at if first_at is not None and first_at < game.created_at else game.created_at
    if privileged:
        ended_at = last_at if last_at is not None and last_at > game.updated_at else game.updated_at
    else:
        ended_at = last_at if last_at is not None else game.created_at
    if ended_at < started_at:
        ended_at = started_at
    duration_seconds = max(0, int((ended_at - started_at).total_seconds()))
    return started_at, ended_at, duration_seconds


def _count_scenes(story_events: Sequence[GameEvent]) -> int:
    scene_transitions = 0
    story_before_first_scene = False
    seen_scene = False
    for event in story_events:
        if event.kind == "scene":
            scene_transitions += 1
            seen_scene = True
        elif not seen_scene and event.kind in ("narration", "speech", "action"):
            story_before_first_scene = True
    if scene_transitions == 0:
        return 1 if story_events else 0
    return scene_transitions + (1 if story_before_first_scene else 0)


def _count_rolls(events: Sequence[GameEvent]) -> tuple[int, int, int]:
    roll_count = 0
    crit_success_count = 0
    crit_fail_count = 0
    for event in events:
        if event.kind != "roll" or event.detail.roll is None:
            continue
        roll_count += 1
        crit = classify_roll_critical(event.detail.roll)
        if crit == "crit-success":
            crit_success_count += 1
        elif crit == "crit-fail":
            crit_fail_count += 1
    return roll_count, crit_success_count, crit_fail_count


def _collect_clues(events: Sequence[GameEvent], revealed_knowledge: Sequence[KnowledgeEntry]) -> tuple[RecapClue, ...]:
    clues: list[RecapClue] = []
    seen: set[tuple[str, str]] = set()
    for event in events:
        if event.kind != "reveal":
            continue
        title = (event.detail.knowledge_title or "").strip()
        text = event.text.strip()
        key = (title, text)
        if key not in seen:
            seen.add(key)
            clues.append(RecapClue(key=str(event.id), title=title, text=text))
    for entry in revealed_knowledge:
        if entry.source != "revealed":
            continue
        title = entry.title.strip()
        text = entry.text.strip()
        key = (title, text)
        if key not in seen:
            seen.add(key)
            clues.append(RecapClue(key=str(entry.id), title=title, text=text))
    return tuple(clues)


def _extract_last_by_kind(
    events: Sequence[GameEvent],
    *,
    kinds: frozenset[EventKind],
    gm_seat_ids: set[SeatId],
    seat_names: dict[SeatId, str],
) -> dict[str, RecapLine]:
    result: dict[str, RecapLine] = {}
    for event in reversed(events):
        if event.kind not in kinds:
            continue
        text = event.text.strip()
        if not text:
            continue
        voice = event.detail.voice.strip()
        voiced = bool(voice)
        if not voiced and event.author_seat_id is not None and event.author_seat_id in gm_seat_ids:
            continue
        speaker = voice if voiced else (seat_names.get(event.author_seat_id, "") if event.author_seat_id else "")
        key = (
            f"voice:{speaker}"
            if voiced
            else (str(event.author_seat_id) if event.author_seat_id else f"speaker:{speaker}")
        )
        if key not in result:
            result[key] = RecapLine(
                key=key,
                speaker=speaker,
                text=text,
                seat_id=None if voiced else event.author_seat_id,
            )
    return result


def _collect_last_lines(seats: Sequence[Seat], story_events: Sequence[GameEvent]) -> tuple[RecapLine, ...]:
    gm_seat_ids = {seat.id for seat in seats if seat.role == "gm"}
    seat_names = {seat.id: seat.name for seat in seats}
    seat_order = {seat.id: index for index, seat in enumerate(seats)}
    last_by_key = _extract_last_by_kind(
        story_events,
        kinds=frozenset({"speech", "action"}),
        gm_seat_ids=gm_seat_ids,
        seat_names=seat_names,
    )
    # Prefer spoken dialogue over a later silent action when both exist for a character.
    speech_by_key = _extract_last_by_kind(
        story_events,
        kinds=frozenset({"speech"}),
        gm_seat_ids=gm_seat_ids,
        seat_names=seat_names,
    )
    merged = {**last_by_key, **speech_by_key}
    return tuple(
        sorted(
            merged.values(),
            key=lambda line: seat_order.get(line.seat_id, 999) if line.seat_id is not None else 1000,
        )
    )


def _speaker_label(seat_names: dict[SeatId, str], event: GameEvent, *, fallback: str = "Someone") -> str:
    voice = event.detail.voice.strip()
    if voice:
        return voice
    if event.author_seat_id is not None and (name := seat_names.get(event.author_seat_id)):
        return name
    return fallback


def _format_state_value(value: JsonValue) -> str:
    if value is None:
        return "cleared"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int, float)):
        return str(value)
    return json.dumps(value, ensure_ascii=False)


def build_game_recap(
    game: Game,
    seats: Sequence[Seat],
    events: Sequence[GameEvent],
    revealed_knowledge: Sequence[KnowledgeEntry] = (),
    *,
    privileged: bool = False,
) -> GameRecap:
    """Aggregate complete game statistics strictly from the viewer's visible events and revealed clues."""
    recap_events = [event for event in events if event.kind in RECAP_EVENT_KINDS]
    story_events = [event for event in recap_events if event.kind in STORY_EVENT_KINDS]
    started_at, ended_at, duration_seconds = _time_bounds(game, recap_events, privileged=privileged)
    roll_count, crit_success_count, crit_fail_count = _count_rolls(recap_events)
    return GameRecap(
        started_at=started_at,
        ended_at=ended_at,
        duration_seconds=duration_seconds,
        scene_count=_count_scenes(story_events),
        roll_count=roll_count,
        crit_success_count=crit_success_count,
        crit_fail_count=crit_fail_count,
        clues=_collect_clues(recap_events, revealed_knowledge),
        last_lines=_collect_last_lines(seats, story_events),
    )


def _render_roll_line(seat_names: dict[SeatId, str], event: GameEvent) -> str | None:
    roll = event.detail.roll
    if roll is None:
        return None
    actor = roll.actor or _speaker_label(seat_names, event)
    label = "Secret roll" if roll.secret else "Roll"
    reason = f" {roll.reason}" if roll.reason else ""
    verdict = " · Success" if roll.success is True else " · Failure" if roll.success is False else ""
    return f"> {label} · {actor}{reason}: {roll.formula} = {roll.value}{verdict}"


def _render_whisper_line(seat_names: dict[SeatId, str], gm_name: str, event: GameEvent) -> str:
    target_id = event.detail.whisper_seat_id
    if target_id is not None and event.author_seat_id == target_id:
        sender = seat_names.get(target_id, "Someone")
        recipient = gm_name
    else:
        sender = seat_names.get(event.author_seat_id, gm_name) if event.author_seat_id else gm_name
        recipient = seat_names.get(target_id, "Someone") if target_id else gm_name
    return f"> Whisper · {sender} -> {recipient}: {event.text}"


def _render_event_line(seat_names: dict[SeatId, str], gm_name: str, event: GameEvent) -> str | None:
    if event.kind == "scene":
        heading = event.text.strip()
        return f"### {heading}" if heading else None
    if event.kind == "narration":
        return event.text
    if event.kind == "speech":
        return f"**{_speaker_label(seat_names, event)}**: {event.text}"
    if event.kind == "action":
        return f"*{_speaker_label(seat_names, event)} ({event.text})*"
    if event.kind == "roll":
        return _render_roll_line(seat_names, event)
    if event.kind == "reveal":
        title = (event.detail.knowledge_title or "").strip() or "GM Reveal"
        return f"> Clue · {title}: {event.text}"
    if event.kind == "whisper":
        return _render_whisper_line(seat_names, gm_name, event)
    if event.kind == "state" and event.detail.state is not None:
        state = event.detail.state
        owner = f"{state.seat_name}'s " if state.seat_name else ""
        return f"> State · {owner}{state.key} -> {_format_state_value(state.value)}"
    return None


def render_transcript_markdown(
    game: Game,
    seats: Sequence[Seat],
    events: Sequence[GameEvent],
    recap: GameRecap,
) -> str:
    """Render a standalone viewer-scoped Markdown transcript from the complete visible event history."""
    seat_names = {seat.id: seat.name for seat in seats}
    gm_name = next((seat.name for seat in seats if seat.role == "gm"), "GM")
    roll_summary = (
        f"- Rolls: {recap.roll_count} "
        f"(Critical success {recap.crit_success_count} · Critical failure {recap.crit_fail_count})"
    )
    lines: list[str] = [
        f"# {game.title}",
        "",
        f"- Duration: {format_duration_english(recap.duration_seconds)}",
        f"- Scenes: {recap.scene_count}",
        roll_summary,
        "",
    ]
    if recap.clues:
        lines.extend(["## Revealed Clues", ""])
        lines.extend(f"- **{clue.title or 'Clue'}**: {clue.text}" for clue in recap.clues)
        lines.append("")
    if recap.last_lines:
        lines.extend(["## Final Lines", ""])
        lines.extend(f"- **{item.speaker or 'Someone'}**: {item.text}" for item in recap.last_lines)
        lines.append("")
    lines.extend(["## Transcript", ""])
    for event in events:
        rendered = _render_event_line(seat_names, gm_name, event)
        if rendered is not None:
            lines.extend([rendered, ""])
    return "\n".join(lines).rstrip() + "\n"
