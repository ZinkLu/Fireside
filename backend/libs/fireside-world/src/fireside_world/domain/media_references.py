"""Reference checks performed in the same transaction as container deletion."""

from typing import Protocol

from fireside_kernel.ids import WorldId


class ContainerMediaReferences(Protocol):
    async def check_container_deletion(self, world_id: WorldId) -> None: ...
