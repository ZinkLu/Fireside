"""Deterministic authoring responses for offline tests."""

from __future__ import annotations

import logging
from collections.abc import Sequence

from fireside_llm import Message, Purpose
from fireside_llm.testing import TestProviderControl
from pydantic import ValidationError

from fireside_authoring.domain.model import AuthoringOutput, DraftOperation, GenerationRequest

logger = logging.getLogger(__name__)

_NOTICE = " This is an offline test response."
_NAMES = ("The Ranger", "Border Post", "Star Chart Fragment", "Council of Archivists", "The Pact")


def install() -> None:
    """Register independent chat and generation responders."""
    for purpose in (Purpose.authoring_chat, Purpose.authoring_generate):
        TestProviderControl.register_responder(purpose, respond)


def _request(messages: Sequence[Message]) -> GenerationRequest | None:
    for message in reversed(messages):
        if message.role != "user":
            continue
        try:
            return GenerationRequest.model_validate_json(message.content)
        except ValidationError:
            continue
    return None


def _name(request: GenerationRequest, seed: int) -> str:
    taken = {source.label for source in request.sources}
    fresh = [name for name in _NAMES if name not in taken]
    if not fresh:
        return f"{_NAMES[seed % len(_NAMES)]} {seed % 100}"
    return fresh[seed % len(fresh)]


def respond(messages: Sequence[Message], seed: int) -> str:
    request = _request(messages)
    if request is None:
        logger.warning("offline authoring responder found no generation request")
        return AuthoringOutput(answer="No authoring request found." + _NOTICE).model_dump_json()
    citations = tuple(source.id for source in request.sources[:4])
    if request.mode == "ask":
        names = ", ".join(source.label for source in request.sources[:4]) or "no sources"
        output = AuthoringOutput(answer=f"Workspace sources: {names}." + _NOTICE, citation_ids=citations)
    elif request.target.module_id is not None and request.target.entity_id is None:
        output = AuthoringOutput(
            answer=f"Review the proposed opening for {request.target.name}." + _NOTICE,
            operations=(
                DraftOperation(
                    action="create_entity",
                    name="First Meeting"
                    if all(source.label != "First Meeting" for source in request.sources)
                    else _name(request, seed),
                    doc_type="text",
                    body_markdown="A disputed report brings the party together. Each witness has a different account.",
                ),
            ),
            citation_ids=citations,
        )
    elif request.target.entity_id is not None:
        source = next((item for item in request.sources if item.id == request.target.entity_id), None)
        body = source.excerpt.partition("Body:\n")[2] if source else ""
        output = AuthoringOutput(
            answer=f"Review the proposed addition to {source.label if source else request.target.name}." + _NOTICE,
            operations=(
                DraftOperation(
                    action="update_entity",
                    entity_id=request.target.entity_id,
                    body_markdown=f"{body}\n\nLocal residents remember the incident.".strip(),
                ),
            ),
            citation_ids=citations,
        )
    else:
        name = _name(request, seed)
        output = AuthoringOutput(
            answer=f"Review the proposed document {name}." + _NOTICE,
            operations=(
                DraftOperation(
                    action="create_entity",
                    name=name,
                    doc_type="character",
                    body_markdown=f"{name} has traveled this region for years in search of a missing clue.",
                ),
            ),
            citation_ids=citations,
        )
    logger.debug("offline authoring response mode=%s operations=%d", request.mode, len(output.operations))
    return output.model_dump_json(exclude_none=True)
