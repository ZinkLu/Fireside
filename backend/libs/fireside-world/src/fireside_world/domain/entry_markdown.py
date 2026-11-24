"""A document file consists of metadata followed by its unmodified Markdown source."""

from pathlib import PurePosixPath
from typing import Any, Literal

import yaml
from fireside_kernel.errors import ValidationError
from fireside_kernel.front_matter import normalize_newlines, split_front_matter
from pydantic import BaseModel, ConfigDict, Field, JsonValue
from pydantic import ValidationError as InputError

from fireside_world.domain.model import DocumentSource, Entity

MAX_FILES = 500
MAX_FILE_CHARS = 500_000


class EntryFile(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    filename: str
    name: str = Field(min_length=1, max_length=200)
    doc_type: str = Field(default="text", alias="type")
    aliases: tuple[str, ...] = ()
    summary: str = ""
    attributes: dict[str, JsonValue] = Field(default_factory=dict)
    avatar_ref: str | None = None
    source: DocumentSource | None = None
    body: str
    seat: Literal["player", "npc"] | None = None
    seat_order: int = 0
    goal: str = ""


def parse_entry_file(filename: str, text: str) -> EntryFile:
    if len(text) > MAX_FILE_CHARS:
        raise ValidationError("Document exceeds the size limit", {"file": filename})
    front, body = split_front_matter(filename, normalize_newlines(text))
    front.setdefault("name", PurePosixPath(filename).stem)
    try:
        return EntryFile.model_validate({**front, "body": body, "filename": filename})
    except InputError as exc:
        raise ValidationError("Invalid document metadata", {"file": filename, "reason": str(exc)}) from exc


def entry_front_matter(entity: Entity) -> dict[str, Any]:
    front: dict[str, Any] = {"name": entity.name, "type": entity.doc_type}
    if entity.aliases:
        front["aliases"] = list(entity.aliases)
    if entity.summary:
        front["summary"] = entity.summary
    if entity.attributes:
        front["attributes"] = entity.attributes
    if entity.avatar_ref:
        front["avatar_ref"] = entity.avatar_ref
    return front


def file_text(front: dict[str, Any], body: str) -> str:
    return "---\n" + yaml.safe_dump(front, allow_unicode=True, sort_keys=False) + "---\n\n" + body


def entry_file_text(entity: Entity) -> str:
    return file_text(entry_front_matter(entity), entity.body_markdown)
