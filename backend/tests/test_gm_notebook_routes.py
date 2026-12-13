"""The GM desk's notebook reaches an AI GM (#209): what a human keeps there arrives with its next beat as my_note.

The owner runs a table as its human GM, revises the GM's notebook at the GM desk and then hands the GM seat to the AI.
Played through the server, its game rooms and the offline GM, the AI GM's first beat reads the notebook as it stands
after the beat's prompt, behind a cache point, and none of the desk's revisions among its stage events. Its stored
conversation keeps the prompt without the notebook.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import CachePoint, ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart

from fireside_llm._pai import _TestModelFunction, get_current_metering
from fireside_llm.testing import TestProviderControl
from fireside_models.ids import SeatId
from fireside_models.llm import Purpose
from fireside_models.agents import ConversationWindow
from fireside_play import offline
from fireside_store.orm.session import close_current_session
from tests.conftest import settle

API = "/api/v1"
SAMPLE = "sunken-belfry"
DRAFT = "Suspect the bell ringer."
NOTES = "The bell ringer is innocent; the ferryman rang the bell at midnight."


@pytest.fixture(autouse=True)
def _offline_model() -> Iterator[None]:
    TestProviderControl.reset()
    offline.install()
    yield
    TestProviderControl.reset()
    offline.install()


@pytest.fixture
def gm_requests(monkeypatch) -> list[list[ModelMessage]]:
    """Every front-stage GM request the offline model answers, as pydantic-ai handed it over."""
    seen: list[list[ModelMessage]] = []
    answer = _TestModelFunction.__call__

    def record(self, messages, info, *, apply_latency=True):
        if get_current_metering().purpose == Purpose.gm_turn:
            seen.append(list(messages))
        return answer(self, messages, info, apply_latency=apply_latency)

    monkeypatch.setattr(_TestModelFunction, "__call__", record)
    return seen


def _wait(probe: Callable[[], Any], what: str, timeout: float = 15.0) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := probe():
            return result
        time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for {what}")


def _prompts(messages: list[ModelMessage]) -> list[object]:
    """The content of every user prompt in a conversation, in order."""
    return [
        part.content
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart)
    ]


def _session(client: TestClient, seat_id: SeatId) -> ConversationWindow | None:
    """The seat's stored agent session, read on the server's own event loop."""

    async def read() -> ConversationWindow | None:
        try:
            return await client.container.repos.conversation_windows.get(seat_id)
        finally:
            await close_current_session()

    return client.portal.call(read)


def test_gm_desk_notes_reach_the_ai_gm_that_takes_the_seat_as_my_note(client: TestClient, gm_requests):
    version = client.post(f"{API}/play/samples/{SAMPLE}").json()["module_version_id"]
    opened = client.post(f"{API}/module-versions/{version}/games", json={"seats": [{"occupant": "me", "role": "gm"}]})
    assert opened.status_code == 201, opened.text
    game = opened.json()
    gid, gm = game["id"], game["my_seat_id"]
    base = f"{API}/games/{gid}"
    _wait(lambda: client.get(base).json()["gm"]["director_brief"], "the advisory brief")
    assert settle(client, gid)["error"] is None
    # The human GM narrates and revises the GM's notebook at the desk, then hands the seat to the AI.
    assert client.post(base + "/narration", json={"text": "The bell tolls."}).is_success
    for notes in (DRAFT, NOTES):
        assert client.put(base + "/gm-notes", json={"notes": notes}).is_success
    assert client.put(base + f"/seats/{gm}/occupant", json={"occupant": "ai"}).is_success
    assert client.post(base + "/continue").is_success
    _wait(lambda: gm_requests, "the AI GM's first beat")
    assert settle(client, gid)["error"] is None
    first = gm_requests[0]
    # The beat reads the notebook as the desk left it, after its prompt and behind a cache point.
    prompt, point, my_note = _prompts(first)[-1]
    assert point == CachePoint() and json.loads(my_note) == {"my_note": NOTES}
    # Neither revision is a stage event for the GM, though the human GM's narration is.
    events = json.loads(prompt)["events"]
    assert ("narration", "The bell tolls.") in [(e["kind"], e["text"]) for e in events]
    assert [e for e in events if e["kind"] == "note"] == []
    assert DRAFT not in ModelMessagesTypeAdapter.dump_json(first).decode()
    # The stored conversation keeps the prompt bare, and the notebook never settled into it.
    session = _session(client, gm)
    assert session is not None
    stored = ModelMessagesTypeAdapter.validate_json(session.messages_json)
    assert _prompts(stored)[0] == prompt and all(isinstance(text, str) for text in _prompts(stored))
    assert NOTES not in session.messages_json and DRAFT not in session.messages_json
    assert client.get(base).json()["gm"]["notes"] == NOTES
