"""Deterministic authoring responses for offline tests."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ValidationError

from fireside.llm.testing import TestProviderControl
from fireside.models.authoring import AuthoringAnswer, AuthoringMode, Citation
from fireside.models.ids import EntityId
from fireside.models.llm import Message, Purpose

logger = logging.getLogger(__name__)

_NOTICE = " This is an offline test response."
_NAMES = ("The Ranger", "Border Post", "Star Chart Fragment", "Council of Archivists", "The Pact")
_DRAFT_SENTENCE = "Local residents recall the incident."
_FINAL_SENTENCE = "Local residents remember the incident."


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


def install() -> None:
    """Register independent chat and generation responders."""
    for purpose in (Purpose.authoring_chat, Purpose.authoring_generate):
        TestProviderControl.register_responder(purpose, respond)


def _answer(text: str, sources: tuple[Citation, ...]) -> str:
    citations = tuple(source.id for source in sources[:4])
    return AuthoringAnswer(answer=text + _NOTICE, citation_ids=citations).model_dump_json()


def _name(taken: set[str], seed: int) -> str:
    fresh = [name for name in _NAMES if name not in taken]
    return fresh[seed % len(fresh)] if fresh else f"{_NAMES[seed % len(_NAMES)]} {seed % 100}"


def _call(tool: str, **arguments: object) -> str:
    return json.dumps({"tool_name": tool, "arguments": arguments})


def _progressive_target(brief: _Brief, target: _Target, returns: Sequence[str], sources: tuple[Citation, ...]) -> str:
    read_pages = [text.removeprefix("[read_document] ") for text in returns if text.startswith("[read_document] ")]
    if not read_pages:
        return _call("read_document", doc=target.id)
    if target.body_chars > 0:
        sources = (*sources, Citation(id=target.id, kind="entity", label=target.name, excerpt=""))
    if brief.mode == "ask":
        names = ", ".join(source.label for source in sources[:4]) or "no sources"
        return _answer(f"Workspace sources: {names}.", sources)
    inserted = any(text.startswith("[insert_text] ") for text in returns)
    if not inserted:
        return _call("insert_text", doc=target.id, text=_DRAFT_SENTENCE, position="end")
    edited = any(text.startswith("[edit_document] ") for text in returns)
    if not edited:
        return _call(
            "edit_document",
            doc=target.id,
            old_string=_DRAFT_SENTENCE,
            new_string=_FINAL_SENTENCE,
        )
    return _answer(f"Review the proposed addition to {target.name}.", sources)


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
    names = ", ".join(source.label for source in sources[:4]) or "no sources"
    return _answer(f"Workspace sources: {names}.", sources)


def _progressive_create(brief: _Brief, messages: Sequence[Message], returns: Sequence[str], seed: int) -> str:
    w = brief.workspace
    module = w.kind == "module"
    sources = (Citation(id=w.id, label=w.name, kind=w.kind, excerpt=w.description), *brief.web_results)
    created_name: str | None = None
    for message in messages:
        if message.content.startswith("[call create_document] "):
            created_name = json.loads(message.content.removeprefix("[call create_document] "))["name"]
    if created_name is not None and any(text.startswith("[create_document] ") for text in returns):
        answer = (
            f"Review the proposed opening for {w.name}." if module else f"Review the proposed document {created_name}."
        )
        return _answer(answer, sources)

    # Query the actual catalog to avoid creating an existing name. Metadata stays out of citations.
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
    content = (
        "A disputed report brings the party together. Each witness has a different account."
        if module
        else f"{name} has traveled this region for years in search of a missing clue."
    )
    return _call("create_document", name=name, doc_type="text" if module else "character", content=content)


def _progressive(brief: _Brief, messages: Sequence[Message], seed: int) -> str:
    w = brief.workspace
    sources = (Citation(id=w.id, label=w.name, kind=w.kind, excerpt=w.description), *brief.web_results)
    returns = [m.content for m in messages if m.role == "user"]
    if brief.target is not None:
        return _progressive_target(brief, brief.target, returns, sources)
    if brief.mode == "ask":
        return _ask_workspace(brief, returns, sources)
    return _progressive_create(brief, messages, returns, seed)


def respond(messages: Sequence[Message], seed: int) -> str:
    for index in reversed(range(len(messages))):
        message = messages[index]
        if message.role != "user":
            continue
        try:
            brief = _Brief.model_validate_json(message.content)
        except ValidationError:
            continue
        return _progressive(brief, messages[index + 1 :], seed)
    logger.warning("offline authoring responder found no authoring brief")
    return AuthoringAnswer(answer="No authoring request found." + _NOTICE).model_dump_json()
