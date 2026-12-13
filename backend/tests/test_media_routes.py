"""Image renditions by digest, owner media payloads, original downloads and static asset caching."""

import hashlib
import io
import wave
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from fireside_bootstrap.config import load_settings
from fireside_server.app import create_app

API = "/api/v1"
IMMUTABLE = "public, max-age=31536000, immutable"
PRIVATE = "private, max-age=31536000, immutable"
_TEST_SETTINGS = {"model": "test", "server": {"realtime": {"heartbeat_s": 0.2}}}


def png(size=(640, 480), color=(200, 40, 40)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def upload(client, data: bytes, headers=None, name="portrait.png"):
    response = client.post(f"{API}/media", files={"file": (name, data, "image/png")}, headers=headers or {})
    assert response.status_code == 201, response.text
    return response.json()


def image_url(key: str, variant: str) -> str:
    return f"{API}/media/img/{key}/{variant}.webp"


@pytest.fixture()
def locked(tmp_path, monkeypatch):
    """A server whose owner must present FIRESIDE_TOKEN."""
    monkeypatch.setenv("FIRESIDE_TOKEN", "123456")
    cfg = load_settings([], home=tmp_path, overrides=_TEST_SETTINGS)
    with TestClient(create_app(cfg), base_url="http://localhost") as c:
        yield c


def test_owner_payload_exposes_the_key_and_image_view(client):
    data = png((1536, 2048))
    asset = upload(client, data)
    assert "blob_ref" not in asset
    assert asset["key"] == hashlib.sha256(data).hexdigest()
    assert asset["image"] == {"key": asset["key"], "width": 1536, "height": 2048, "face": "face-384-122-768"}
    assert client.get(f"{API}/media/{asset['id']}").json()["image"] == asset["image"]


def test_renditions_need_no_credentials_and_are_immutable(locked):
    owner = {"Authorization": "Bearer 123456"}
    asset = upload(locked, png((2400, 1600)), owner)
    key, face = asset["key"], asset["image"]["face"]
    assert locked.get(f"{API}/media/{asset['id']}/content").status_code == 401
    for variant, longest in (("thumb", 256), ("medium", 1024), ("wide", 1600), (face, 256)):
        response = locked.get(image_url(key, variant))
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "image/webp"
        assert response.headers["cache-control"] == IMMUTABLE
        assert response.headers["etag"] == f'"{key}:{variant}"'
        assert response.headers["x-content-type-options"] == "nosniff"
        with Image.open(io.BytesIO(response.content)) as out:
            assert out.format == "WEBP" and max(out.size) == longest
    refused = locked.get(image_url(key, "thumb"), headers={"Host": "evil.example"})
    assert refused.status_code == 403 and refused.headers["cache-control"] == "no-store"


def test_renditions_answer_conditional_requests(client):
    key = upload(client, png())["key"]
    etag = f'"{key}:medium"'
    assert client.get(image_url(key, "medium")).headers["etag"] == etag
    for header in (etag, f"W/{etag}", f'"other", {etag}', "*"):
        response = client.get(image_url(key, "medium"), headers={"If-None-Match": header})
        assert response.status_code == 304, header
        assert response.content == b""
        assert (response.headers["etag"], response.headers["cache-control"]) == (etag, IMMUTABLE)
    for header in ('"other"', f'"{key}:thumb"'):
        assert client.get(image_url(key, "medium"), headers={"If-None-Match": header}).status_code == 200


def test_bad_addresses_fail_without_being_cached(client):
    key = upload(client, png())["key"]
    sound = io.BytesIO()
    with wave.open(sound, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x01" * 800)
    audio = client.post(
        f"{API}/media", data={"role": "ambience"}, files={"file": ("rain.wav", sound.getvalue(), "audio/wav")}
    )
    assert audio.status_code == 201, audio.text
    bad = {
        image_url(key, "huge"): 400,
        image_url(key, "face-01-0-10"): 400,
        image_url("NOT-A-DIGEST", "thumb"): 400,
        image_url("0" * 64, "thumb"): 404,
        image_url(key, "face-0-0-10"): 404,
        f"{API}/media/img/{key}/thumb.png": 404,
        image_url(audio.json()["key"], "thumb"): 404,
    }
    for url, status in bad.items():
        response = client.get(url)
        assert response.status_code == status, (url, response.text)
        assert response.headers["cache-control"] == "no-store", url


def test_patching_the_focus_moves_the_face_address(client):
    asset = upload(client, png((1536, 2048)))
    key, default = asset["key"], asset["image"]["face"]
    moved = client.patch(f"{API}/media/{asset['id']}", json={"focus": {"x": 100, "y": 200, "s": 300}})
    assert moved.status_code == 200, moved.text
    assert moved.json()["focus"] == {"x": 100, "y": 200, "s": 300}
    assert moved.json()["image"]["face"] == "face-100-200-300"
    assert client.get(image_url(key, "face-100-200-300")).status_code == 200
    assert client.get(image_url(key, default)).status_code == 200
    again = client.patch(f"{API}/media/{asset['id']}", json={"focus": {"x": 0, "y": 0, "s": 600}}).json()
    assert again["image"]["face"] == "face-0-0-600"
    stale = client.get(image_url(key, "face-100-200-300"))
    assert stale.status_code == 404 and stale.headers["cache-control"] == "no-store"
    reset = client.patch(f"{API}/media/{asset['id']}", json={"focus": None}).json()
    assert reset["focus"] is None and reset["image"]["face"] == default
    outside = client.patch(f"{API}/media/{asset['id']}", json={"focus": {"x": 1500, "y": 0, "s": 100}})
    assert outside.status_code == 400 and outside.json()["code"] == "E_VALIDATION"


def test_content_serves_the_original_privately_to_the_owner(client):
    data = png((600, 300))
    asset = upload(client, data)
    response = client.get(f"{API}/media/{asset['id']}/content")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png" and response.content == data
    assert response.headers["etag"] == f'"{asset["key"]}"'
    # The content route needs owner credentials, so only the browser may keep it; renditions by digest are public.
    assert response.headers["cache-control"] == PRIVATE
    assert client.get(image_url(asset["key"], "thumb")).headers["cache-control"] == IMMUTABLE


def test_lobby_seats_carry_the_portrait_as_an_image_view(client):
    module = client.post(f"{API}/modules", json={"title": "Towers", "seed": "The beacon is dark."}).json()
    keeper = client.post(
        f"{API}/worlds/{module['world']['id']}/entities",
        json={"name": "Keeper", "doc_type": "character", "meta": {"seat": "player"}},
    )
    asset = upload(client, png((900, 1200)))
    client.patch(f"{API}/entities/{keeper.json()['id']}", json={"avatar_ref": asset["id"]}).raise_for_status()
    version = client.post(f"{API}/modules/{module['module']['id']}/versions", json={}).json()["id"]
    seat = client.get(f"{API}/module-versions/{version}/lobby").json()["seats"][0]
    assert "avatar_ref" not in seat
    assert (
        seat["avatar"]
        == asset["image"]
        == {
            "key": asset["key"],
            "width": 900,
            "height": 1200,
            "face": "face-225-72-450",
        }
    )


@dataclass(frozen=True)
class GuestTable:
    """A game with the owner as GM, a claimed guest seat and AI players."""

    game_id: str
    guest: dict[str, str]
    guest_seat: str
    gm: str
    others: list[str]
    portrait_asset_id: str


def _guest_table(client) -> GuestTable:
    module = client.post(f"{API}/modules", json={"title": "Harbor", "seed": "Fog rolls in."}).json()
    world_id = module["world"]["id"]
    portrait = upload(client, png(color=(40, 90, 160)))
    for name, avatar in (("Mara", portrait["id"]), ("Quinn", None), ("Oren", None)):
        client.post(
            f"{API}/worlds/{world_id}/entities",
            json={"name": name, "doc_type": "character", "avatar_ref": avatar, "meta": {"seat": "player"}},
        ).raise_for_status()
    version = client.post(f"{API}/modules/{module['module']['id']}/versions", json={}).json()["id"]
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()
    players = [s for s in lobby["seats"] if s["role"] == "player"]
    plans = [{"occupant": "me", "role": "gm"}] + [
        {"entity_id": s["entity_id"], "occupant": "open" if i == 0 else "ai"} for i, s in enumerate(players)
    ]
    detail = client.post(f"{API}/module-versions/{version}/games", json={"seats": plans}).json()
    gid = detail["id"]
    guest_seat = next(s["id"] for s in detail["seats"] if s["waiting_for_player"])
    invite = client.post(f"{API}/games/{gid}/seats/{guest_seat}/invites", json={}).json()
    claimed = client.post(f"{API}/invites/{invite['url'].rsplit('/', 1)[-1]}/claim", json={"display_name": "Friend"})
    return GuestTable(
        game_id=gid,
        guest={"Authorization": "Bearer " + claimed.json()["token"]},
        guest_seat=guest_seat,
        gm=next(s["id"] for s in detail["seats"] if s["role"] == "gm"),
        others=[s["id"] for s in detail["seats"] if s["role"] == "player" and s["id"] != guest_seat],
        portrait_asset_id=portrait["id"],
    )


def test_content_route_is_owner_only_and_guests_use_digest_renditions(client):
    table = _guest_table(client)
    # Raw /content is strictly owner-only now, even for the guest's own seat portrait.
    assert client.get(f"{API}/media/{table.portrait_asset_id}/content", headers=table.guest).status_code == 403
    assert client.get(f"{API}/media/{table.portrait_asset_id}/content").status_code == 200
    # The guest receives their own character's ImageView in GameView.images and loads its rendition by digest.
    view = client.get(f"{API}/games/{table.game_id}", headers=table.guest).json()
    my_seat = next(s for s in view["seats"] if s["id"] == table.guest_seat)
    assert "avatar_ref" not in my_seat and my_seat["entity_id"] is not None
    image = view["images"][my_seat["entity_id"]]
    rendition = client.get(image_url(image["key"], image["face"]))
    assert rendition.status_code == 200 and rendition.headers["content-type"] == "image/webp"


def test_built_assets_are_cached_forever_and_the_page_is_revalidated(tmp_path, monkeypatch):
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<!doctype html><title>Fireside</title>", encoding="utf-8")
    (static / "assets" / "index-3f2a1b.js").write_text("console.log('fireside');", encoding="utf-8")
    monkeypatch.delenv("FIRESIDE_TOKEN", raising=False)
    cfg = load_settings([], home=tmp_path, overrides={**_TEST_SETTINGS, "server": {"static_dir": str(static)}})
    with TestClient(create_app(cfg), base_url="http://localhost") as c:
        asset = c.get("/assets/index-3f2a1b.js")
        assert asset.status_code == 200 and asset.headers["cache-control"] == IMMUTABLE
        again = c.get("/assets/index-3f2a1b.js", headers={"If-None-Match": asset.headers["etag"]})
        assert again.status_code == 304 and again.headers["cache-control"] == IMMUTABLE
        missing = c.get("/assets/index-000000.js")
        assert missing.status_code == 404 and "cache-control" not in missing.headers
        page = c.get("/play/123")
        assert page.status_code == 200 and page.headers["cache-control"] == "no-cache"
