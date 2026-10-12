"""声明式基类（与 puzle-apps 同形：``MappedAsDataclass`` + ``DeclarativeBase``）。

- 主键是带前缀的 ULID 文本（``wld_…``），由领域层生成，不用自增；
- 时间列一律 ``UtcDateTime``，结构化列一律 ``JsonOf(T)``（见 ``orm/types.py``）；
- 实体只描述表结构与"实体 ↔ 领域对象"的转换（``to_domain`` / ``from_domain``），不放业务逻辑。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, ClassVar

from fireside_kernel import ids
from fireside_store.orm.types import UtcDateTime
from sqlalchemy import MetaData, Text
from sqlalchemy.orm import DeclarativeBase, MappedAsDataclass

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(MappedAsDataclass, DeclarativeBase):
    metadata: ClassVar[MetaData] = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map: ClassVar[dict[Any, Any]] = {  # SQLAlchemy 读取的类属性（不是数据类字段）
        str: Text(),
        datetime: UtcDateTime(),
        **{
            value: Text()
            for value in (
                ids.WorldId,
                ids.EntityId,
                ids.FactId,
                ids.TerminationId,
                ids.ChannelId,
                ids.SeatId,
                ids.SubChannelId,
                ids.EventId,
                ids.ActId,
                ids.BranchId,
                ids.RunId,
                ids.CandidateId,
                ids.ConflictId,
                ids.ReminderId,
                ids.AnnotationId,
                ids.UsageId,
                ids.ExportId,
                ids.ImportId,
                ids.ImportItemId,
                ids.PrincipalId,
                ids.InviteId,
                ids.MediaAssetId,
                ids.BindingId,
                ids.StylePresetId,
                ids.GenerationId,
                ids.VoiceProfileId,
                ids.TaskId,
                ids.AgentProfileId,
                ids.AgentTraceId,
                ids.ThemeTemplateId,
                ids.AuthoringSessionId,
                ids.AuthoringMessageId,
                ids.AuthoringProposalId,
            )
        },
    }


__all__ = ["Base"]
