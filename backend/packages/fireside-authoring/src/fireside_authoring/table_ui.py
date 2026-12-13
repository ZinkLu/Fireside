"""Layout invariants shared by authoring and portable archives."""

from collections.abc import Iterable

from fireside_docs.table_ui import validate_xml
from fireside_kernel.errors import ValidationError

from fireside_models.world import Entity, TableUiMeta


def validate_cards(docs: Iterable[Entity], *, packed: bool = False) -> None:
    cards = [doc for doc in docs if doc.doc_type == "table_ui"]
    if len(cards) > 1:
        raise ValidationError("Only one table_ui document is allowed per container")
    for doc in cards:
        if doc.attributes or doc.avatar_ref is not None or doc.source or not isinstance(doc.meta, TableUiMeta):
            raise ValidationError("table_ui requires TableUiMeta and no attributes, avatar or source")
        if any(not ref.startswith("assets/" if packed else "med_") for ref in doc.meta.assets.values()):
            raise ValidationError("Expected archive asset paths" if packed else "Expected installed image IDs")
        validate_xml(doc.body_markdown, doc.meta.assets)
