"""异步 HTTP 小工具：``httpx.AsyncClient`` 构造与异常翻译（分类沿用 ``fireside_llm.http``）。

生成适配器全部走异步客户端：生成 / 轮询 / 下载可能持续几十秒到几分钟，不能占住事件循环或线程池。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

import httpx
from fireside_llm.errors import ProviderTransient, ProviderUnavailable

logger = logging.getLogger(__name__)

T = TypeVar("T")


async def aguarded(provider: str, fn: Callable[[], Awaitable[T]]) -> T:
    """执行一次异步 HTTP 交互，把 httpx 异常翻译成提供方异常分类（与 ``fireside_llm.http.guarded`` 一致）。"""
    try:
        return await fn()
    except httpx.TimeoutException as exc:
        logger.warning("media provider %s timed out: %s", provider, type(exc).__name__)
        raise ProviderTransient(provider, "timeout", kind="timeout") from exc
    except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError) as exc:
        logger.warning("media provider %s unreachable: %s", provider, type(exc).__name__)
        raise ProviderTransient(provider, "unreachable", kind="unreachable") from exc
    except httpx.HTTPError as exc:  # 其它传输错误
        logger.warning("media provider %s http error: %s", provider, type(exc).__name__)
        raise ProviderUnavailable(provider, str(exc), reason="unreachable") from exc


def make_async_client(
    base_url: str, *, timeout_s: float, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=base_url, timeout=timeout_s, transport=transport)


__all__ = ["aguarded", "make_async_client"]
