"""Unit tests for viewer-scoped recap aggregation and Markdown transcript rendering."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fireside.models.ids import (
    new_game_event_id,
    new_game_id,
    new_module_id,
    new_module_version_id,
    new_seat_id,
)
from fireside.models.play import (
    EventDetail,
    EventKind,
    EventVisibility,
    Game,
    GameEvent,
    RollOutcome,
    Seat,
    StateChange,
)
from fireside.play.recap import (
    build_game_recap,
    classify_roll_critical,
    format_duration_english,
    render_transcript_markdown,
    transcript_filenames,
)


def _game_fixture() -> tuple[Game, tuple[Seat, Seat, Seat], datetime]:
    base = datetime(2026, 5, 1, 10, 0, 0, tzinfo=UTC)
    gid = new_game_id()
    game = Game(
        id=gid,
        module_id=new_module_id(),
        module_version_id=new_module_version_id(),
        title="Spring Pavilion / Snow Night",
        status="ended",
        created_at=base,
        updated_at=base + timedelta(hours=1, minutes=25),
    )
    seats = (
        Seat(id=new_seat_id(), game_id=gid, role="gm", name="GM", sort_order=0, created_at=base, updated_at=base),
        Seat(id=new_seat_id(), game_id=gid, role="player", name="Mara", sort_order=1, created_at=base, updated_at=base),
        Seat(
            id=new_seat_id(), game_id=gid, role="player", name="Quinn", sort_order=2, created_at=base, updated_at=base
        ),
    )
    return game, seats, base


def _event(
    game: Game,
    seq: int,
    kind: EventKind,
    text: str,
    vis: EventVisibility,
    at: datetime,
    *,
    author=None,
    detail: EventDetail = EventDetail(),
) -> GameEvent:
    return GameEvent(
        id=new_game_event_id(),
        game_id=game.id,
        seq=seq,
        kind=kind,
        visibility=vis,
        text=text,
        author_seat_id=author,
        detail=detail,
        created_at=at,
    )


def test_classify_roll_critical_and_duration_and_filenames():
    assert classify_roll_critical(RollOutcome(formula="1d20+3", dice=(20,), value=23, success=True)) == "crit-success"
    assert classify_roll_critical(RollOutcome(formula="2d20kh1+2", dice=(20, 7), value=22, success=True)) == (
        "crit-success"
    )
    assert classify_roll_critical(RollOutcome(formula="1d20+3", dice=(1,), value=4, success=False)) == "crit-fail"
    assert classify_roll_critical(RollOutcome(formula="1d20+3", dice=(14,), value=17, success=True)) is None
    assert classify_roll_critical(RollOutcome(formula="1d6", dice=(6,), value=6, success=True)) == "crit-success"
    assert classify_roll_critical(RollOutcome(formula="1d6", dice=(1,), value=1, success=False)) == "crit-fail"
    assert classify_roll_critical(RollOutcome(formula="2d6", dice=(6, 6), value=12, success=True)) is None
    assert classify_roll_critical(RollOutcome(formula="1d20", dice=(), value=0, success=None)) is None

    assert format_duration_english(20) == "Under 1 min"
    assert format_duration_english(42 * 60) == "42 min"
    assert format_duration_english(2 * 3600) == "2 hr"
    assert format_duration_english(2 * 3600 + 15 * 60) == "2 hr 15 min"

    ascii_name, utf8_name = transcript_filenames('Tower / "Night";\r\nGate')
    assert ascii_name.endswith("-transcript.md")
    assert "\r" not in utf8_name and "\n" not in utf8_name and "/" not in utf8_name and ";" not in utf8_name


def test_build_game_recap_deduplicates_clues_prefers_speech_and_scopes_duration():
    game, seats, base = _game_fixture()
    gm, mara, quinn = seats
    pub = EventVisibility(kind="scene", seat_ids=(gm.id, mara.id, quinn.id))
    priv_mara = EventVisibility(kind="seats", seat_ids=(gm.id, mara.id))

    events = [
        _event(game, 1, "narration", "Before the curtain rises.", pub, base),
        _event(game, 2, "scene", "Courtyard", pub, base + timedelta(minutes=5), author=gm.id),
        _event(game, 3, "speech", "The snow hides the footprints.", pub, base + timedelta(minutes=10), author=mara.id),
        _event(
            game,
            4,
            "action",
            "Tightens her cloak silently.",
            pub,
            base + timedelta(minutes=12),
            author=mara.id,
        ),
        _event(game, 5, "action", "Nods from the rafters.", pub, base + timedelta(minutes=14), author=quinn.id),
        _event(
            game,
            6,
            "speech",
            "Keep your blades sheathed.",
            pub,
            base + timedelta(minutes=15),
            author=gm.id,
            detail=EventDetail(voice="Innkeeper"),
        ),
        _event(game, 7, "speech", "Unvoiced GM line ignored.", pub, base + timedelta(minutes=16), author=gm.id),
        _event(
            game,
            8,
            "roll",
            "Mara: 1d20+4 = 24",
            pub,
            base + timedelta(minutes=20),
            author=mara.id,
            detail=EventDetail(
                roll=RollOutcome(
                    actor="Mara", reason="Listen", formula="1d20+4", dice=(20,), value=24, target=15, success=True
                )
            ),
        ),
        _event(
            game,
            9,
            "roll",
            "Quinn: 1d20+1 = 2",
            pub,
            base + timedelta(minutes=25),
            author=quinn.id,
            detail=EventDetail(
                roll=RollOutcome(
                    actor="Quinn", reason="Climb", formula="1d20+1", dice=(1,), value=2, target=12, success=False
                )
            ),
        ),
        _event(
            game,
            10,
            "reveal",
            "Swept clean by a sleeve.",
            priv_mara,
            base + timedelta(minutes=30),
            author=gm.id,
            detail=EventDetail(knowledge_title="Sill Snow"),
        ),
        _event(
            game,
            11,
            "reveal",
            "Bears an old family crest.",
            pub,
            base + timedelta(minutes=32),
            author=gm.id,
            detail=EventDetail(knowledge_title="Broken Blade"),
        ),
        _event(
            game,
            12,
            "whisper",
            "Watch the side gate.",
            priv_mara,
            base + timedelta(minutes=35),
            author=gm.id,
            detail=EventDetail(whisper_seat_id=mara.id),
        ),
        _event(
            game,
            13,
            "state",
            "hp = 8",
            priv_mara,
            base + timedelta(minutes=40),
            detail=EventDetail(state=StateChange(key="hp", value=8, seat_id=mara.id, seat_name="Mara")),
        ),
        _event(game, 14, "ooc", "Break for tea?", EventVisibility(kind="ooc"), base + timedelta(hours=2)),
        _event(game, 15, "note", "Personal scratchpad.", priv_mara, base + timedelta(hours=3), author=mara.id),
    ]

    player_recap = build_game_recap(game, seats, events, privileged=False)
    # Non-privileged viewer stops at the last visible story/private event (10:40), not game.updated_at (11:25) or OOC/note.
    assert player_recap.duration_seconds == 40 * 60
    assert player_recap.scene_count == 2  # Narration before Courtyard + Courtyard transition
    assert player_recap.roll_count == 2
    assert player_recap.crit_success_count == 1
    assert player_recap.crit_fail_count == 1
    assert [(c.title, c.text) for c in player_recap.clues] == [
        ("Sill Snow", "Swept clean by a sleeve."),
        ("Broken Blade", "Bears an old family crest."),
    ]
    assert [(line.speaker, line.text, line.seat_id) for line in player_recap.last_lines] == [
        ("Mara", "The snow hides the footprints.", mara.id),
        ("Quinn", "Nods from the rafters.", quinn.id),
        ("Innkeeper", "Keep your blades sheathed.", None),
    ]

    gm_recap = build_game_recap(game, seats, events, privileged=True)
    assert gm_recap.duration_seconds == 85 * 60

    markdown = render_transcript_markdown(game, seats, events, player_recap)
    assert "# Spring Pavilion / Snow Night" in markdown
    assert "- Duration: 40 min" in markdown
    assert "- Scenes: 2" in markdown
    assert "Critical success 1" in markdown and "Critical failure 1" in markdown
    assert "## Revealed Clues" in markdown and "**Broken Blade**" in markdown
    assert "## Final Lines" in markdown and "**Innkeeper**: Keep your blades sheathed." in markdown
    assert "### Courtyard" in markdown
    assert "> Whisper · GM -> Mara: Watch the side gate." in markdown
    assert "> State · Mara's hp -> 8" in markdown
    assert "Break for tea?" not in markdown
    assert "Personal scratchpad." not in markdown


def test_a_silence_reads_as_a_stage_cue_and_is_never_a_final_line():
    game, seats, base = _game_fixture()
    gm, mara, quinn = seats
    pub = EventVisibility(kind="scene", seat_ids=(gm.id, mara.id, quinn.id))
    silent = EventDetail(mechanics={"silence": True})
    events = [
        _event(game, 1, "speech", "Not a word about the bell.", pub, base, author=mara.id),
        _event(
            game, 2, "system", "Mara stays silent.", pub, base + timedelta(minutes=1), author=mara.id, detail=silent
        ),
        _event(
            game, 3, "system", "Quinn stays silent.", pub, base + timedelta(minutes=2), author=quinn.id, detail=silent
        ),
        _event(game, 4, "system", "The roll request was cancelled.", pub, base + timedelta(minutes=3)),
    ]
    recap = build_game_recap(game, seats, events)
    # A silence is the character's beat in the story, but it says nothing, so it never becomes a final line.
    assert [(line.speaker, line.text) for line in recap.last_lines] == [("Mara", "Not a word about the bell.")]
    transcript = render_transcript_markdown(game, seats, events, recap).split("## Transcript\n\n", 1)[1]
    # Each silence is a cue under its author's name; other table notices stay out of the transcript as before.
    assert transcript.strip().split("\n\n") == [
        "**Mara**: Not a word about the bell.",
        "> Silence · Mara",
        "> Silence · Quinn",
    ]
