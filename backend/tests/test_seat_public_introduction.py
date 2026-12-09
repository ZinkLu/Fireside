"""AI seats on a bundled adventure (#172): the lobby's front page is their shared public introduction.

Spring Pavilion designates a front page of its own beside its GM premise and its GM-only documents. Played through
the server and its game worker, every AI seat, a player character or a seated NPC, opens each turn with the seat base
and the posture of its role (#180), then the title and the front page exactly as the lobby shows them to players,
pictures reduced to their captions, followed by its own card. Nothing from the GM's book of the same game reaches a
seat: not the premise, the GM handbook or any other module document, nor the bound core rules, the Director's briefs
or the GM's notes. A seat's instructions stay byte-identical from one of its turns to the next.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from fireside_docs.body_images import project_images_for_play

from fireside.llm.testing import TestProviderControl
from fireside.models.llm import Purpose
from fireside.play import offline
from fireside.play.prompts import SEAT_BASE, SEAT_POSTURES
from tests.conftest import settle
from tests.support.cjk import han
from tests.support.prompts import frozen_reference

API = "/api/v1"
SAMPLE = "spring-pavilion"
#: The adventure's GM handbook, the first document a GM reads.
GM_HANDBOOK = "GM" + han(0x624B, 0x518C)
GM_NOTE = "Du Zhili's men are already inside the fur traders' shed."


@pytest.fixture(autouse=True)
def _offline_model() -> Iterator[None]:
    TestProviderControl.reset()
    offline.install()
    yield
    TestProviderControl.reset()
    offline.install()


def _wait(probe: Callable[[], Any], what: str, timeout: float = 15.0) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := probe():
            return result
        time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for {what}")


def _system(messages) -> str:
    return messages[0].content if messages and messages[0].role == "system" else ""


def _sections(instructions: str) -> tuple[str, dict[str, str], dict[str, str]]:
    """The seat base with its role's posture, the decoded adventure introduction and the decoded character reference."""
    base, rest = instructions.split("\n\nPublic adventure introduction\n", 1)
    adventure, card = rest.split("\n\nCharacter reference\n", 1)
    return base, json.loads(adventure), json.loads(card)


def _paragraphs(markdown: str) -> list[str]:
    """The paragraphs of a document as a play model reads it, pictures reduced to their captions."""
    return [part.strip() for part in re.split(r"\n\s*\n", project_images_for_play(markdown)) if part.strip()]


def test_ai_seats_read_the_lobby_front_page_and_nothing_from_the_gm_book(client: TestClient):
    briefs: list[str] = []
    director: list[str] = []

    def prepare(messages, seed) -> str:
        director.append(_system(messages))
        briefs.append(f"## Now\nPlan {len(briefs) + 1}: the killers wait for the third watch.")
        return briefs[-1]

    seen: list[str] = []

    def seat_turn(messages, seed) -> str:
        seen.append(_system(messages))
        return "<speech>Keep the stove warm; the night is long.</speech>"

    TestProviderControl.register_responder(Purpose.gm_prep, prepare)
    TestProviderControl.register_responder(Purpose.seat_turn, seat_turn)
    version = client.post(f"{API}/play/samples/{SAMPLE}").json()["module_version_id"]
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()
    plans = [{"entity_id": s["entity_id"], "occupant": "ai"} for s in lobby["seats"]]
    opened = client.post(
        f"{API}/module-versions/{version}/games",
        json={"seats": [*plans, {"entity_id": None, "role": "gm", "occupant": "me"}]},
    )
    assert opened.status_code == 201, opened.text
    game = opened.json()
    gid, base = game["id"], f"{API}/games/{game['id']}"
    _wait(lambda: client.get(base).json()["gm"]["director_brief"], "the advisory brief")
    assert client.put(base + "/gm-notes", json={"notes": GM_NOTE}).is_success
    player = next(s for s in game["seats"] if s["role"] == "player")
    npc = next(s for s in game["seats"] if s["role"] == "npc")
    # A seated NPC starts off scene, so the GM brings it in before calling on it.
    assert not npc["on_scene"]
    for seat in (player, npc, player):
        if seat is npc:
            assert client.post(base + "/scene", json={"add_members": [npc["id"]]}).is_success
        assert client.post(base + "/call", json={"seat_ids": [seat["id"]]}).is_success
        assert settle(client, gid)["error"] is None
    assert len(seen) == 3

    # Every seat opens with the title and the front page exactly as the lobby shows them to players.
    public = {"title": lobby["title"], "introduction": project_images_for_play(lobby["seed"])}
    assert "[image: " in public["introduction"] and "asset:" in lobby["seed"]
    first, by_npc, again = seen
    assert again.encode() == first.encode()
    book = client.get(base + "/book").json()
    # The adventure's GM premise is not its public front page.
    assert book["seed"] and book["seed"] not in public["introduction"]
    entries = {entry["id"]: entry for entry in book["entries"]}
    (front,) = [entry for entry in book["entries"] if entry["body_markdown"] == lobby["seed"]]
    checked: set[str] = set()
    for seat, instructions in ((player, first), (npc, by_npc)):
        seat_base, adventure, card = _sections(instructions)
        own = entries[seat["entity_id"]]
        # The shared base and introduction; the posture is the seat role's own.
        assert (seat_base, adventure) == (f"{SEAT_BASE}\n\n{SEAT_POSTURES[seat['role']]}", public)
        assert card == {
            "name": seat["name"],
            "role": seat["role"],
            "summary": project_images_for_play(own["summary"]),
            "body_markdown": project_images_for_play(own["body_markdown"]),
        }
        assert "asset:" not in instructions
        readable = "\n".join((seat_base, *adventure.values(), *card.values()))
        # The GM's side: its premise, its notes and every brief the Director wrote for this table.
        for secret in (book["seed"], GM_NOTE, *briefs):
            assert secret not in readable and secret not in instructions
        # Any paragraph of another module document or of the bound core rules that is not itself public text.
        shown = (lobby["title"], public["introduction"], card["summary"], card["body_markdown"])
        others = [entry for entry in book["entries"] if entry["id"] not in (front["id"], own["id"])]
        private = [text for entry in others for text in _paragraphs(entry["body_markdown"])]
        for paragraph in (*private, *_paragraphs(book["core_markdown"])):
            if len(paragraph) >= 8 and not any(paragraph in text for text in shown):
                assert paragraph not in readable, paragraph
                checked.add(paragraph)
    # Nothing in the GM handbook or the core rules was passed over as public text, so the check is not vacuous.
    (handbook,) = [entry for entry in book["entries"] if entry["name"] == GM_HANDBOOK]
    for source in (handbook["body_markdown"], book["core_markdown"]):
        long = {paragraph for paragraph in _paragraphs(source) if len(paragraph) >= 8}
        assert long and long <= checked
    # The same material does reach the GM's side: the Director prepared with the premise, and the core rules, which it
    # leaves to the front stage, are in the GM's book.
    reference = frozen_reference(director[0])
    assert reference["premise"] == book["seed"] and "core_rules" not in reference and book["core_markdown"]
