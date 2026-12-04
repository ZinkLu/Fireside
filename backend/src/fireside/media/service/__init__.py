"""Media asset services. Importing this package registers them with the container."""

from fireside.media.service.assets import MediaAssetService
from fireside.media.service.avatars import MediaAvatarFiles
from fireside.media.service.gc import MediaGcService
from fireside.media.service.images import MediaImageService

__all__ = ["MediaAssetService", "MediaAvatarFiles", "MediaGcService", "MediaImageService"]
