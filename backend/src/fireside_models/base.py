"""The base class of Fireside's immutable shared models."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, override

from pydantic import BaseModel, ConfigDict


class FrozenModel(BaseModel):
    """An immutable value: keyword construction, field-wise equality and hashing, Pydantic validation."""

    if TYPE_CHECKING:
        # Type-check construction against the exact field types, as with the former dataclasses, so that IDs of
        # different resource families stay distinct. At runtime models validate in Pydantic's lax mode, so JSON,
        # YAML and HTTP inputs still coerce lists to tuples and strings to enums and datetimes.
        model_config = ConfigDict(frozen=True, strict=True)
    else:
        model_config = ConfigDict(frozen=True)

    @override
    def model_copy(self, *, update: Mapping[str, Any] | None = None, deep: bool = False) -> Self:
        unknown = sorted((update or {}).keys() - type(self).model_fields.keys())
        if unknown:
            # Pydantic would store unknown keys as stray attributes; reject them, as dataclasses.replace did.
            raise TypeError(f"{type(self).__name__} has no fields {', '.join(unknown)}")
        copied = super().model_copy(update=update, deep=deep)
        # Pydantic copies the instance dictionary, including cached properties derived from the old field values.
        # Drop them so the copy recomputes them from its own fields.
        for name in copied.__dict__.keys() - type(copied).model_fields.keys():
            del copied.__dict__[name]
        return copied

    @override
    def __str__(self) -> str:
        # Format like the former dataclasses, ClassName(field=value, ...), wherever a model is interpolated.
        return repr(self)


__all__ = ["FrozenModel"]
