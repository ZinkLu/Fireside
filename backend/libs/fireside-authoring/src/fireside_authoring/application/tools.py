"""Read-only tools scoped to the authoring workspace."""

from dataclasses import dataclass, field

from fireside_agents.loop import LoopTool
from fireside_agents.tools import TurnDeps, check_tool_names, define_tool
from fireside_kernel.errors import ValidationError
from pydantic import TypeAdapter

from fireside_authoring.domain.model import Citation

PAGE_CHARS = 12000


@dataclass(kw_only=True)
class AuthoringTools:
    sources: tuple[Citation, ...]
    seen: list[Citation] = field(default_factory=list)

    def page(self, source: Citation, offset: int) -> str:
        if offset < 0:
            raise ValidationError("Offset must be nonnegative")
        excerpt = source.excerpt[offset : offset + PAGE_CHARS]
        citation = source.model_copy(update={"excerpt": excerpt})
        self.seen.append(citation)
        end = offset + len(excerpt)
        more = f"\nContinue at offset={end}." if end < len(source.excerpt) else "\nEnd of document."
        return citation.model_dump_json() + more

    async def search_wiki(self, deps: TurnDeps, query: str = "", offset: int = 0) -> str:
        """Find documents by name, aliases or body. An empty query lists all documents. Offset counts results."""
        if offset < 0:
            raise ValidationError("Offset must be nonnegative")
        needle = query.strip().casefold()
        matches = [c for c in self.sources if needle in (c.label + c.excerpt).casefold()]
        page = tuple(c.model_copy(update={"excerpt": c.excerpt[:600]}) for c in matches[offset : offset + 20])
        self.seen.extend(page)
        more = (
            f"\nTotal matches: {len(matches)}. Next offset={offset + 20}."
            if offset + 20 < len(matches)
            else "\nEnd of list."
        )
        return TypeAdapter(tuple[Citation, ...]).dump_json(page).decode() + more

    async def read_wiki(self, deps: TurnDeps, id: str, offset: int = 0) -> str:
        """Read a document by its search result ID. Offset counts characters."""
        source = next((c for c in self.sources if c.id == id), None)
        if source is None:
            raise ValidationError("This source is outside the workspace")
        return self.page(source, offset)

    def library(self) -> tuple[LoopTool, ...]:
        return (
            define_tool(self.search_wiki, status="Finding documents"),
            define_tool(self.read_wiki, status="Reading document"),
        )


# Canonical tool names are validated at import.
TOOL_NAMES: tuple[str, ...] = check_tool_names(
    fn.__name__ for fn in (AuthoringTools.search_wiki, AuthoringTools.read_wiki)
)
