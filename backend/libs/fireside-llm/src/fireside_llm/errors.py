"""提供方适配器内部使用的异常分类（02-llm.md §4.5），由网关翻译成 ``DomainError``。

``mediagen`` 复用同一套分类。
"""

from __future__ import annotations

from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_kernel.redaction import Redactor


class ProviderFailure(Exception):
    """适配器抛出的基类。``message`` 在构造时已脱敏。"""

    def __init__(self, provider: str, message: str = "", *, status: int | None = None) -> None:
        self.provider = provider
        self.status = status
        self.message = Redactor.redact(message or "")[:500]
        super().__init__(f"{provider}: {self.message}" if self.message else provider)


class ProviderTransient(ProviderFailure):
    """可重试：超时、连接错误、408/409/425/429/5xx。"""

    def __init__(
        self,
        provider: str,
        message: str = "",
        *,
        status: int | None = None,
        retry_after_s: float | None = None,
        kind: str = "http",  # http | timeout | unreachable
    ) -> None:
        super().__init__(provider, message, status=status)
        self.retry_after_s = retry_after_s
        self.kind = kind


class ProviderRejected(ProviderFailure):
    """不重试：400/401/403/404、内容策略拒绝。"""

    def __init__(self, provider: str, message: str = "", *, status: int | None = None, reason: str = "request") -> None:
        super().__init__(provider, message, status=status)
        self.reason = reason


class ProviderUnavailable(ProviderFailure):
    """无 key / 端点不可达。"""

    def __init__(self, provider: str, message: str = "", *, reason: str = "unreachable") -> None:
        super().__init__(provider, message)
        self.reason = reason


def to_domain_error(exc: ProviderFailure, *, model: str | None = None, **extra: object) -> ProviderError:
    """把适配器异常翻译成对外的 ``ProviderError``（details 已脱敏）。"""
    if isinstance(exc, ProviderUnavailable):
        return ProviderError(
            ErrorCode.E_PROVIDER_UNAVAILABLE,
            f"模型服务暂时不可用（{exc.provider}）",
            provider=exc.provider,
            model=model,
            reason=exc.reason,
            **extra,
        )
    if isinstance(exc, ProviderTransient):
        if exc.status is None:
            reason = "timeout" if exc.kind == "timeout" else "unreachable"
            return ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                f"模型服务暂时不可用（{exc.provider}）",
                provider=exc.provider,
                model=model,
                reason=reason,
                **extra,
            )
        return ProviderError(
            ErrorCode.E_PROVIDER_REJECTED,
            f"模型服务拒绝了请求（{exc.provider}，{exc.status}）",
            provider=exc.provider,
            model=model,
            status=exc.status,
            reason="rate_limited" if exc.status == 429 else "server_error",
            provider_message=exc.message,
            **extra,
        )
    reason = getattr(exc, "reason", "request")
    return ProviderError(
        ErrorCode.E_PROVIDER_REJECTED,
        "对方拒绝了这个请求" if reason == "content_policy" else f"模型服务拒绝了请求（{exc.provider}）",
        provider=exc.provider,
        model=model,
        status=exc.status,
        reason=reason,
        provider_message=exc.message,
        **extra,
    )
