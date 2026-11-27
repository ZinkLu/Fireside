"""Base operations for asynchronous SQL repositories."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, Generic, TypeVar, TypeVarTuple, cast, overload

from sqlalchemy import Executable, Result, delete, insert, select
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.selectable import TypedReturnsRows

from fireside.store.orm.base import Base
from fireside.store.orm.errors import translate_db_error
from fireside.store.orm.session import get_clock, get_current_session

logger = logging.getLogger(__name__)

E = TypeVar("E", bound=Base)
# AsyncSession.execute accepts one binding set or a sequence of sets.
type _Params = Mapping[str, object] | Sequence[Mapping[str, object]] | None
Ts = TypeVarTuple("Ts")


class BaseRepository:
    """Run statements in the current task's session."""

    @property
    def _session(self) -> AsyncSession:
        return get_current_session()

    @overload
    async def _execute(self, stmt: TypedReturnsRows[*Ts], params: _Params = None) -> Result[*Ts]: ...
    @overload
    async def _execute(self, stmt: Executable, params: _Params = None) -> Result[*tuple[Any, ...]]: ...
    async def _execute(self, stmt: Executable, params: _Params = None) -> Result[*tuple[Any, ...]]:
        try:
            return await self._session.execute(stmt, params)
        except SQLAlchemyError as exc:
            raise translate_db_error(exc) from exc

    async def _flush(self) -> None:
        try:
            await self._session.flush()
        except SQLAlchemyError as exc:
            raise translate_db_error(exc) from exc

    @staticmethod
    def _columns(entity_cls: type[Base], **attrs: object) -> dict[str, object]:
        """Select the required columns for this query."""
        mapper = sa_inspect(entity_cls)
        out: dict[str, object] = {}
        for key, value in attrs.items():
            prop = mapper.column_attrs[key]
            out[prop.columns[0].name] = value
        return out

    @staticmethod
    def _now_iso() -> str:
        from fireside.store.orm.types import to_iso

        return to_iso(get_clock().now())


class MetaRepository(type):
    """Common operations for mapped entities."""

    def __new__(mcs, name: str, bases: tuple[type, ...], dct: dict[str, Any]) -> MetaRepository:
        if name in {"BaseEntityRepository"} or dct.get("__abstract__"):
            return super().__new__(mcs, name, bases, dct)
        orig_bases = dct.get("__orig_bases__") or ()
        found = [
            arg
            for b in orig_bases
            for arg in getattr(b, "__args__", ())
            if isinstance(arg, type) and issubclass(arg, Base)
        ]
        if not found:
            inherited = next(
                (getattr(b, "entity_class", None) for b in bases if getattr(b, "entity_class", None)), None
            )
            if inherited is None:
                raise AttributeError(
                    f"class {name} must declare its entity: class {name}(BaseEntityRepository[YourEntity])"
                )
            found = [inherited]
        if len(found) > 1:
            raise AttributeError(f"class {name} can only declare one entity")
        dct["entity_class"] = found[0]
        return super().__new__(mcs, name, bases, dct)


class BaseEntityRepository(BaseRepository, Generic[E], metaclass=MetaRepository):
    entity_class: ClassVar[type[Base]]

    @property
    def _entity(self) -> type[E]:
        """Read a mapped entity by primary key."""
        return cast("type[E]", self.entity_class)

    async def _get_entity(self, entity_id: str) -> E | None:
        return await self._session.get(self._entity, entity_id)

    async def _get_entities(self, ids: Sequence[str]) -> list[E]:
        if not ids:
            return []
        pk = self.entity_class.__mapper__.primary_key[0]
        result = await self._execute(select(self._entity).where(pk.in_(list(dict.fromkeys(ids)))))
        return list(result.scalars().all())

    async def _add_entity(self, entity: E) -> E:
        """Insert a mapped entity into the current transaction."""
        mapper = sa_inspect(type(entity))
        values = {
            attr.columns[0].name: getattr(entity, attr.key)
            for attr in mapper.column_attrs
            if not any(col.computed is not None for col in attr.columns)
        }
        await self._execute(insert(type(entity)).values(values))
        return entity

    async def _delete_by_id(self, entity_id: str) -> int:
        pk = self.entity_class.__mapper__.primary_key[0]
        result = await self._execute(delete(self.entity_class).where(pk == entity_id))
        return int(getattr(result, "rowcount", 0) or 0)


__all__ = ["BaseEntityRepository", "BaseRepository", "MetaRepository"]
