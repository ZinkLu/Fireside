"""A document file consists of metadata followed by its unmodified Markdown source."""

from pathlib import PurePosixPath
from typing import Any, Self

import yaml
from fireside_kernel.errors import ValidationError
from fireside_kernel.front_matter import normalize_newlines, split_front_matter
from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator
from pydantic import ValidationError as InputError

from fireside_models.world import SPECIAL_DOC_TYPES, DocumentMeta, DocumentSource, Entity

MAX_FILES = 500
MAX_FILE_CHARS = 500_000

#: Front matter written before seats moved into typed metadata. The seat is lifted into `meta`; the goal text
#: and the array ordering patch are dropped because goals live in the body and order comes from the file tree.
_RETIRED_KEYS = ("seat", "seat_order", "goal")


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
    meta: DocumentMeta | None = None

    @model_validator(mode="before")
    @classmethod
    def _lift_retired_front_matter(cls, data: object) -> object:
        if not isinstance(data, dict):
            return data
        values = {key: value for key, value in data.items() if key not in _RETIRED_KEYS}
        if data.get("type", data.get("doc_type")) == "table_ui":
            if data.get("seat") is not None:
                raise ValueError("A table_ui cannot have a seat")
            if values.get("meta") in (None, {}):
                values["meta"] = {"version": 1}
        if values.get("meta") is None and data.get("seat") is not None:
            values["meta"] = {"seat": data["seat"]}
        return values

    @model_validator(mode="after")
    def _meta_belongs_to_doc_type(self) -> Self:
        if self.meta is not None and type(self.meta) is not SPECIAL_DOC_TYPES.get(self.doc_type):
            raise ValueError(f"Document type {self.doc_type!r} has no typed metadata")
        return self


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
    if entity.meta:
        front["meta"] = entity.meta.model_dump()
    return front


def file_text(front: dict[str, Any], body: str) -> str:
    return "---\n" + yaml.safe_dump(front, allow_unicode=True, sort_keys=False) + "---\n\n" + body


def entry_file_text(entity: Entity) -> str:
    return file_text(entry_front_matter(entity), entity.body_markdown)
