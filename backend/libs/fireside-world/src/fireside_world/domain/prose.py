from fireside_world.domain.model import Entity


def own_knowledge(entity: Entity) -> str:
    return entity.body_markdown if entity.doc_type == "character" else ""
