"""HTTP and WebSocket contracts for Story Table visual assets and spoiler boundaries."""

import io

from PIL import Image

API = "/api/v1"


def _png(color=(180, 60, 40), size=(640, 480)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _upload(client, color):
    res = client.post(f"{API}/media", files={"file": ("art.png", _png(color), "image/png")})
    assert res.status_code == 201, res.text
    return res.json()


def test_http_scene_place_reveal_doc_book_has_image_and_ws_frame_boundary(client, realtime):
    module = client.post(f"{API}/modules", json={"title": "Snowy Inn", "seed": "Snow falls."}).json()
    world_id = module["world"]["id"]

    mara_img = _upload(client, (10, 40, 120))
    quinn_img = _upload(client, (20, 120, 40))
    inn_img = _upload(client, (140, 90, 20))
    secret_img = _upload(client, (90, 20, 140))

    def add_doc(name, doc_type, avatar_id=None, meta=None):
        body = {"name": name, "doc_type": doc_type, "avatar_ref": avatar_id}
        if meta:
            body["meta"] = meta
        res = client.post(f"{API}/worlds/{world_id}/entities", json=body)
        assert res.status_code == 201, res.text
        return res.json()["id"]

    mara_doc = add_doc("Mara", "character", mara_img["id"], {"seat": "player"})
    quinn_doc = add_doc("Quinn", "character", quinn_img["id"], {"seat": "player"})
    inn_doc = add_doc("Snowy Hall", "text", inn_img["id"])
    secret_doc = add_doc("Hidden Ledger", "text", secret_img["id"])
    plain_doc = add_doc("Notes", "text", None)

    version_id = client.post(f"{API}/modules/{module['module']['id']}/versions", json={}).json()["id"]
    detail = client.post(
        f"{API}/module-versions/{version_id}/games",
        json={
            "seats": [
                {"occupant": "me", "role": "gm"},
                {"entity_id": mara_doc, "occupant": "open"},
                {"entity_id": quinn_doc, "occupant": "ai"},
            ]
        },
    ).json()
    gid = detail["id"]
    mara_seat = next(s["id"] for s in detail["seats"] if s["entity_id"] == mara_doc)
    quinn_seat = next(s["id"] for s in detail["seats"] if s["entity_id"] == quinn_doc)

    # Book entries expose has_image for GM selectors.
    book = client.get(f"{API}/games/{gid}/book").json()
    by_id = {entry["id"]: entry for entry in book["entries"]}
    assert by_id[inn_doc]["has_image"] is True
    assert by_id[plain_doc]["has_image"] is False

    # Claim Mara's guest seat.
    invite = client.post(f"{API}/games/{gid}/seats/{mara_seat}/invites", json={}).json()
    token = client.post(
        f"{API}/invites/{invite['url'].rsplit('/', 1)[-1]}/claim", json={"display_name": "Guest"}
    ).json()["token"]
    guest = {"Authorization": f"Bearer {token}"}

    # Subscribe to the game over WebSocket and verify game.event frames carry detail.doc, never sha256 digests.
    with realtime(token=token) as rt:
        ack = rt.subscribe("game", gid)
        assert ack["type"] == "subscribed", ack

        # Set scene place to Snowy Hall (both present).
        updated = client.post(f"{API}/games/{gid}/scene", json={"title": "Snowy Hall", "place": inn_doc}).json()
        assert updated["scene_place"] == inn_doc
        assert updated["images"][inn_doc]["key"] == inn_img["key"]

        scene_frame = rt.until(lambda m: m.get("type") == "event" and m.get("event") == "game.event")
        assert scene_frame["data"]["payload"]["detail"]["doc"] == inn_doc
        assert inn_img["key"] not in str(scene_frame), "Event frames must never carry sha256 digests"

    # Omitting place in SceneIn keeps current place; explicit null clears it.
    kept = client.post(f"{API}/games/{gid}/scene", json={"time": "Midnight"}).json()
    assert kept["scene_place"] == inn_doc
    cleared = client.post(f"{API}/games/{gid}/scene", json={"place": None}).json()
    assert cleared["scene_place"] is None

    # Private reveal with doc to Quinn only: Mara never receives secret_doc's ImageView.
    assert (
        client.post(
            f"{API}/games/{gid}/reveals",
            json={"seats": [quinn_seat], "title": "Ledger", "text": "Forged numbers.", "doc": secret_doc},
        ).status_code
        == 201
    )
    mara_view = client.get(f"{API}/games/{gid}", headers=guest).json()
    gm_view = client.get(f"{API}/games/{gid}").json()
    assert secret_doc not in mara_view["images"]
    assert gm_view["images"][secret_doc]["key"] == secret_img["key"]
