"""fireside-media：素材库：图片 / 音频资产、绑定槽位、画风、生成作业、描述组装。

素材是附件，不是叙事资产（INV-4）；可见性按绑定的知晓范围裁决，与 fact 同一谓词（INV-1）。

全异步：用例是 IoC 容器装配的 Service（``fireside_media.application``），不开 / 不提交事务
（``GenerationService.run_generation`` 例外：后台步骤，自己用注入的 ``TransactionScope`` 开短事务，模型调用在事务外）。
Pillow / BlobStore 的阻塞 IO 一律 ``asyncio.to_thread``。
"""

from fireside_media.application import (
    AUTHOR_VIEW,
    BindResult,
    ContentHandle,
    GcReport,
    GenerationService,
    IntegrityCheck,
    MediaAssetService,
    MediaBindingService,
    MediaCommonService,
    MediaComposeService,
    MediaGcService,
    MediaRestoreService,
    MediaView,
    PolishedPrompt,
    StylePresetService,
    UploadResult,
    VoiceEnqueueResult,
    VoiceLineService,
    VoiceLineView,
    VoiceProfileService,
    VoiceQuote,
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
from fireside_media.domain.voice import ScriptLine, VoiceLine, VoiceProfile, VoiceSettings, line_text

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
    "GenerationService",
    "IntegrityCheck",
    "MediaAsset",
    "MediaAssetService",
    "MediaBinding",
    "MediaBindingService",
    "MediaCommonService",
    "MediaComposeService",
    "MediaConfig",
    "MediaGcService",
    "MediaPolicy",
    "MediaProvenance",
    "MediaRepos",
    "MediaRestoreService",
    "MediaView",
    "PolishedPrompt",
    "PromptComposer",
    "PromptDraft",
    "PromptSnapshot",
    "PromptSources",
    "References",
    "ResolvedSlot",
    "SceneContext",
    "ScriptLine",
    "SlotRule",
    "SlotView",
    "StylePreset",
    "StylePresetService",
    "Target",
    "UploadResult",
    "VoiceEnqueueResult",
    "VoiceLine",
    "VoiceLineService",
    "VoiceLineView",
    "VoiceProfile",
    "VoiceProfileService",
    "VoiceQuote",
    "VoiceSettings",
    "asset_to_dict",
    "line_text",
    "resolve_slot",
    "sniff_mime",
    "visible_asset_ids",
]
