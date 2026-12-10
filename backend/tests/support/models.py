"""Model catalog helpers for route tests."""


def tool_less_model(client, model_id: str = "plain:chat") -> str:
    """Register a known model without native tool calling, as an endpoint declared with `tools: false` lists one."""
    catalog = client.container.gateway.catalog
    catalog._specs[model_id] = catalog.require("test:default").model_copy(
        update={"id": model_id, "capabilities": frozenset()}
    )
    return model_id
