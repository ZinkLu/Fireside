"""Persisted identifiers, fingerprints and JSON columns stay byte-stable across refactors."""

from __future__ import annotations

import json
from pathlib import Path

from fireside_models.agents import ToolCallRecord
from fireside_models.ids import EntityId, RuleSnapshotId, SeatId, WorldId
from fireside_models.media import FaceFocus, MediaProvenance
from fireside_models.play import (
    ChannelState,
    EventDetail,
    EventVisibility,
    FloorAction,
    GmAction,
    PendingRoll,
    RollAction,
    RollOutcome,
    Scene,
    SpeakAction,
    StateChange,
    VoiceAction,
)
from fireside_authoring.service.entities import entity_fingerprint
from fireside_models.rule import DocumentTypeSchema, PropertySchema, resolve_rule_schema
from fireside_models.world import CharacterMeta, WorldEdition, WorldSnapshot, WorldSource
from fireside_models.world import DocumentSource, Entity, TreeNode
from fireside_models.ids import stable_id
from fireside_models.module import ModuleContent
from fireside_authoring.content import content_fingerprint
from fireside_models.world import document_paths
from fireside_models.rule import RuleDocument, RuleSnapshot, rule_fingerprint

from fireside_store.codec import to_jsonable
from fireside_store.entities.media import MediaAssetData
from fireside_store.orm.types import JsonOf

SNAPSHOT = Path(__file__).with_name("persisted_formats.json")

WORLD = WorldId("wld_01J0000000000000000000000A")
HERO = EntityId("ent_01J0000000000000000000000B")
INN = EntityId("ent_01J0000000000000000000000C")
SEAT = SeatId("seat_01J0000000000000000000000F")
TREE = (
    TreeNode(id="dir_A", kind="folder", name="Places"),
    TreeNode(id="dir_B", kind="folder", name="Inns", parent_id="dir_A"),
    TreeNode(id=INN, kind="file", parent_id="dir_B"),
    TreeNode(id=HERO, kind="file"),
)
HERO_ENTITY = Entity(
    id=HERO,
    container_id=WORLD,
    name="Mara Vey",
    doc_type="character",
    aliases=("Mara", "Mára"),
    summary="Harbor watch officer",
    avatar_ref="med_01J0000000000000000000000D",
    attributes={"hp": 10, "speed": 7.5, "brave": True, "tags": ["watch", "harbor"], "stats": {"str": 12, "note": None}},
    body_markdown="# Mara\n\nKeeps the [[Inn]] key.",
    source=DocumentSource(snapshot_id="snap", document_id=INN, overridden=True),
)
INN_ENTITY = Entity(id=INN, container_id=WORLD, name="Inn", body_markdown="Warm fire.")
SEATED_HERO = HERO_ENTITY.model_copy(update={"meta": CharacterMeta(seat="npc")})
DOC_TYPES = (
    DocumentTypeSchema(
        key="spell",
        label="Spell",
        icon="wand",
        description="Arcane effects",
        default_folder="Spells",
        aliases=("magic",),
        properties=(
            PropertySchema(key="level", hint="Spell level", kind="number", default="1", group="Core"),
            PropertySchema(key="school", kind="select", options=("evocation", "illusion")),
        ),
        body_template="## Effect",
    ),
)
RULE_TREE = (TreeNode(id="dir_S", kind="folder", name="Spells"), TreeNode(id=INN, kind="file", parent_id="dir_S"))
RULE_DOCS = (
    RuleDocument(
        id=INN,
        container_id=WORLD,
        name="Fireball",
        doc_type="spell",
        aliases=("Fire Ball",),
        attributes={"level": 3, "school": "evocation", "core": True},
        body_markdown="Deals fire damage.",
        path="Spells/Fireball",
    ),
)
EDITION = WorldEdition(
    world_id=WORLD, name="Harbor", rules="dnd5e", description="A foggy port", license_note="CC BY 4.0", file_tree=TREE
)
CONTENT = ModuleContent(
    title="The Midnight Letter",
    seed="Fog rolls in.",
    rules="dnd5e",
    rule_snapshot_id=RuleSnapshotId("rsn_01J0000000000000000000000E"),
    source_world_id=WORLD,
    sources=(WorldSource(world_id=WORLD, name="Harbor", snapshot_id="abc"),),
    world_name="Harbor",
    world_description="A foggy port",
    entities=(HERO_ENTITY, INN_ENTITY),
    file_tree=TREE,
)
RULE_SNAPSHOT = RuleSnapshot(
    id=RuleSnapshotId("rsn_01J0000000000000000000000E"),
    system="dnd5e",
    title="D&D 5e",
    fingerprint="f" * 64,
    doc_types=DOC_TYPES,
    file_tree=RULE_TREE,
    documents=RULE_DOCS,
)
DETAIL = EventDetail(
    roll=RollOutcome(
        formula="1d20+3", value=17, reason="Spot", target=15, success=True, actor="Mara", dice=(14,), comparator=">="
    ),
    state=StateChange(key="hp", value=7, previous=10, seat_id=SEAT, seat_name="Mara"),
    whisper_seat_id=SEAT,
    knowledge_title="Key",
    mechanics={"dc": 15, "adv": False},
    voice="calm",
    shared=(SEAT,),
    doc=HERO,
)


