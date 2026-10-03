"""world 的用例（Service）。import 本包即在 IoC 登记表里登记全部 Service（组合根靠它解析字符串注解）。"""

from fireside_world.application.entities import EntityService, NameTable
from fireside_world.application.facts import FactService
from fireside_world.application.queries import FactDetail, FactWithStatus, WorldQueryService
from fireside_world.application.worlds import WorldService

__all__ = [
    "EntityService",
    "FactDetail",
    "FactService",
    "FactWithStatus",
    "NameTable",
    "WorldQueryService",
    "WorldService",
]
