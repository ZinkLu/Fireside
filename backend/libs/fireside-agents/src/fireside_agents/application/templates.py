"""角色模板的用例（20-agents.md §6，D-057）：全局、每个角色一份，存在 settings 表里。

用例是 ``AgentTemplateService``，不开 / 不提交事务（CONVENTIONS §3）。``RepoTemplateSource`` 是宿主用的只读端口。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ValidationError
from pydantic import ValidationError as PydanticValidationError

from fireside_agents.model import (
    ROLES,
    AgentRole,
    AgentTemplate,
    HarnessSettings,
    default_template,
    template_key,
    validate_template,
)
from fireside_agents.ports import TemplateSettings

logger = logging.getLogger(__name__)

_EDITABLE = ("model", "key_act_model", "system_prompt", "tools", "loop", "harness")


def _role(role: str) -> AgentRole:
    if role not in ROLES:
        raise ValidationError("未知的 Agent 角色", {"role": role, "allowed": list(ROLES)})
    return role  # pyrefly: ignore[bad-return] - 上一行已校验是 AgentRole 的成员


def _harness_patch(v: object) -> dict[str, object]:
    """``harness`` 的部分更新：``HarnessSettings`` 只取显式设置的项；映射原样；空 = 不改。"""
    if isinstance(v, HarnessSettings):
        return v.model_dump(exclude_unset=True)
    if v is None:
        return {}
    if isinstance(v, Mapping):
        return {str(k): val for k, val in v.items()}
    raise ValidationError("harness 设置格式不对", {"harness": repr(v)})


class AgentTemplateService(BaseService):
    """角色模板的用例。"""

    settings: TemplateSettings
    clock: Clock

    async def get_template(self, role: str) -> AgentTemplate:
        """有效模板：存过的，或内置缺省。"""
        r = _role(role)
        return await self.settings.get_model(template_key(r), AgentTemplate) or default_template(r)

    async def list_templates(self) -> list[AgentTemplate]:
        return [await self.get_template(role) for role in ROLES]

    async def update_template(self, role: str, **fields: object) -> AgentTemplate:
        """部分更新一个角色的模板（version+1）。``harness`` 也是部分更新：只改传了的项。

        ``fields`` 来自 API 的部分更新体（键不定）；值由 ``AgentTemplate`` 校验。
        """
        unknown = sorted(set(fields) - set(_EDITABLE))
        if unknown:
            raise ValidationError("这些字段不能在角色模板里设置", {"fields": unknown, "allowed": list(_EDITABLE)})
        current = await self.get_template(role)
        data = current.model_dump()
        for k, v in fields.items():
            if k == "harness":
                data["harness"] = {**current.harness.model_dump(), **_harness_patch(v)}
            elif k in ("model", "key_act_model", "loop"):
                data[k] = (str(v).strip() or None) if v is not None else None
            else:
                data[k] = v
        data.update(version=current.version + 1, updated_at=self.clock.now())
        try:
            template = validate_template(AgentTemplate.model_validate(data))
        except PydanticValidationError as exc:
            raise ValidationError(
                "角色模板不合法", {"errors": exc.errors(include_url=False, include_input=False)}
            ) from exc
        await self.settings.put_model(template.settings_key, template)
        logger.info(
            "agent template saved role=%s version=%d model=%s key_act_model=%s tools=%s harness=%s",
            template.role,
            template.version,
            template.model,
            template.key_act_model,
            list(template.tools),
            template.harness.model_dump(),
        )
        return template

    async def reset_template(self, role: str) -> AgentTemplate:
        r = _role(role)
        await self.settings.delete(template_key(r))
        logger.info("agent template reset role=%s", r)
        return default_template(r)


class RepoTemplateSource(BaseService):
    """``TemplateSource``：只读取模板（不开事务；宿主每次构造实例都读一次）。"""

    settings: TemplateSettings

    async def get(self, role: str) -> AgentTemplate | None:
        return await self.settings.get_model(template_key(role), AgentTemplate)


__all__ = ["AgentTemplateService", "RepoTemplateSource"]
