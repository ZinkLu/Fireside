"""Apply validated workspace settings and synchronize the owner's public profile."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fireside_ioc import BaseService
from fireside_kernel.errors import ValidationError
from pydantic import BaseModel
from pydantic import ValidationError as ModelValidationError

from fireside_access.config import PreferencesConfig
from fireside_access.domain.ports import WorkspaceSettingsRepository

if TYPE_CHECKING:
    from fireside_access.application.resolve_view import ViewResolverService


class WorkspaceSettingsService(BaseService):
    settings: WorkspaceSettingsRepository
    views: ViewResolverService

    async def save(self, key: str, setting: BaseModel) -> None:
        await self.settings.put_model(key, setting)

    async def preferences(self, defaults: PreferencesConfig) -> PreferencesConfig:
        stored = await self.settings.get("preferences", {}) or {}
        return PreferencesConfig.model_validate({**defaults.model_dump(), **stored})

    async def update_preferences(self, defaults: PreferencesConfig, changes: dict[str, Any]) -> PreferencesConfig:
        current = await self.preferences(defaults)
        try:
            preferences = PreferencesConfig.model_validate({**current.model_dump(), **changes})
        except ModelValidationError as exc:
            raise ValidationError("Invalid preferences", {"reason": str(exc)}) from exc
        await self.save("preferences", preferences)
        if changes.get("display_name") or "avatar_ref" in changes:
            await self.views.update_owner_profile(preferences.display_name, preferences.avatar_ref)
        return preferences