def _column(tp: object, value: object) -> str | None:
    return JsonOf(tp).process_bind_param(value, None)  # pyrefly: ignore[bad-argument-type]


def current_formats() -> dict[str, object]:
    return {
        "stable_id": [stable_id("dir", "Places/Inns"), stable_id("rsn", "dnd5e:abc")],
        "document_paths": json.loads(json.dumps(document_paths(TREE))),
        "folder_paths": json.loads(json.dumps(document_paths(TREE, kind="folder"))),
        "world_snapshot_binding": to_jsonable(
            WorldSnapshot(edition=EDITION, documents=(INN_ENTITY, HERO_ENTITY)).binding
        ),
        "rule_fingerprint": rule_fingerprint("dnd5e", "D&D 5e", DOC_TYPES, RULE_TREE, RULE_DOCS),
        "content_fingerprint": content_fingerprint(CONTENT),
        "entity_fingerprint": [entity_fingerprint(HERO_ENTITY), entity_fingerprint(RULE_DOCS[0])],
        "resolved_rule_schema": to_jsonable(resolve_rule_schema("dnd5e", title="D&D", extra_doc_types=DOC_TYPES)),
        "columns": {
            "event_detail": _column(EventDetail, DETAIL),
            "event_detail_default": _column(EventDetail, EventDetail()),
            "event_visibility": _column(EventVisibility, EventVisibility(kind="seats", seat_ids=(SEAT,))),
            "scene": _column(Scene, Scene(title="Docks", time="Night")),
            "scene_with_place": _column(Scene, Scene(title="Docks", time="Night", place=INN)),
            "pending_roll": _column(
                PendingRoll, PendingRoll(seat_id=SEAT, formula="1d20", reason="r", comparator="<=", target=12)
            ),
            # The games table checks the kind of the queue's last entry, so this layout is part of the schema.
            "floor_queue": _column(
                tuple[FloorAction, ...],
                (
                    RollAction(seat_id=SEAT, formula="1d20", reason="r", comparator="<=", target=12, basis="DEX +2"),
                    SpeakAction(seat_id=SEAT),
                    GmAction(),
                ),
            ),
            "channel": _column(
                ChannelState,
                ChannelState(
                    unjudged_seq=7, paused_queue=(SpeakAction(seat_id=SEAT),), judge_reason="why", director_seq=5
                ),
            ),
            # Unseated figures the AI GM voices share the queue's JSON column with seated turns, before its tail.
            "floor_queue_with_voices": _column(
                tuple[FloorAction, ...],
                (
                    VoiceAction(name="the ferryman"),
                    SpeakAction(seat_id=SEAT),
                    VoiceAction(name="Inn keeper", doc=INN),
                    GmAction(),
                ),
            ),
            "channel_with_voices": _column(
                ChannelState,
                ChannelState(
                    unjudged_seq=7,
                    paused_queue=(VoiceAction(name="the ferryman"), SpeakAction(seat_id=SEAT)),
                    judge_reason="why",
                    director_seq=5,
                ),
            ),
            "media_provenance": _column(MediaProvenance, MediaProvenance(kind="uploaded", license_note="mine")),
            "media_asset_data": _column(
                MediaAssetData,
                MediaAssetData(
                    width=1536, height=2048, title="Mara", tags=("hero",), focus=FaceFocus(x=384, y=122, s=768)
                ),
            ),
            "tool_calls": _column(
                tuple[ToolCallRecord, ...],
                (ToolCallRecord(name="roll", args={"f": "1d20"}, result_preview="17", result_chars=2, ms=5),),
            ),
            "entity_seated": _column(Entity, SEATED_HERO),
            "module_sources": _column(tuple[WorldSource, ...], CONTENT.sources),
            "module_content": _column(ModuleContent, CONTENT),
            "file_tree": _column(tuple[TreeNode, ...], TREE),
            "world_edition": _column(WorldEdition, EDITION),
            "entity": _column(Entity, HERO_ENTITY),
            "rule_snapshot": _column(RuleSnapshot, RULE_SNAPSHOT),
            "doc_types": _column(tuple[DocumentTypeSchema, ...], DOC_TYPES),
        },
    }


