"""Deterministic authoring responses for offline tests."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from typing import Literal

from fireside_kernel.ids import EntityId
from fireside_llm import Message, Purpose
from fireside_llm.testing import TestProviderControl
from pydantic import BaseModel, TypeAdapter, ValidationError

from fireside_authoring.application.tools import CONTINUED
from fireside_authoring.domain.model import AuthoringMode, AuthoringOutput, Citation, DraftOperation, GenerationRequest

logger = logging.getLogger(__name__)

_NOTICE = " This is an offline test response."
_NAMES = ("The Ranger", "Border Post", "Star Chart Fragment", "Council of Archivists", "The Pact")


class _Workspace(BaseModel):
    id: str
    kind: Literal["module", "world"]
    name: str
    description: str


class _Target(BaseModel):
    id: EntityId
    name: str
    body_chars: int


class _Brief(BaseModel):
    mode: AuthoringMode
    prompt: str
    workspace: _Workspace
    target: _Target | None = None
    web_results: tuple[Citation, ...] = ()


_REQUEST = TypeAdapter(GenerationRequest | _Brief)


def install() -> None:
    """Register independent chat and generation responders."""
    for purpose in (Purpose.authoring_chat, Purpose.authoring_generate):
        TestProviderControl.register_responder(purpose, respond)


def _draft(
    mode: AuthoringMode,
    workspace: str,
    module: bool,
    name: str,
    sources: tuple[Citation, ...],
    target: EntityId | None = None,
    body: str = "",
) -> str:
    citations = tuple(source.id for source in sources[:4])
    if mode == "ask":
        names = ", ".join(source.label for source in sources[:4]) or "no sources"
        output = AuthoringOutput(answer=f"Workspace sources: {names}." + _NOTICE, citation_ids=citations)
    elif target is not None:
        output = AuthoringOutput(
            answer=f"Review the proposed addition to {name}." + _NOTICE,
            operations=(
                DraftOperation(
                    action="update_entity",
                    entity_id=target,
                    body_markdown=(body + "\n\n" if body else "") + "Local residents remember the incident.",
                ),
            ),
            citation_ids=citations,
        )
    else:
        answer = f"Review the proposed opening for {workspace}." if module else f"Review the proposed document {name}."
        output = AuthoringOutput(
            answer=answer + _NOTICE,
            operations=(
                DraftOperation(
                    action="create_entity",
                    name=name,
                    doc_type="text" if module else "character",
                    body_markdown="A disputed report brings the party together. Each witness has a different account."
                    if module
                    else f"{name} has traveled this region for years in search of a missing clue.",
                ),
            ),
            citation_ids=citations,
        )
    return output.model_dump_json(exclude_none=True)


def _name(taken: set[str], seed: int) -> str:
    fresh = [name for name in _NAMES if name not in taken]
    return fresh[seed % len(fresh)] if fresh else f"{_NAMES[seed % len(_NAMES)]} {seed % 100}"


def _call(tool: str, **arguments: object) -> str:
    return json.dumps({"tool_name": tool, "arguments": arguments})


def _read_target(brief: _Brief, target: _Target, returns: Sequence[str], sources: tuple[Citation, ...]) -> str:
    pages = [text.removeprefix("[read_document] ") for text in returns if text.startswith("[read_document] ")]
    if not pages:
        return _call("read_document", doc=target.id)
    footer = pages[-1].rsplit("\n", 1)[-1]
    cursor = re.fullmatch(r"Continue at start_line=(\d+) start_column=(\d+)", footer)
    if brief.mode == "edit" and cursor:
        return _call("read_document", doc=target.id, start_line=int(cursor[1]), start_column=int(cursor[2]))
    lines: dict[int, str] = {}
    for page in pages:
        rows = page.split("\n")
        for row in rows[:-1]:
            number, tab, text = row.partition("\t")
            if tab and number.isdecimal():
                if row == rows[-2] and not rows[-1].endswith("start_column=0") and rows[-1].startswith("Continue"):
                    text = text.removesuffix(CONTINUED)
                lines[int(number)] = lines.get(int(number), "") + text
    body = "\n".join(lines.values())
    if brief.mode == "edit" and (footer != "End of document" or len(body) != target.body_chars):
        return AuthoringOutput(answer="The original could not be read completely." + _NOTICE).model_dump_json()
    if body:
        sources = (*sources, Citation(id=target.id, kind="entity", label=target.name, excerpt=body[:200]))
    return _draft(
        brief.mode, brief.workspace.name, brief.workspace.kind == "module", target.name, sources, target.id, body
    )


def _ask_workspace(brief: _Brief, returns: Sequence[str], sources: tuple[Citation, ...]) -> str:
    results = [text for text in returns if text.startswith("[search_text] ")]
    if not results:
        return _call("search_text", query=brief.prompt[:200])
    if results[-1].startswith("[search_text] {"):
        for item in json.loads(results[-1].removeprefix("[search_text] "))["items"][:3]:
            if item["snippets"]:
                sources = (
                    *sources,
                    Citation(
                        id=item["id"],
                        kind="entity",
                        label=item.get("name", item["id"]),
                        excerpt=item["snippets"][0]["text"],
                    ),
                )
    return _draft(brief.mode, brief.workspace.name, brief.workspace.kind == "module", "", sources)


def _progressive(brief: _Brief, messages: Sequence[Message], seed: int) -> str:
    w = brief.workspace
    sources = (Citation(id=w.id, label=w.name, kind=w.kind, excerpt=w.description), *brief.web_results)
    returns = [m.content for m in messages if m.role == "user"]
    if brief.target is not None:
        return _read_target(brief, brief.target, returns, sources)
    module = w.kind == "module"
    if brief.mode == "ask":
        return _ask_workspace(brief, returns, sources)
    # Query the actual catalog to avoid creating an existing name. Metadata stays out of the citations.
    taken: set[str] = set()
    checked: set[str] = set()
    for message in messages:
        if message.content.startswith("[call find_documents] "):
            checked.add(json.loads(message.content.removeprefix("[call find_documents] "))["query"])
        elif message.content.startswith("[find_documents] {"):
            result = json.loads(message.content.removeprefix("[find_documents] "))
            taken.update(item["name"] for item in result["items"] if "name" in item)
    available = sorted(checked - taken)
    if available:
        name = available[0]
    elif module and "First Meeting" not in taken:
        name = "First Meeting"
    else:
        name = _name(taken, seed)
    if name not in checked:
        return _call("find_documents", query=name)
    return _draft(brief.mode, w.name, module, name, sources)


def respond(messages: Sequence[Message], seed: int) -> str:
    for index in reversed(range(len(messages))):
        message = messages[index]
        if message.role != "user":
            continue
        try:
            request = _REQUEST.validate_json(message.content)
        except ValidationError:
            continue
        if isinstance(request, _Brief):
            return _progressive(request, messages[index + 1 :], seed)
        target = request.target
        taken = {s.label for s in request.sources}
        name = "First Meeting" if target.module_id and "First Meeting" not in taken else _name(taken, seed)
        source = next((s for s in request.sources if s.id == target.entity_id), None)
        return _draft(
            request.mode,
            target.name,
            target.module_id is not None,
            (source.label if source else target.name) if target.entity_id else name,
            request.sources,
            target.entity_id,
            source.excerpt.partition("Body:\n")[2] if source else "",
        )
    logger.warning("offline authoring responder found no generation request")
    return AuthoringOutput(answer="No authoring request found." + _NOTICE).model_dump_json()
