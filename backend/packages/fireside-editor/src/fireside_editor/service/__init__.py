"""In-process document collaboration and body services."""

from fireside_editor.service.collab import DocumentRooms
from fireside_editor.service.document_bodies import DocumentBodyService

__all__ = ["DocumentBodyService", "DocumentRooms"]
