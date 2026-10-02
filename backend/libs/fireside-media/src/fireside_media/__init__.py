"""fireside-media：素材库：图片 / 音频资产、绑定槽位、画风、生成作业、描述组装。

素材是附件，不是叙事资产（INV-4）；可见性按绑定的知晓范围裁决，与 fact 同一谓词（INV-1）。

全异步：用例 ``async def f(repos, ...)``，不开 / 不提交事务（``run_generation`` 例外：后台步骤，自己用注入的
``TransactionScope`` 开短事务，模型调用在事务外）。Pillow / BlobStore 的阻塞 IO 一律 ``asyncio.to_thread``。
"""

from fireside_media.application.assets import (
    ContentHandle,
    UploadResult,
    archive_asset,
    get_asset,
    list_assets,
    open_content,
    purge_asset,
    references,
    update_asset_meta,
    upload_asset,
)
from fireside_media.application.bindings import (
    BindResult,
    bind,
    bindings_for,
    illustrations,
    patch_binding_knowledge,
    resolve_slots,
    unbind,
)
from fireside_media.application.common import AUTHOR_VIEW, MediaView, visible_assets
from fireside_media.application.compose import PolishedPrompt, compose_prompt
from fireside_media.application.gc import GcReport, IntegrityCheck, gc_blobs, integrity_check
from fireside_media.application.generate import (
    cancel_generation,
    create_generation,
    get_generation,
    list_generations,
    quote_generation,
    recover_interrupted,
    run_generation,
)
from fireside_media.application.restore import restore_imported_asset
from fireside_media.application.style import (
    create_style_preset,
    default_style,
    delete_style_preset,
    get_style_preset,
    list_style_presets,
    set_default_style,
    update_style_preset,
)
from fireside_media.config import MediaConfig
from fireside_media.domain.asset import MediaAsset, MediaProvenance, PromptSnapshot, References, asset_to_dict
from fireside_media.domain.binding import SLOT_RULES, MediaBinding, SlotRule, Target
from fireside_media.domain.generation import BindTo, GenerationJob, GenPrompt, PromptDraft, PromptSources
from fireside_media.domain.policy import MediaPolicy, sniff_mime
from fireside_media.domain.ports import MediaRepos
from fireside_media.domain.prompt import ComposeSource, PromptComposer, SceneContext
from fireside_media.domain.style import StylePreset
from fireside_media.domain.transfer import ExportAsset, ExportBinding, ExportProvenance
from fireside_media.domain.visibility import ResolvedSlot, SlotView, resolve_slot, visible_asset_ids

__all__ = [
    "AUTHOR_VIEW",
    "SLOT_RULES",
    "BindResult",
    "BindTo",
    "ComposeSource",
    "ContentHandle",
    "ExportAsset",
    "ExportBinding",
    "ExportProvenance",
    "GcReport",
    "GenPrompt",
    "GenerationJob",
    "IntegrityCheck",
    "MediaAsset",
    "MediaBinding",
    "MediaConfig",
    "MediaPolicy",
    "MediaProvenance",
    "MediaRepos",
    "MediaView",
    "PolishedPrompt",
    "PromptComposer",
    "PromptDraft",
    "PromptSnapshot",
    "PromptSources",
    "References",
    "ResolvedSlot",
    "SceneContext",
    "SlotRule",
    "SlotView",
    "StylePreset",
    "Target",
    "UploadResult",
    "archive_asset",
    "asset_to_dict",
    "bind",
    "bindings_for",
    "cancel_generation",
    "compose_prompt",
    "create_generation",
    "create_style_preset",
    "default_style",
    "delete_style_preset",
    "gc_blobs",
    "get_asset",
    "get_generation",
    "get_style_preset",
    "illustrations",
    "integrity_check",
    "list_assets",
    "list_generations",
    "list_style_presets",
    "open_content",
    "patch_binding_knowledge",
    "purge_asset",
    "quote_generation",
    "recover_interrupted",
    "references",
    "resolve_slot",
    "resolve_slots",
    "restore_imported_asset",
    "run_generation",
    "set_default_style",
    "sniff_mime",
    "unbind",
    "update_asset_meta",
    "update_style_preset",
    "upload_asset",
    "visible_asset_ids",
    "visible_assets",
]
