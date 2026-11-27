"Persist one configurable template for each agent role."

from __future__ import annotations

import logging
from collections.abc import Mapping

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ValidationError
from pydantic import ValidationError as PydanticValidationError

from fireside.agents.defaults import default_template
from fireside.store.repos.settings import SqlSettingsRepository
from fireside_models.agents import ROLES, AgentRole, AgentTemplate, HarnessSettings, template_key

logger = logging.getLogger(__name__)

_EDITABLE = ("model", "system_prompt", "loop", "harness")


def _role(role: str) -> AgentRole:
    if role not in ROLES:
        raise ValidationError("Unknown agent role", {"role": role, "allowed": list(ROLES)})
    return role  # pyrefly: ignore[bad-return] - membership in AgentRole was validated above


def _harness_patch(v: object) -> dict[str, object]:
    "Apply only the explicitly supplied harness settings."
    if isinstance(v, HarnessSettings):
        return v.model_dump(exclude_unset=True)
    if v is None:
        return {}
    if isinstance(v, Mapping):
        return {str(k): val for k, val in v.items()}
    raise ValidationError("Invalid harness settings", {"harness": repr(v)})


class AgentTemplateService(BaseService):
    "Read and update role templates."

    settings: SqlSettingsRepository
    clock: Clock

    async def get_template(self, role: str) -> AgentTemplate:
        "Return the saved template or the role default."
        r = _role(role)
        return await self.settings.get_model(template_key(r), AgentTemplate) or default_template(r)

    async def list_templates(self) -> list[AgentTemplate]:
        return [await self.get_template(role) for role in ROLES]

    async def update_template(self, role: str, **fields: object) -> AgentTemplate:
        "Merge explicitly provided settings and increment the version."
        unknown = sorted(set(fields) - set(_EDITABLE))
        if unknown:
            raise ValidationError(
                "These fields cannot be set on a role template", {"fields": unknown, "allowed": list(_EDITABLE)}
            )
        current = await self.get_template(role)
        data = current.model_dump()
        for k, v in fields.items():
            if k == "harness":
                data["harness"] = {**current.harness.model_dump(), **_harness_patch(v)}
            elif k in ("model", "loop"):
                data[k] = (str(v).strip() or None) if v is not None else None
            else:
                data[k] = v
        data.update(version=current.version + 1, updated_at=self.clock.now())
        try:
            template = AgentTemplate.model_validate(data)
        except PydanticValidationError as exc:
            raise ValidationError(
                "Invalid role template", {"errors": exc.errors(include_url=False, include_input=False)}
            ) from exc
        await self.settings.put_model(template.settings_key, template)
        logger.info(
            "agent template saved role=%s version=%d model=%s harness=%s",
            template.role,
            template.version,
            template.model,
            template.harness.model_dump(),
        )
        return template

    async def reset_template(self, role: str) -> AgentTemplate:
        r = _role(role)
        await self.settings.delete(template_key(r))
        logger.info("agent template reset role=%s", r)
        return default_template(r)


class RepoTemplateSource(BaseService):
    "Read the current template whenever the host creates an instance."

    settings: SqlSettingsRepository

    async def get(self, role: str) -> AgentTemplate | None:
        return await self.settings.get_model(template_key(role), AgentTemplate)


__all__ = ["AgentTemplateService", "RepoTemplateSource"]
