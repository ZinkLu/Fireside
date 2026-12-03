"""Module archives carry and remap every asset a document's typed metadata names."""

from fireside.models.ids import EntityId, WorldId
from fireside.models.world import CharacterMeta, Entity
from fireside.module.service import packages


class PortraitMeta(CharacterMeta):
    """Metadata of a special document type that names assets, as a future type may."""

    portrait: str | None = None
    pins: dict[str, list[str]] = {}


def hero() -> Entity:
    # The character type is bound to CharacterMeta, so build the document without its type check to stand in for
    # a future special type whose metadata holds asset references.
    return Entity.model_construct(
        id=EntityId("ent_hero"),
        container_id=WorldId("wld_hero"),
        name="Mara",
        doc_type="character",
        avatar_ref="med_avatar",
        meta=PortraitMeta(seat="player", portrait="med_portrait", pins={"map": ["med_pin", "med_deep"]}),
    )


def test_export_collects_and_rewrites_every_asset_named_inside_metadata():
    doc = hero()
    refs = packages._entity_assets(doc)
    assert refs == {"med_avatar", "med_portrait", "med_pin", "med_deep"}
    packed = packages._packed(doc, {ref: f"assets/{ref}" for ref in refs})
    assert packed.avatar_ref == "assets/med_avatar"
    assert packed.meta is not None
    assert packed.meta.model_dump() == {
        "seat": "player",
        "portrait": "assets/med_portrait",
        "pins": {"map": ["assets/med_pin", "assets/med_deep"]},
    }
    assert packages._archive_paths(packed.meta.model_dump()) == {
        "assets/med_portrait",
        "assets/med_pin",
        "assets/med_deep",
    }


def test_import_maps_archive_paths_back_to_the_installed_assets():
    doc = hero()
    packed = packages._packed(doc, {ref: f"assets/{ref}" for ref in packages._entity_assets(doc)})
    installed = packages._with_assets(
        packed, {f"assets/{ref}": f"med_new_{ref[4:]}" for ref in packages._entity_assets(doc)}
    )
    assert installed.avatar_ref == "med_new_avatar"
    assert installed.meta is not None
    assert installed.meta.model_dump() == {
        "seat": "player",
        "portrait": "med_new_portrait",
        "pins": {"map": ["med_new_pin", "med_new_deep"]},
    }
