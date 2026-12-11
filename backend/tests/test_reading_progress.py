"""Viewer-scoped Story Table reading progress and the HTTP contracts of a seat staying silent on its turn."""

import time

from tests.test_game_routes import API, install


def _open_with_guest(client):
    version = install(client)
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()
    seats = [
        {"entity_id": seat["entity_id"], "occupant": "open" if index == 0 else "ai"}
        for index, seat in enumerate(lobby["seats"])
    ]
    seats.append({"entity_id": None, "role": "gm", "occupant": "me"})
    response = client.post(f"{API}/module-versions/{version}/games", json={"seats": seats})
    assert response.status_code == 201, response.text
    game = response.json()
    seat = next(seat for seat in game["seats"] if seat["waiting_for_player"])
    invite = client.post(f"{API}/games/{game['id']}/seats/{seat['id']}/invites", json={}).json()
    claimed = client.post(f"{API}/invites/{invite['url'].rsplit('/', 1)[-1]}/claim", json={"display_name": "Reader"})
    assert claimed.is_success, claimed.text
    return game, seat, {"Authorization": f"Bearer {claimed.json()['token']}"}


def _narrate(client, game_id, text):
    response = client.post(f"{API}/games/{game_id}/narration", json={"text": text})
    assert response.is_success, response.text
    return response.json()


def _wait_for_events(client, base, minimum):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        events = client.get(f"{base}/events").json()["events"]
        if len(events) >= minimum:
            return events
        time.sleep(0.02)
    raise AssertionError(f"Expected at least {minimum} events")


def test_reading_cursor_is_durable_monotonic_and_visibility_scoped(client):
    game, guest_seat, guest = _open_with_guest(client)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    other = next(seat for seat in game["seats"] if seat["role"] == "player" and seat["id"] != guest_seat["id"])
    initial_page = client.get(f"{base}/events", headers=guest).json()
    initial_seqs = [event["seq"] for event in initial_page["events"]]
    initial_unread = initial_page["unread_count"]

    first = _narrate(client, gid, "Public one")["last_read_seq"]
    assert client.post(f"{base}/state", json={"seat_id": other["id"], "key": "secret", "value": 1}).is_success
    owner = _narrate(client, gid, "Public three")
    events = client.get(f"{base}/events?after_seq={first}").json()["events"]
    (state_seq,) = (event["seq"] for event in events if event["kind"] == "state")
    (third,) = (event["seq"] for event in events if event["kind"] == "narration" and event["text"] == "Public three")
    assert (owner["last_read_seq"], owner["unread_count"]) == (third, 0)

    detail = client.get(base, headers=guest).json()
    assert (detail["last_read_seq"], detail["unread_count"]) == (0, initial_unread + 2)
    page = client.get(f"{base}/events", headers=guest).json()
    assert [event["seq"] for event in page["events"]] == [*initial_seqs, first, third]
    assert (page["last_read_seq"], page["unread_count"]) == (0, initial_unread + 2)

    for hidden in (state_seq, 999):
        denied = client.put(f"{base}/reading-cursor", headers=guest, json={"last_read_seq": hidden})
        assert denied.status_code == 400
        assert denied.json()["code"] == "E_VALIDATION"
    assert client.put(f"{base}/reading-cursor", headers=guest, json={"last_read_seq": first}).json() == {
        "last_read_seq": first,
        "unread_count": 1,
    }
    # A stale tab cannot move this viewer back, and it does not touch the owner's independent progress.
    assert (
        client.put(f"{base}/reading-cursor", headers=guest, json={"last_read_seq": 0}).json()["last_read_seq"] == first
    )
    assert (client.get(base).json()["last_read_seq"], client.get(base, headers=guest).json()["last_read_seq"]) == (
        third,
        first,
    )

    _narrate(client, gid, "Public four")
    reentered = client.get(base, headers=guest).json()
    assert (reentered["last_read_seq"], reentered["unread_count"]) == (first, 2)
    committed = client.put(f"{base}/reading-cursor", headers=guest, json={"last_read_seq": third})
    assert committed.json() == {"last_read_seq": third, "unread_count": 1}
    paged = client.get(f"{base}/events?after_seq={first}&limit=1", headers=guest).json()
    assert (paged["last_read_seq"], paged["unread_count"]) == (third, 1)

    other_game, _, _ = _open_with_guest(client)
    denied = client.put(f"{API}/games/{other_game['id']}/reading-cursor", headers=guest, json={"last_read_seq": 1})
    assert denied.status_code == 403
    assert client.post(f"{API}/games/{other_game['id']}/pass", headers=guest).status_code == 403


