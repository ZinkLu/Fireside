"""End-to-end HTTP tests for viewer-scoped game recap and full Markdown transcript export."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from fireside.models.ids import GameId, SeatId, new_game_event_id, new_knowledge_id
from fireside.models.play import EventDetail, EventVisibility, GameEvent, KnowledgeEntry, RollOutcome, StateChange
from fireside.store.orm.transaction import transaction_scope

from tests.test_access_routes import claim, invite
from tests.test_game_routes import API, install


def _open_multi_viewer_game(client, version: str):
    """Open a game with human GM (owner) and two open player seats for guest claims."""
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()
    players = [seat for seat in lobby["seats"] if seat["role"] == "player"]
    assert len(players) >= 2
    plans = [
        {"role": "gm", "occupant": "me"},
        {"entity_id": players[0]["entity_id"], "occupant": "open"},
        {"entity_id": players[1]["entity_id"], "occupant": "open"},
    ]
    detail = client.post(f"{API}/module-versions/{version}/games", json={"seats": plans, "title": "Belfry Siege"})
    assert detail.status_code == 201, detail.text
    game = detail.json()
    gid = game["id"]
    open_seats = [seat for seat in game["seats"] if seat["waiting_for_player"]]
    assert len(open_seats) == 2
    seat_a, seat_b = open_seats[0], open_seats[1]
    inv_a = invite(client, gid, seat_a["id"])
    inv_b = invite(client, gid, seat_b["id"])
    guest_a = claim(client, inv_a["url"], "Player A")
    guest_b = claim(client, inv_b["url"], "Player B")
    assert guest_a.status_code == 200 and guest_b.status_code == 200
    headers_a = {"Authorization": "Bearer " + guest_a.json()["token"]}
    headers_b = {"Authorization": "Bearer " + guest_b.json()["token"]}
    return game, seat_a, seat_b, headers_a, headers_b


async def _seed_bulk_events(container, game_id: GameId, events: list[GameEvent], extra_knowledge: list[KnowledgeEntry]):
    async with transaction_scope():
        for event in events:
            await container.repos.game_events.add(event)
        for entry in extra_knowledge:
            await container.repos.game_knowledge.add(entry)


def test_recap_and_transcript_span_over_500_events_with_strict_viewer_isolation(client):
    version = install(client)
    game, seat_a, seat_b, headers_a, headers_b = _open_multi_viewer_game(client, version)
    gid = GameId(game["id"])
    gm_id = SeatId(game["my_seat_id"])
    a_id = SeatId(seat_a["id"])
    b_id = SeatId(seat_b["id"])
    base = f"{API}/games/{gid}"

    # --- Page 1 (early history, well before the latest 500-event window) ---
    assert client.post(base + "/scene", json={"title": "Harbor Gate", "members": [a_id, b_id]}).is_success
    assert client.post(base + "/narration", json={"text": "Early page harbor fog rolls in."}).is_success
    assert client.post(base + "/posts", json={"speech": "We hold the harbor lantern."}, headers=headers_a).is_success
    assert client.post(
        base + "/npc-lines", json={"name": "Watchman", "speech": "The tide turns at midnight."}
    ).is_success
    assert client.post(
        base + "/reveals",
        json={"seat_id": a_id, "title": "Harbor Cipher", "text": "Carved into the third piling."},
    ).is_success
    assert client.post(
        base + "/reveals",
        json={
            "seat_id": a_id,
            "also": [b_id],
            "title": "Shared Bell Map",
            "text": "Marked in salt ink.",
        },
    ).is_success
    assert client.post(base + "/whispers", json={"seat_id": a_id, "text": "GM-to-A early whisper secret."}).is_success
    assert client.post(base + "/whispers", json={"text": "B-to-GM early whisper secret."}, headers=headers_b).is_success
    assert client.post(base + "/state", json={"seat_id": a_id, "key": "hidden_debt", "value": 42}).is_success
    assert client.put(
        base + "/gm-notes",
        json={"notes": "GM secret endgame blueprint.", "plan": "GM private ambush plan."},
    ).is_success
    assert client.post(base + "/posts", json={"kind": "ooc", "speech": "Early OOC snack break."}).is_success

    # Scene 2: Player B is OFF-SCENE; only GM and Player A witness these events.
    assert client.post(base + "/scene", json={"title": "Belfry Vault", "members": [a_id]}).is_success
    assert client.post(base + "/narration", json={"text": "Vault secret unseen by Player B."}).is_success
    assert client.post(
        base + "/posts", json={"speech": "Vault oath behind closed doors."}, headers=headers_a
    ).is_success
    assert client.post(base + "/state", json={"key": "vault_door", "value": "open"}).is_success

    # Scene 3: Rejoin and populate >510 events across pages with deterministic rolls and timestamps.
    assert client.post(base + "/scene", json={"title": "Moonlit Courtyard", "members": [a_id, b_id]}).is_success

    async def _populate_pages():
        last_seq = await client.container.repos.game_events.last_seq(gid)
        start = datetime.now(UTC) + timedelta(minutes=5)
        all_vis = EventVisibility(kind="scene", seat_ids=(gm_id, a_id, b_id))
        a_only_scene = EventVisibility(kind="scene", seat_ids=(gm_id, a_id))
        gm_only = EventVisibility(kind="gm_only", seat_ids=(gm_id,))
        batch: list[GameEvent] = []
        seq = last_seq

        def push(kind, text, vis, *, author=gm_id, detail=EventDetail(), offset_s=0):
            nonlocal seq
            seq += 1
            batch.append(
                GameEvent(
                    id=new_game_event_id(),
                    game_id=gid,
                    seq=seq,
                    kind=kind,
                    visibility=vis,
                    text=text,
                    author_seat_id=author,
                    detail=detail,
                    created_at=start + timedelta(seconds=offset_s),
                )
            )

        # Early-page deterministic rolls (before the 520 filler events)
        push(
            "roll",
            "Player A: 1d20+4 = 24",
            all_vis,
            author=a_id,
            detail=EventDetail(
                roll=RollOutcome(
                    actor=seat_a["name"],
                    reason="Spot signal",
                    formula="1d20+4",
                    dice=(20,),
                    value=24,
                    target=15,
                    success=True,
                )
            ),
            offset_s=1,
        )
        push(
            "roll",
            "Player B: 1d20+2 = 3",
            all_vis,
            author=b_id,
            detail=EventDetail(
                roll=RollOutcome(
                    actor=seat_b["name"],
                    reason="Vault wall",
                    formula="1d20+2",
                    dice=(1,),
                    value=3,
                    target=12,
                    success=False,
                )
            ),
            offset_s=2,
        )
        push(
            "roll",
            "Sentry: 1d20 = 20",
            gm_only,
            author=gm_id,
            detail=EventDetail(
                roll=RollOutcome(
                    actor="Sentry",
                    reason="Secret early perception",
                    formula="1d20",
                    dice=(20,),
                    value=20,
                    target=15,
                    success=True,
                    secret=True,
                )
            ),
            offset_s=3,
        )
        push(
            "roll",
            "Player A: 1d20+3 = 23",
            a_only_scene,
            author=a_id,
            detail=EventDetail(
                roll=RollOutcome(
                    actor=seat_a["name"],
                    reason="Off-scene lockpick",
                    formula="1d20+3",
                    dice=(20,),
                    value=23,
                    target=16,
                    success=True,
                )
            ),
            offset_s=4,
        )

        # 520 story events so the game spans multiple 500-event pages for every viewer.
        for i in range(1, 521):
            push("narration", f"Courtyard beat {i:03d}.", all_vis, offset_s=10 + i)

        # Late-page deterministic rolls (inside the latest 500-event window)
        push(
            "roll",
            "Player B: 1d20+2 = 14",
            all_vis,
            author=b_id,
            detail=EventDetail(
                roll=RollOutcome(
                    actor=seat_b["name"],
                    reason="Steady footing",
                    formula="1d20+2",
                    dice=(12,),
                    value=14,
                    target=12,
                    success=True,
                )
            ),
            offset_s=600,
        )
        push(
            "roll",
            "Phantom: 1d20 = 1",
            gm_only,
            author=gm_id,
            detail=EventDetail(
                roll=RollOutcome(
                    actor="Phantom",
                    reason="Secret late ambush",
                    formula="1d20",
                    dice=(1,),
                    value=1,
                    target=10,
                    success=False,
                    secret=True,
                )
            ),
            offset_s=601,
        )
        push(
            "state",
            "torch = lit",
            all_vis,
            detail=EventDetail(state=StateChange(key="torch", value="lit")),
            offset_s=602,
        )

        extra_knowledge = [
            # Standalone revealed knowledge entry for Player A (no matching reveal event) to test merge + scoping.
            KnowledgeEntry(
                id=new_knowledge_id(),
                game_id=gid,
                seat_id=a_id,
                title="Ledger Note",
                source="revealed",
                text="Only in A revealed knowledge.",
                created_at=start + timedelta(seconds=605),
                updated_at=start + timedelta(seconds=605),
            )
        ]
        await _seed_bulk_events(client.container, gid, batch, extra_knowledge)

    asyncio.run(_populate_pages())

    # --- Page 2 (late history) ---
    assert client.post(base + "/scene", json={"title": "Dawn Bridge", "members": [a_id, b_id]}).is_success
    # Player A performs only an action on page 2, so page 1 speech must remain Player A's final spoken line.
    assert client.post(base + "/posts", json={"action": "Sheathes the dagger."}, headers=headers_a).is_success
    assert client.post(base + "/posts", json={"speech": "Sunrise reaches the bridge."}, headers=headers_b).is_success
    assert client.post(
        base + "/reveals",
        json={"seat_id": b_id, "title": "Bridge Seal", "text": "Wax pressed with a crane."},
    ).is_success
    assert client.post(base + "/end").is_success

    # Confirm the latest /events page (limit=500) genuinely truncates page-1 history for all viewers.
    for hdrs in ({}, headers_a, headers_b):
        page = client.get(base + "/events", params={"limit": 500}, headers=hdrs).json()
        assert page["has_more"] is True
        assert all("Early page harbor fog rolls in." not in e["text"] for e in page["events"])

    # --- Verify GM recap & transcript ---
    gm_recap = client.get(base + "/recap")
    assert gm_recap.status_code == 200, gm_recap.text
    gm_data = gm_recap.json()
    assert gm_data["scene_count"] == 4
    assert gm_data["roll_count"] == 6
    assert gm_data["crit_success_count"] == 3
    assert gm_data["crit_fail_count"] == 2
    assert [(c["title"], c["text"]) for c in gm_data["clues"]] == [
        ("Harbor Cipher", "Carved into the third piling."),
        ("Shared Bell Map", "Marked in salt ink."),
        ("Bridge Seal", "Wax pressed with a crane."),
        ("Ledger Note", "Only in A revealed knowledge."),
    ]
    assert [(line["speaker"], line["text"]) for line in gm_data["last_lines"]] == [
        (seat_a["name"], "Vault oath behind closed doors."),
        (seat_b["name"], "Sunrise reaches the bridge."),
        ("Watchman", "The tide turns at midnight."),
    ]

    gm_md_res = client.get(base + "/transcript")
    assert gm_md_res.status_code == 200
    assert gm_md_res.headers["content-type"].startswith("text/markdown")
    assert "attachment;" in gm_md_res.headers["content-disposition"]
    assert "Belfry-Siege-transcript.md" in gm_md_res.headers["content-disposition"]
    gm_md = gm_md_res.text
    for expected in (
        "# Belfry Siege",
        "### Harbor Gate",
        "Early page harbor fog rolls in.",
        "We hold the harbor lantern.",
        "### Belfry Vault",
        "Vault secret unseen by Player B.",
        "Vault oath behind closed doors.",
        "Courtyard beat 001.",
        "Courtyard beat 520.",
        "### Dawn Bridge",
        "Sunrise reaches the bridge.",
        "Secret early perception",
        "Secret late ambush",
        "GM-to-A early whisper secret.",
        "B-to-GM early whisper secret.",
        "Harbor Cipher",
        "Shared Bell Map",
        "Bridge Seal",
        "Ledger Note",
        "hidden_debt -> 42",
        "vault_door -> open",
    ):
        assert expected in gm_md, f"missing from GM transcript: {expected}"
    assert "GM secret endgame blueprint." not in gm_md
    assert "Early OOC snack break." not in gm_md

    # --- Verify Player A recap & transcript ---
    a_recap = client.get(base + "/recap", headers=headers_a)
    assert a_recap.status_code == 200, a_recap.text
    a_data = a_recap.json()
    assert a_data["scene_count"] == 4
    assert a_data["roll_count"] == 4  # Excludes both GM secret rolls
    assert a_data["crit_success_count"] == 2  # Early public 20 + Scene 2 off-scene 20
    assert a_data["crit_fail_count"] == 1  # Early public 1; excludes GM secret late 1
    assert [(c["title"], c["text"]) for c in a_data["clues"]] == [
        ("Harbor Cipher", "Carved into the third piling."),
        ("Shared Bell Map", "Marked in salt ink."),
        ("Ledger Note", "Only in A revealed knowledge."),
    ]
    assert [(line["speaker"], line["text"]) for line in a_data["last_lines"]] == [
        (seat_a["name"], "Vault oath behind closed doors."),
        (seat_b["name"], "Sunrise reaches the bridge."),
        ("Watchman", "The tide turns at midnight."),
    ]

    a_md_res = client.get(base + "/transcript", headers=headers_a)
    assert a_md_res.status_code == 200
    assert "attachment;" in a_md_res.headers["content-disposition"]
    a_md = a_md_res.text
    for expected in (
        "Early page harbor fog rolls in.",
        "Vault secret unseen by Player B.",
        "Courtyard beat 001.",
        "Courtyard beat 520.",
        "GM-to-A early whisper secret.",
        "Harbor Cipher",
        "Shared Bell Map",
        "Ledger Note",
        "hidden_debt -> 42",
        "Off-scene lockpick",
    ):
        assert expected in a_md, f"missing from Player A transcript: {expected}"
    for forbidden in (
        "Secret early perception",
        "Secret late ambush",
        "B-to-GM early whisper secret.",
        "Bridge Seal",
        "Wax pressed with a crane.",
        "GM secret endgame blueprint.",
        "GM private ambush plan.",
        "Early OOC snack break.",
    ):
        assert forbidden not in a_md, f"leaked into Player A transcript: {forbidden}"

    # --- Verify Player B recap & transcript ---
    b_recap = client.get(base + "/recap", headers=headers_b)
    assert b_recap.status_code == 200, b_recap.text
    b_data = b_recap.json()
    assert b_data["scene_count"] == 3  # Excludes Scene 2 (Belfry Vault) where Player B was off-scene
    assert b_data["roll_count"] == 3  # Excludes both GM secret rolls and Scene 2 off-scene roll
    assert b_data["crit_success_count"] == 1
    assert b_data["crit_fail_count"] == 1
    assert [(c["title"], c["text"]) for c in b_data["clues"]] == [
        ("Shared Bell Map", "Marked in salt ink."),
        ("Bridge Seal", "Wax pressed with a crane."),
    ]
    # Player A's off-scene speech in Scene 2 must NOT leak; Player B sees Player A's page-1 speech instead.
    assert [(line["speaker"], line["text"]) for line in b_data["last_lines"]] == [
        (seat_a["name"], "We hold the harbor lantern."),
        (seat_b["name"], "Sunrise reaches the bridge."),
        ("Watchman", "The tide turns at midnight."),
    ]

    b_md_res = client.get(base + "/transcript", headers=headers_b)
    assert b_md_res.status_code == 200
    assert "attachment;" in b_md_res.headers["content-disposition"]
    b_md = b_md_res.text
    for expected in (
        "### Harbor Gate",
        "Early page harbor fog rolls in.",
        "We hold the harbor lantern.",
        "Courtyard beat 001.",
        "Courtyard beat 520.",
        "### Dawn Bridge",
        "Sunrise reaches the bridge.",
        "B-to-GM early whisper secret.",
        "Shared Bell Map",
        "Bridge Seal",
        "Wax pressed with a crane.",
    ):
        assert expected in b_md, f"missing from Player B transcript: {expected}"
    for forbidden in (
        "Belfry Vault",
        "Vault secret unseen by Player B.",
        "Vault oath behind closed doors.",
        "vault_door",
        "Off-scene lockpick",
        "Harbor Cipher",
        "Carved into the third piling.",
        "Ledger Note",
        "Only in A revealed knowledge.",
        "GM-to-A early whisper secret.",
        "hidden_debt",
        "Secret early perception",
        "Secret late ambush",
        "GM secret endgame blueprint.",
        "GM private ambush plan.",
        "Early OOC snack break.",
    ):
        assert forbidden not in b_md, f"leaked into Player B transcript: {forbidden}"


def test_recap_and_transcript_reject_outsiders_and_support_observing_owner(client):
    version = install(client)
    game1, _, _, _, _ = _open_multi_viewer_game(client, version)
    game2, _, _, headers_other_game, _ = _open_multi_viewer_game(client, version)

    # A guest from game2 cannot read game1's recap or transcript.
    assert client.get(f"{API}/games/{game1['id']}/recap", headers=headers_other_game).status_code == 403
    assert client.get(f"{API}/games/{game1['id']}/transcript", headers=headers_other_game).status_code == 403

    # Unknown game returns 404.
    assert client.get(f"{API}/games/gam_missing/recap").status_code == 404
    assert client.get(f"{API}/games/gam_missing/transcript").status_code == 404

    # Observing owner (unseated) can still inspect the full recap and transcript of a game.
    observed = client.post(f"{API}/module-versions/{version}/games", json={"seats": [], "title": "Observed Table"})
    assert observed.status_code == 201
    oid = observed.json()["id"]
    assert client.get(f"{API}/games/{oid}/recap").status_code == 200
    transcript = client.get(f"{API}/games/{oid}/transcript")
    assert transcript.status_code == 200
    assert "# Observed Table" in transcript.text
    assert "attachment;" in transcript.headers["content-disposition"]
    assert game2["id"] != game1["id"]