def test_persisted_formats_match_snapshot():
    assert current_formats() == json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def test_empty_metadata_leaves_persisted_documents_unchanged():
    empty = HERO_ENTITY.model_copy(update={"meta": CharacterMeta()})
    assert "meta" not in empty.model_dump()
    assert _column(Entity, empty) == _column(Entity, HERO_ENTITY)
    assert entity_fingerprint(empty) == entity_fingerprint(HERO_ENTITY)


def test_json_columns_round_trip():
    for tp, value in (
        (ModuleContent, CONTENT),
        (RuleSnapshot, RULE_SNAPSHOT),
        (EventDetail, DETAIL),
        (WorldEdition, EDITION),
        (Entity, HERO_ENTITY),
    ):
        column = JsonOf(tp)
        assert column.process_result_value(column.process_bind_param(value, None), None) == value  # pyrefly: ignore[bad-argument-type]


def test_media_rows_stored_before_face_boxes_load_with_the_default_box():
    stored = '{"width":640,"height":480,"duration_ms":null,"title":"Inn","caption":null,"tags":[],"license_note":null}'
    data = JsonOf(MediaAssetData).process_result_value(stored, None)
    assert data == MediaAssetData(width=640, height=480, title="Inn")
    assert data is not None and data.focus is None


def test_events_stored_with_a_party_group_keep_their_recorded_audience():
    stored = '{"kind":"scene","group":"tower","seat_ids":["seat_01J0000000000000000000000F"]}'
    assert JsonOf(EventVisibility).process_result_value(stored, None) == EventVisibility(kind="scene", seat_ids=(SEAT,))


def test_legacy_scene_and_event_detail_load_without_doc_pointers():
    from fireside_models.ids import MediaAssetId

    stored_scene = '{"title":"Docks","time":"Night"}'
    assert JsonOf(Scene).process_result_value(stored_scene, None) == Scene(title="Docks", time="Night", place=None)
    stored_detail = (
        '{"roll":null,"state":null,"whisper_seat_id":null,"knowledge_title":null,"mechanics":{},"voice":"","shared":[]}'
    )
    assert JsonOf(EventDetail).process_result_value(stored_detail, None) == EventDetail(doc=None)

    # New optional image pointers round-trip when set and stay omitted when unset.
    img_id = MediaAssetId("med_01J0000000000000000000000G")
    scene_with_img = Scene(title="Docks", time="Night", place=INN, image=img_id)
    assert JsonOf(Scene).process_result_value(_column(Scene, scene_with_img), None) == scene_with_img
    assert "image" not in (_column(Scene, Scene(title="Docks", time="Night")) or "")
    detail_with_img = EventDetail(doc=INN, image=img_id)
    assert JsonOf(EventDetail).process_result_value(_column(EventDetail, detail_with_img), None) == detail_with_img
    assert "image" not in (_column(EventDetail, EventDetail()) or "")

    # Optional structured scene heading fields round-trip when set and stay omitted when unset.
    detail_with_scene = EventDetail(doc=INN, scene_title="Docks, Pier 2", scene_time="Dusk, Fog")
    assert JsonOf(EventDetail).process_result_value(_column(EventDetail, detail_with_scene), None) == detail_with_scene
    default_json = _column(EventDetail, EventDetail()) or ""
    assert "scene_title" not in default_json and "scene_time" not in default_json
    legacy_detail = JsonOf(EventDetail).process_result_value(stored_detail, None)
    assert legacy_detail is not None and legacy_detail.scene_title is None and legacy_detail.scene_time is None


def test_module_content_cover_ref_omitted_when_unset_and_round_trips_when_set():
    from fireside_models.ids import MediaAssetId

    assert "cover_ref" not in CONTENT.model_dump()
    assert "cover_ref" not in (_column(ModuleContent, CONTENT) or "")
    legacy_json = json.loads(SNAPSHOT.read_text(encoding="utf-8"))["columns"]["module_content"]
    loaded_legacy = JsonOf(ModuleContent).process_result_value(legacy_json, None)
    assert loaded_legacy == CONTENT
    assert loaded_legacy is not None and loaded_legacy.cover_ref is None

    cover_id = MediaAssetId("med_01J0000000000000000000000H")
    with_cover = CONTENT.model_copy(update={"cover_ref": cover_id})
    encoded = _column(ModuleContent, with_cover)
    assert encoded is not None and f'"cover_ref":"{cover_id}"' in encoded
    assert JsonOf(ModuleContent).process_result_value(encoded, None) == with_cover
    assert content_fingerprint(with_cover) != content_fingerprint(CONTENT)


if __name__ == "__main__":
    SNAPSHOT.write_text(json.dumps(current_formats(), indent=2) + "\n", encoding="utf-8")
