"""fireside-media 用例（Service）。import 本包即在 IoC 登记表里登记全部 Service（组合根靠它解析字符串注解）。

写用例由调用方放进 ``transaction_scope``；``GenerationService.run_generation`` 例外（后台步骤，自管短事务）。
"""

from fireside_media.application.assets import ContentHandle, MediaAssetService, UploadResult
from fireside_media.application.bindings import BindResult, MediaBindingService
from fireside_media.application.common import AUTHOR_VIEW, MediaCommonService, MediaView
from fireside_media.application.compose import MediaComposeService, PolishedPrompt
from fireside_media.application.gc import GcReport, IntegrityCheck, MediaGcService
from fireside_media.application.generate import GenerationService
from fireside_media.application.restore import MediaRestoreService
from fireside_media.application.style import StylePresetService
from fireside_media.application.voice import (
    VoiceEnqueueResult,
    VoiceLineService,
    VoiceLineView,
    VoiceProfileService,
    VoiceQuote,
)

__all__ = [
    "AUTHOR_VIEW",
    "BindResult",
    "ContentHandle",
    "GcReport",
    "GenerationService",
    "IntegrityCheck",
    "MediaAssetService",
    "MediaBindingService",
    "MediaCommonService",
    "MediaComposeService",
    "MediaGcService",
    "MediaRestoreService",
    "MediaView",
    "PolishedPrompt",
    "StylePresetService",
    "UploadResult",
    "VoiceEnqueueResult",
    "VoiceLineService",
    "VoiceLineView",
    "VoiceProfileService",
    "VoiceQuote",
]
