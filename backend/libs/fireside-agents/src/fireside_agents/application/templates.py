"""角色模板的用例（20-agents.md §6，D-057）：全局、每个角色一份，存在 settings 表里。

用例拿 ``repos`` 作第一个参数、不开 / 不提交事务（CONVENTIONS §3）。``RepoTemplateSource`` 是宿主用的只读端口。
"""

from __future__ import annotations

import logging
from typing import Any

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
from fireside_agents.ports import AgentsRepos

logger = logging.getLogger(__name__)

_EDITABLE = ("model", "key_act_model", "system_prompt", "tools", "harness")


def _role(role: str) -> AgentRole:
    if role not in ROLES:
        raise ValidationError("未知的 Agent 角色", {"role": role, "allowed": list(ROLES)})
    return role  # pyrefly: ignore[bad-return] - 上一行已校验是 AgentRole 的成员


async def get_template(repos: AgentsRepos, role: str) -> AgentTemplate:
    """有效模板：存过的，或内置缺省。"""
    r = _role(role)
    return await repos.settings.get_model(template_key(r), AgentTemplate) or default_template(r)


async def list_templates(repos: AgentsRepos) -> list[AgentTemplate]:
    return [await get_template(repos, role) for role in ROLES]


async def update_template(repos: AgentsRepos, role: str, **fields: Any) -> AgentTemplate:
    """部分更新一个角色的模板（version+1）。``harness`` 也是部分更新：只改传了的项。

    ``fields`` 来自 API 的部分更新体（键不定），因此保留 ``**fields: Any``；值由 ``AgentTemplate`` 校验。
    """
    unknown = sorted(set(fields) - set(_EDITABLE))
    if unknown:
        raise ValidationError("这些字段不能在角色模板里设置", {"fields": unknown, "allowed": list(_EDITABLE)})
    current = await get_template(repos, role)
    data = current.model_dump()
    for k, v in fields.items():
        if k == "harness":
            data["harness"] = {
                **current.harness.model_dump(),
                **(v.model_dump(exclude_unset=True) if isinstance(v, HarnessSettings) else dict(v or {})),
            }
        elif k in ("model", "key_act_model"):
            data[k] = (str(v).strip() or None) if v is not None else None
        else:
            data[k] = v
    data.update(version=current.version + 1, updated_at=repos.clock.now())
    try:
        template = validate_template(AgentTemplate.model_validate(data))
    except PydanticValidationError as exc:
        raise ValidationError("角色模板不合法", {"errors": exc.errors(include_url=False, include_input=False)}) from exc
    await repos.settings.put_model(template.settings_key, template)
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


async def reset_template(repos: AgentsRepos, role: str) -> AgentTemplate:
    r = _role(role)
    await repos.settings.delete(template_key(r))
    logger.info("agent template reset role=%s", r)
    return default_template(r)


class RepoTemplateSource:
    """``TemplateSource``：只读取模板（不开事务；宿主每次构造实例都读一次）。"""

    def __init__(self, repos: AgentsRepos) -> None:
        self._repos = repos

    async def get(self, role: str) -> AgentTemplate | None:
        return await self._repos.settings.get_model(template_key(role), AgentTemplate)


__all__ = ["RepoTemplateSource", "get_template", "list_templates", "reset_template", "update_template"]