def test_story_posts_catch_up_only_the_author(client):
    game, guest_seat, guest = _open_with_guest(client)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    first = _narrate(client, gid, "One")["last_read_seq"]
    second = _narrate(client, gid, "Two")["last_read_seq"]
    assert client.put(f"{base}/reading-cursor", headers=guest, json={"last_read_seq": first}).is_success
    assert client.post(f"{base}/call", json={"seat_ids": [guest_seat["id"]]}).is_success

    posted = client.post(f"{base}/posts", headers=guest, json={"speech": "I respond."})
    assert posted.is_success, posted.text
    events = client.get(f"{base}/events?after_seq={second}", headers=guest).json()["events"]
    (posted_seq,) = (event["seq"] for event in events if event["kind"] == "speech" and event["text"] == "I respond.")
    assert (posted.json()["last_read_seq"], posted.json()["unread_count"]) == (posted_seq, 0)
    owner = client.get(base).json()
    assert (owner["last_read_seq"], owner["unread_count"]) == (second, 1)
    narrated = _narrate(client, gid, "The GM replies")
    events = client.get(f"{base}/events?after_seq={posted_seq}", headers=guest).json()["events"]
    (reply_seq,) = (
        event["seq"] for event in events if event["kind"] == "narration" and event["text"] == "The GM replies"
    )
    assert (narrated["last_read_seq"], narrated["unread_count"]) == (reply_seq, 0)
    assert client.get(base, headers=guest).json()["unread_count"] == 1


def test_a_pass_is_a_silence_in_the_story_that_only_its_author_has_read(client):
    game, guest_seat, guest = _open_with_guest(client)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    first = _narrate(client, gid, "The bell tolls.")["last_read_seq"]
    assert client.put(f"{base}/reading-cursor", headers=guest, json={"last_read_seq": first}).is_success
    assert client.post(f"{base}/call", json={"seat_ids": [guest_seat["id"]]}).is_success

    passed = client.post(f"{base}/pass", headers=guest)
    assert passed.is_success, passed.text
    (silence,) = [e for e in client.get(f"{base}/events", headers=guest).json()["events"] if e["seq"] > first]
    assert (silence["kind"], silence["author_seat_id"], silence["visibility"]["kind"]) == (
        "system",
        guest_seat["id"],
        "scene",
    )
    assert silence["detail"]["mechanics"] == {"silence": True}
    # Its author has read it, as with their own posts; the GM has it to read and can rest the cursor on it.
    assert (passed.json()["last_read_seq"], passed.json()["unread_count"]) == (silence["seq"], 0)
    owner = client.get(base).json()
    assert (owner["last_read_seq"], owner["unread_count"]) == (first, 1)
    read = client.put(f"{base}/reading-cursor", json={"last_read_seq": silence["seq"]})
    assert read.json() == {"last_read_seq": silence["seq"], "unread_count": 0}
    # The transcript keeps it as a cue for everyone who saw it.
    for headers in ({}, guest):
        assert f"> Silence · {guest_seat['name']}" in client.get(f"{base}/transcript", headers=headers).text


def test_pass_removes_only_the_callers_opportunity(client):
    game, guest_seat, guest = _open_with_guest(client)
    gid = game["id"]
    base = f"{API}/games/{gid}"
    other = next(seat for seat in game["seats"] if seat["role"] == "player" and seat["id"] != guest_seat["id"])
    assert client.put(f"{base}/seats/{other['id']}/occupant", json={"occupant": "open"}).is_success
    # The retired free and turns paces converged into one turn-based floor.
    assert client.post(f"{base}/pace", json={"pace": "turns"}).status_code == 400
    called = client.post(f"{base}/call", json={"seat_ids": [other["id"], guest_seat["id"]]})
    assert called.is_success

    not_yet = client.post(f"{base}/pass", headers=guest)
    assert not_yet.status_code == 400
    assert client.get(base).json()["pending_speakers"] == [other["id"], guest_seat["id"]]

    assert client.post(f"{base}/call", json={"seat_ids": [guest_seat["id"], other["id"]]}).is_success
    passed = client.post(f"{base}/pass", headers=guest)
    assert passed.is_success, passed.text
    assert passed.json()["pending_speakers"] == [other["id"]]
    assert client.get(base, headers=guest).json()["pending_speakers"] == [other["id"]]


def test_free_pass_resumes_idle_ai_without_using_story_continue(client):
    version = install(client)
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()
    plans = [
        {"entity_id": seat["entity_id"], "occupant": "me" if index == 0 else "ai"}
        for index, seat in enumerate(lobby["seats"])
    ]
    opened = client.post(f"{API}/module-versions/{version}/games", json={"seats": plans})
    assert opened.is_success, opened.text
    game = opened.json()
    base = f"{API}/games/{game['id']}"
    before = _wait_for_events(client, base, 1)
    passed = client.post(f"{base}/pass")
    assert passed.is_success, passed.text
    after = _wait_for_events(client, base, len(before) + 2)
    (silence,) = [event for event in after if event["detail"]["mechanics"].get("silence")]
    # The idle AI table picks up after the silence by itself.
    assert after[-1]["seq"] > silence["seq"]
