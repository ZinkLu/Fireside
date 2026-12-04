"""HTTP contract tests for scoped body image delivery and human GM document-image dispatch."""

from __future__ import annotations

import io

from PIL import Image

API = "/api/v1"


def _png(color=(120, 80, 40), size=(640, 480)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _upload_world_image(client, world_id: str, color, title: str) -> dict:
    res = client.post(
        f"{API}/worlds/{world_id}/media",
        files={"file": ("art.png", _png(color), "image/png")},
        data={"role": "reference", "title": title},
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_http_scoped_body_images_and_gm_dispatch_endpoints(client, realtime):
    module = client.post(f"{API}/modules", json={"title": "Harbor Mystery", "seed": "Fog settles."}).json()
    wid = module["world"]["id"]

    mara_img = _upload_world_image(client, wid, (10, 50, 140), "Silver Badge")
    snow_img = _upload_world_image(client, wid, (180, 190, 210), "Snow Night")
    brawl_img = _upload_world_image(client, wid, (160, 40, 40), "After Brawl")
    prop_img = _upload_world_image(client, wid, (180, 150, 50), "Brass Key")

    def import_doc(filename: str, body: str, *, doc_type: str = "text", meta: str = "") -> str:
        front = f"---\nname: {filename[:-3]}\ntype: {doc_type}\n"
        if meta:
            front += meta + "\n"
        front += "---\n\n" + body
        res = client.post(
            f"{API}/worlds/{wid}/entries/markdown",
            json={"files": [{"filename": filename, "text": front}], "actions": {filename: "create"}},
        )
        assert res.status_code == 200, res.text
        return res.json()["created"][0]

    mara_doc = import_doc(
        "Mara.md",
        f"Officer notes.\n\n![Silver Badge](asset:{mara_img['id']})\n",
        doc_type="character",
        meta="meta:\n  seat: player",
    )
    quinn_doc = import_doc(
        "Quinn.md",
        "Merchant notes.\n",
        doc_type="character",
        meta="meta:\n  seat: player",
    )
    tavern_doc = import_doc(
        "Tavern.md",
        f"Main hall.\n\n![Snow Night](asset:{snow_img['id']})\n\n![After Brawl](asset:{brawl_img['id']})\n",
    )
    key_doc = import_doc(
        "Key.md",
        f"Hidden lock.\n\n![Brass Key](asset:{prop_img['id']})\n",
    )

    # GET /entities/{id} returns scoped body images.
    got_tavern = client.get(f"{API}/entities/{tavern_doc}").json()
    assert set(got_tavern["images"]) == {snow_img["id"], brawl_img["id"]}
    assert got_tavern["images"][snow_img["id"]]["key"] == snow_img["key"]

    version_id = client.post(f"{API}/modules/{module['module']['id']}/versions", json={}).json()["id"]
    detail = client.post(
        f"{API}/module-versions/{version_id}/games",
        json={
            "seats": [
                {"occupant": "me", "role": "gm"},
                {"entity_id": mara_doc, "occupant": "open"},
                {"entity_id": quinn_doc, "occupant": "open"},
            ]
        },
    ).json()
    gid = detail["id"]
    mara_seat = next(s["id"] for s in detail["seats"] if s["entity_id"] == mara_doc)
    quinn_seat = next(s["id"] for s in detail["seats"] if s["entity_id"] == quinn_doc)

    def claim(seat_id: str, label: str) -> dict[str, str]:
        invite = client.post(f"{API}/games/{gid}/seats/{seat_id}/invites", json={}).json()
        tok = client.post(
            f"{API}/invites/{invite['url'].rsplit('/', 1)[-1]}/claim", json={"display_name": label}
        ).json()["token"]
        return {"Authorization": f"Bearer {tok}"}

    mara_hdrs = claim(mara_seat, "Mara Player")
    quinn_hdrs = claim(quinn_seat, "Quinn Player")

    # ModuleBookOut exposes scoped body images and accurate has_image / has_avatar flags (GM-only).
    assert client.get(f"{API}/games/{gid}/book", headers=mara_hdrs).status_code == 403
    book = client.get(f"{API}/games/{gid}/book").json()
    assert set(book["images"]) == {mara_img["id"], snow_img["id"], brawl_img["id"], prop_img["id"]}
    entries_by_id = {e["id"]: e for e in book["entries"]}
    assert entries_by_id[tavern_doc]["has_image"] is True
    assert entries_by_id[tavern_doc]["has_avatar"] is False
    assert entries_by_id[quinn_doc]["has_image"] is False

    # Player SeatDetail.images and KnowledgeBook.images carry own body images only; never leaked into GameView.images.
    mara_game = client.get(f"{API}/games/{gid}", headers=mara_hdrs).json()
    quinn_game = client.get(f"{API}/games/{gid}", headers=quinn_hdrs).json()
    assert set(mara_game["me"]["images"]) == {mara_img["id"]}
    assert mara_game["images"] == {}
    assert quinn_game["me"]["images"] == {}
    assert quinn_game["images"] == {}
    mara_know = client.get(f"{API}/games/{gid}/knowledge", headers=mara_hdrs).json()
    assert set(mara_know["images"]) == {mara_img["id"]}

    # Human GM sets scene background to Tavern's 1st body image with only Mara on scene.
    scene_res = client.post(
        f"{API}/games/{gid}/scene",
        json={"title": "Tavern", "place": tavern_doc, "image": "1", "members": [mara_seat]},
    )
    assert scene_res.status_code == 200, scene_res.text
    assert scene_res.json()["scene_image"] == snow_img["id"]
    assert scene_res.json()["images"][snow_img["id"]]["key"] == snow_img["key"]

    # Mara (on scene) sees scene_image; Quinn (away) sees neither scene_image nor the ImageView.
    mara_on = client.get(f"{API}/games/{gid}", headers=mara_hdrs).json()
    quinn_away = client.get(f"{API}/games/{gid}", headers=quinn_hdrs).json()
    assert mara_on["scene_image"] == snow_img["id"]
    assert snow_img["id"] in mara_on["images"]
    assert quinn_away["scene_image"] is None
    assert snow_img["id"] not in quinn_away["images"]

    # Human GM dispatches 2nd body image into story narration stream (only Mara is on scene).
    narr_res = client.post(
        f"{API}/games/{gid}/narration",
        json={"text": "Splintered tables litter the floor.", "doc": tavern_doc, "image": "2"},
    )
    assert narr_res.status_code == 200, narr_res.text
    mara_after_narr = client.get(f"{API}/games/{gid}", headers=mara_hdrs).json()
    quinn_after_narr = client.get(f"{API}/games/{gid}", headers=quinn_hdrs).json()
    assert brawl_img["id"] in mara_after_narr["images"]
    assert brawl_img["id"] not in quinn_after_narr["images"]

    # Human GM attaches a body image to a private clue reveal for Quinn only.
    rev_res = client.post(
        f"{API}/games/{gid}/reveals",
        json={
            "seat_id": quinn_seat,
            "title": "Brass Key",
            "text": "Tucked inside your sleeve.",
            "doc": key_doc,
            "image": "1",
        },
    )
    assert rev_res.status_code == 201, rev_res.text
    mara_final = client.get(f"{API}/games/{gid}", headers=mara_hdrs).json()
    quinn_final = client.get(f"{API}/games/{gid}", headers=quinn_hdrs).json()
    assert prop_img["id"] not in mara_final["images"]
    assert prop_img["id"] in quinn_final["images"]

    # Raw asset_id in HTTP dispatch payload is rejected with 400 (ValidationError).
    bad_res = client.post(
        f"{API}/games/{gid}/scene",
        json={"place": tavern_doc, "image": snow_img["id"]},
    )
    assert bad_res.status_code == 400
    _ = realtime
