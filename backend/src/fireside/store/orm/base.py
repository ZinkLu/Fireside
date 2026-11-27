"""SQLAlchemy declarative base and custom type mappings."""

from __future__ import annotations

from datetime import datetime
from typing import Any, ClassVar

from sqlalchemy import MetaData, Text
from sqlalchemy.orm import DeclarativeBase, MappedAsDataclass

from fireside.store.orm.types import UtcDateTime
from fireside_models import ids

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(MappedAsDataclass, DeclarativeBase):
    metadata: ClassVar[MetaData] = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map: ClassVar[dict[Any, Any]] = {  # SQLAlchemy class metadata excluded from the dataclass fields.
        str: Text(),
        datetime: UtcDateTime(),
        **{
            value: Text()
            for value in (
                ids.WorldId,
                ids.ModuleId,
                ids.ModuleVersionId,
                ids.GameId,
                ids.GameEventId,
                ids.KnowledgeId,
                ids.EntityId,
                ids.SeatId,
                ids.UsageId,
                ids.PrincipalId,
                ids.InviteId,
                ids.MediaAssetId,
                ids.TaskId,
                ids.AgentTraceId,
                ids.AuthoringSessionId,
                ids.AuthoringMessageId,
                ids.AuthoringProposalId,
            )
        },
    }


__all__ = ["Base"]
