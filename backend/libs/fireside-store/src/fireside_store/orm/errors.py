"""数据库异常 → ``DomainError``（14-store.md §4.4：触发器以 ``ERR:<CODE>:<table>`` 报错）。"""

from __future__ import annotations

import logging
import re

from fireside_kernel.errors import DomainError, ErrorCode
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

logger = logging.getLogger(__name__)

_ERR_RE = re.compile(r"ERR:(E_[A-Z_]+):(\w+)")

#: UNIQUE 冲突的列 → 对外错误。按出现顺序匹配（更具体的放前面）。
UNIQUE_MAP: tuple[tuple[str, ErrorCode, str], ...] = (
    ("acts.branch_id", ErrorCode.E_DRAFT_EXISTS, "这条平行线已经有一幕草稿"),
    ("branches.draft_act_id", ErrorCode.E_DRAFT_EXISTS, "这条平行线已经有一幕草稿"),
    ("runs.branch_id", ErrorCode.E_RUN_ACTIVE, "这条平行线正在推演"),
    ("seats.channel_id, seats.entity_id", ErrorCode.E_VALIDATION, "同一个角色只能有一个席位"),
    ("seats.channel_id", ErrorCode.E_INTERNAL, "驱动席重复"),
    ("events.act_id, events.seq", ErrorCode.E_INTERNAL, "幕内序号冲突"),
)

_TRIGGER_TEXT: dict[ErrorCode, str] = {
    ErrorCode.E_ACT_NOT_DRAFT: "这一幕已经定稿，不能再改",
    ErrorCode.E_IMMUTABLE: "这条记录一经写下就不可改写",
    ErrorCode.E_TIP_MOVED: "这一幕所在的平行线已经往前走了",
}


def translate_db_error(exc: BaseException) -> DomainError:
    """把 SQLAlchemy / sqlite 异常翻译成对外错误；原始消息放进 details（不含参数值）。"""
    raw = exc.orig if isinstance(exc, DBAPIError) and exc.orig is not None else exc
    msg = str(raw)
    m = _ERR_RE.search(msg)
    if m:
        code = ErrorCode(m.group(1))
        return DomainError(code, _TRIGGER_TEXT.get(code, msg), {"table": m.group(2)})
    if "UNIQUE constraint failed" in msg:
        for needle, code, text in UNIQUE_MAP:
            if needle in msg:
                return DomainError(code, text, {"constraint": msg})
        return DomainError(ErrorCode.E_VALIDATION, "重复的记录", {"constraint": msg})
    if "FOREIGN KEY constraint failed" in msg:
        return DomainError(ErrorCode.E_VALIDATION, "引用的对象不存在", {"constraint": msg})
    if "CHECK constraint failed" in msg or "NOT NULL constraint failed" in msg:
        return DomainError(ErrorCode.E_VALIDATION, "数据不合法", {"constraint": msg})
    if "database is locked" in msg:
        return DomainError(ErrorCode.E_INTERNAL, "数据库忙", {"reason": "locked"})
    if "readonly" in msg or "attempt to write" in msg:
        return DomainError(ErrorCode.E_INTERNAL, "只读事务中不能写入", {"reason": "readonly"})
    return DomainError(ErrorCode.E_INTERNAL, "数据库错误", {"sqlite": msg})


def is_db_error(exc: BaseException) -> bool:
    return isinstance(exc, SQLAlchemyError)


__all__ = ["UNIQUE_MAP", "is_db_error", "translate_db_error"]
