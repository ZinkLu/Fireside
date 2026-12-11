"""Paged lobby reads keep the featured game independent of history depth."""

from datetime import UTC, datetime, timedelta

import pytest
from fireside_kernel.clock import FrozenClock, SystemClock
from fireside_kernel.paging import encode_cursor

from tests.conftest import settle
from tests.test_game_routes import API, install, open_game


def test_lobby_pages_history_without_losing_an_older_active_game(client, monkeypatch):
    version = install(client)
    clock = FrozenClock()
    monkeypatch.setattr(client.container.clock, "now", clock.now)

    def open_next(key):
        clock.tick(1)
        game = open_game(client, version, human_gm=True, key=key)["id"]
        # The opening Director brief also updates the game. Finish it before advancing the clock.
        client.portal.call(client.container.rooms.get(game).director.wait_idle)
        return game

    active = [open_next(f"active-{i}") for i in range(3)]
    ended = [open_next(f"ended-{i}") for i in range(22)]
    # Close the earliest-created game last so that history order depends on the last update.
    for game in reversed(ended):
        clock.tick(1)
        assert client.post(f"{API}/games/{game}/end").is_success

    library = client.get(f"{API}/play/library").json()
    assert library["current_game"]["id"] == active[-1]
    assert library["active_game_count"] == 3
    first = library["games"]
    assert len(first["items"]) == 20 and first["next_cursor"]
    assert [game["id"] for game in first["items"]] == ended[:20]
    second = client.get(f"{API}/games", params={"cursor": first["next_cursor"], "exclude_game_id": active[-1]}).json()
    assert second["next_cursor"] is None
    ids = [game["id"] for game in first["items"] + second["items"]]
    assert ids == ended + list(reversed(active[:-1]))
    assert len(ids) == len(set(ids))


def test_cursor_survives_timestamp_ties_insertion_and_deletion_of_its_anchor(client, monkeypatch):
    version = install(client)
    at = datetime(2026, 11, 27, tzinfo=UTC)
    monkeypatch.setattr(SystemClock, "now", lambda self: at)
    games = [open_game(client, version, human_gm=True, key=f"tied-{i}")["id"] for i in range(5)]
    for game in games:
        settle(client, game)
    first = client.get(f"{API}/games", params={"limit": 2}).json()
    expected = sorted(games, reverse=True)
    assert [game["id"] for game in first["items"]] == expected[:2]
    assert client.delete(f"{API}/games/{expected[1]}").is_success
    at += timedelta(seconds=1)
    new_game = open_game(client, version, human_gm=True, key="newer")["id"]
    second = client.get(f"{API}/games", params={"limit": 2, "cursor": first["next_cursor"]}).json()
    third = client.get(f"{API}/games", params={"limit": 2, "cursor": second["next_cursor"]}).json()
    assert [game["id"] for game in second["items"] + third["items"]] == expected[2:]
    assert third["next_cursor"] is None
    assert client.get(f"{API}/games", params={"limit": 1}).json()["items"][0]["id"] == new_game


def test_empty_library_has_no_featured_game_or_continuation(client):
    library = client.get(f"{API}/play/library").json()
    assert library["current_game"] is None
    assert library["active_game_count"] == 0
    assert library["games"] == {"items": [], "next_cursor": None}


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"cursor": "not-a-game-cursor"},
        {"cursor": encode_cursor("gam_example")},
        {"cursor": encode_cursor("gam_example|not-a-date")},
        {"cursor": encode_cursor("gam_example|2026-11-27T00:00:00")},
        {"cursor": encode_cursor("gam_example|9999-12-31T23:59:59-01:00")},
    ],
)
def test_invalid_page_requests_are_rejected(client, params):
    response = client.get(f"{API}/games", params=params)
    assert response.status_code == 400
    assert response.json()["code"] == "E_VALIDATION"
