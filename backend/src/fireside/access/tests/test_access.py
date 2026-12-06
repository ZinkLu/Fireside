"""Access control, invitations and guest sessions."""

from __future__ import annotations

import asyncio
import pathlib
import re
from collections.abc import AsyncGenerator
from datetime import timedelta

import fireside.access
import fireside.access.service.invites as invites_module
import pytest
from fireside.models import events as ke
from fireside.models.ids import GameId, SeatId, new_media_asset_id, new_principal_id
from fireside.models.media import FaceFocus, MediaAsset, MediaProvenance
from fireside.models.play import Occupant
from fireside.play.service.games import GameService
from fireside.play.service.table import TableService
from fireside_kernel.errors import DomainError, ErrorCode
from tests.support.env import SECRET, SELF_NOTE, WORLD_FACT, Env, Seeded, make_env, seed
from fireside.access.config import AccessConfig, PreferencesConfig
from fireside.access.service.invites import InviteService
from fireside.access.service.resolve_view import ViewResolverService
from fireside.access.service.workspace import WorkspaceSettingsService
from fireside.access.startup_guard import startup_guard
from fireside.access.tokens import hash_token


@pytest.fixture
async def env(tmp_path) -> AsyncGenerator[tuple[Env, Seeded, GameId, dict[str, SeatId]]]:
    e = await make_env(tmp_path)
    s = await seed(e)
    async with e.write() as repos:
        game = await (await e.load(GameService)).open(s.version_id)
        seats = {seat.name: seat.id for seat in await repos.seats.for_game(game.id)}
    yield e, s, game.id, seats
    await e.db.dispose()


async def _invites(e: Env, config: AccessConfig | None = None) -> InviteService:
    e.container.bind_instance(AccessConfig, config or AccessConfig())
    return await e.load(InviteService)


async def test_authenticate_and_startup_guard(env):
    e, _, _, _ = env
    resolver = await e.load(ViewResolverService)
    async with e.write():
        local = await resolver.authenticate(authorization=None, remote_is_loopback=True, token=None)
        assert local.principal.kind == "owner"
        assert (await resolver.ensure_owner()).id == local.principal.id
        with pytest.raises(DomainError) as caught:
            await resolver.authenticate(authorization=None, remote_is_loopback=False, token="sekret")
        assert caught.value.code == ErrorCode.E_AUTH_REQUIRED
        with pytest.raises(DomainError):
            await resolver.authenticate(authorization=None, remote_is_loopback=True, token="sekret")
        ok = await resolver.authenticate(authorization="Bearer sekret", remote_is_loopback=False, token="sekret")
        assert ok.principal.kind == "owner"
        with pytest.raises(DomainError) as caught:
            await resolver.authenticate(authorization="Bearer wrong", remote_is_loopback=False, token="sekret")
        assert caught.value.code == ErrorCode.E_AUTH_REQUIRED
    startup_guard("127.0.0.1", None)
    startup_guard("localhost:8765", None)
    startup_guard("::1", None)
    startup_guard("0.0.0.0", "t")  # noqa: S104
    with pytest.raises(DomainError) as caught:
        startup_guard("0.0.0.0", None)  # noqa: S104
    assert caught.value.code == ErrorCode.E_VALIDATION


async def test_invite_binds_a_guest_to_one_seat(env):
    e, _, game_id, seats = env
    svc = await _invites(e, AccessConfig(public_base_url="https://fs.example/"))
    li = seats["Quinn"]
    async with e.write():
        invite, url = await svc.create(game_id, li, timedelta(days=1))
    token = url.rsplit("/", 1)[1]
    assert url.startswith("https://fs.example/join/") and token not in invite.token_hash
    assert invite.token_hash == hash_token(token)
    e.events.clear()
    async with e.write():
        claimed = await svc.claim(token, "Robin")
    assert any(isinstance(event, ke.SeatChanged) and event.seat_id == li for event in e.events)
    resolver = await e.load(ViewResolverService)
    async with e.write() as repos:
        seat = await repos.seats.get(li)
        assert seat.occupant.kind == "human" and seat.occupant.principal_id == claimed.principal.id
        auth = await resolver.authenticate(
            authorization=f"Bearer {claimed.token}", remote_is_loopback=False, token="owner-t"
        )
        assert auth.principal.kind == "guest" and auth.session.game_id == game_id
        assert (await resolver.seat_for(auth.principal, game_id)).id == li
        with pytest.raises(DomainError) as caught:
            await svc.claim(token, "Another guest")
        assert caught.value.code == ErrorCode.E_NOT_FOUND
        await (await e.load(TableService)).assign(game_id, li, Occupant())
        with pytest.raises(DomainError) as caught:
            await resolver.seat_for(auth.principal, game_id)
        assert caught.value.code == ErrorCode.E_VISIBILITY_DENIED


async def test_invite_expiry_revoke_and_limits(env):
    e, _, game_id, seats = env
    svc = await _invites(e)
    seat = seats["Mara"]
    async with e.write():
        with pytest.raises(DomainError):
            await svc.create(game_id, seat, timedelta(days=8))
        _, expiring = await svc.create(game_id, seat, timedelta(hours=1))
        revoked, kept = await svc.create(game_id, seat, timedelta(hours=5))
    e.clock.tick(2 * 3600)
    async with e.write():
        with pytest.raises(DomainError) as caught:
            await svc.claim(expiring.rsplit("/", 1)[1], "Late guest")
        assert caught.value.code == ErrorCode.E_NOT_FOUND
        await svc.revoke(revoked.id)
        with pytest.raises(DomainError) as caught:
            await svc.claim(kept.rsplit("/", 1)[1], "Revoked guest")
        assert caught.value.code == ErrorCode.E_NOT_FOUND
        with pytest.raises(DomainError):
            await svc.revoke(revoked.id)
        with pytest.raises(DomainError):
            await svc.claim("garbage", "x")


async def test_concurrent_claims_exactly_one_wins(env):
    e, _, game_id, seats = env
    svc = await _invites(e)
    async with e.write():
        _, url = await svc.create(game_id, seats["Oren"], timedelta(days=1))
    token = url.rsplit("/", 1)[1]

    async def worker(i: int) -> str:
        try:
            async with e.write():
                await svc.claim(token, f"Guest{i}")
        except DomainError as exc:
            return exc.code.value
        return "ok"

    results = await asyncio.gather(*(worker(i) for i in range(4)))
    assert results.count("ok") == 1 and results.count("E_NOT_FOUND") == 3


async def test_expired_session_requires_auth(env):
    e, _, game_id, seats = env
    svc = await _invites(e, AccessConfig(session_days=1))
    async with e.write():
        _, url = await svc.create(game_id, seats["Mara"], timedelta(days=1))
        claimed = await svc.claim(url.rsplit("/", 1)[1], "Guest")
    e.clock.tick(2 * 86400)
    resolver = await e.load(ViewResolverService)
    async with e.write():
        with pytest.raises(DomainError) as caught:
            await resolver.authenticate(authorization=f"Bearer {claimed.token}", remote_is_loopback=True, token=None)
        assert caught.value.code == ErrorCode.E_AUTH_REQUIRED
        assert await svc.purge_expired_sessions() == 1


async def test_owner_default_display_name_is_empty_and_preserves_explicit_names(env):
    e, _, _, _ = env
    resolver = await e.load(ViewResolverService)
    workspace = await e.load(WorkspaceSettingsService)
    defaults = PreferencesConfig()
    assert defaults.display_name == ""
    async with e.write():
        owner = await resolver.ensure_owner()
        assert owner.display_name == ""
        for explicit in ("Owner", "Me", "Captain Lin"):
            saved = await workspace.update_preferences(defaults, {"display_name": explicit})
            assert saved.display_name == explicit
            assert (await resolver.ensure_owner()).display_name == explicit
        # Avatar-only updates keep the existing owner display name.
        await workspace.update_preferences(defaults, {"avatar_ref": "med_01J0000000000000000000000A"})
        assert (await resolver.ensure_owner()).display_name == "Captain Lin"
        # Clearing the name resets both preferences and the owner principal.
        cleared = await workspace.update_preferences(defaults, {"display_name": ""})
        assert cleared.display_name == ""
        assert (await resolver.ensure_owner()).display_name == ""


async def test_no_plain_equality_on_secrets():
    root = pathlib.Path(fireside.access.__file__).parent
    pattern = re.compile(r"(token|token_hash|bearer)\s*==|==\s*(token|token_hash|bearer)\b")
    for path in root.rglob("*.py"):
        if "tests" in path.relative_to(root).parts:
            continue
        assert not pattern.search(path.read_text("utf-8")), path


async def test_invite_preview_does_not_consume_and_covers_all_states(env):
    e, _, game_id, seats = env
    svc = await _invites(e)
    mara = seats["Mara"]
    quinn = seats["Quinn"]
    gm = seats["GM"]

    async with e.write():
        inv, url = await svc.create(game_id, mara, timedelta(hours=2))
    token = url.rsplit("/", 1)[1]

    # Repeated preview reads must not consume the invitation.
    for _ in range(4):
        async with e.read():
            preview = await svc.preview(token)
        assert preview.status == "valid"
        assert preview.game_title == "The Midnight Letter"
        assert preview.module_title == "The Midnight Letter"
        assert preview.seat_name == "Mara"
        assert preview.seat_summary == "A harbor watch officer"
        assert preview.seat_portrait is None
        assert preview.hosting_mode == "ai"
        assert preview.seated_count == 0
        assert preview.expires_at == inv.expires_at

    # Hosting mode and seated count track table seating without naming other participants.
    async with e.write():
        owner_id = new_principal_id()
        await (await e.load(TableService)).assign(
            game_id, gm, Occupant(kind="human", principal_id=owner_id, display_name="Host Secret Name")
        )
    async with e.read():
        human_gm = await svc.preview(token)
    assert human_gm.hosting_mode == "human"
    assert human_gm.seated_count == 1
    assert "Host Secret Name" not in human_gm.model_dump_json()

    # Claim still succeeds after repeated previews; subsequent preview reports claimed without live details.
    async with e.write():
        claimed = await svc.claim(token, "Robin")
    assert claimed.seat_id == mara
    async with e.read():
        after_claim = await svc.preview(token)
    assert after_claim.status == "claimed"
    assert after_claim.expires_at == inv.expires_at
    assert after_claim.game_title is None
    assert after_claim.seat_name is None
    assert after_claim.seat_portrait is None
    assert after_claim.seated_count is None

    # A fresh unclaimed invite on the now-occupied seat reports seat_occupied without live details.
    async with e.write():
        occupied_inv, occupied_url = await svc.create(game_id, mara, timedelta(hours=2))
    occupied_token = occupied_url.rsplit("/", 1)[1]
    async with e.read():
        occupied = await svc.preview(occupied_token)
    assert occupied.status == "seat_occupied"
    assert occupied.expires_at == occupied_inv.expires_at
    assert occupied.game_title is None
    assert occupied.seat_name is None

    # Revoking the invite makes preview return NotFound.
    async with e.write():
        await svc.revoke(occupied_inv.id)
    async with e.read():
        with pytest.raises(DomainError) as caught:
            await svc.preview(occupied_token)
    assert caught.value.code == ErrorCode.E_NOT_FOUND

    # An expired unclaimed invite reports expired without live details.
    async with e.write():
        expiring_inv, expiring_url = await svc.create(game_id, quinn, timedelta(hours=1))
    expiring_token = expiring_url.rsplit("/", 1)[1]
    e.clock.tick(2 * 3600)
    async with e.read():
        expired = await svc.preview(expiring_token)
    assert expired.status == "expired"
    assert expired.expires_at == expiring_inv.expires_at
    assert expired.game_title is None
    assert expired.seat_name is None

    # Unknown token returns NotFound.
    async with e.read():
        with pytest.raises(DomainError) as caught:
            await svc.preview("unknown-token-value")
    assert caught.value.code == ErrorCode.E_NOT_FOUND


async def test_invite_preview_uses_constant_time_lookup(env, monkeypatch):
    e, _, game_id, seats = env
    svc = await _invites(e)
    async with e.write():
        inv, url = await svc.create(game_id, seats["Mara"], timedelta(hours=2))
    token = url.rsplit("/", 1)[1]

    calls: list[tuple[str | None, str | None]] = []
    real_eq = invites_module.constant_time_eq

    def spy_eq(a: str | None, b: str | None) -> bool:
        calls.append((a, b))
        return real_eq(a, b)

    monkeypatch.setattr(invites_module, "constant_time_eq", spy_eq)

    async with e.read():
        preview = await svc.preview(token)
    assert preview.status == "valid"
    assert calls[-1] == (inv.token_hash, hash_token(token))

    # Unknown token still goes through constant-time digest comparison with equal-length hashes.
    async with e.read():
        with pytest.raises(DomainError) as caught:
            await svc.preview("missing-token")
    assert caught.value.code == ErrorCode.E_NOT_FOUND
    left, right = calls[-1]
    assert left is not None and right is not None and len(left) == len(right) == 64

    # Even if a repository returns a mismatched digest, constant-time verification rejects it.
    wrong_inv = inv.model_copy(update={"token_hash": "f" * 64})

    async def spoofed_lookup(_: str):
        return wrong_inv

    monkeypatch.setattr(svc.invites, "get_by_token_hash", spoofed_lookup)
    async with e.read():
        with pytest.raises(DomainError) as caught:
            await svc.preview(token)
    assert caught.value.code == ErrorCode.E_NOT_FOUND


async def test_invite_preview_projects_portrait_and_withholds_private_content(tmp_path):
    from fireside.module.service.modules import ModuleService
    from fireside.world.service.entities import EntityService

    e = await make_env(tmp_path)
    try:
        s = await seed(e)
        now = e.clock.now()
        asset_id = new_media_asset_id()
        digest = "a" * 64
        async with e.write() as repos:
            await repos.media_assets.add(
                MediaAsset(
                    id=asset_id,
                    world_id=s.world_id,
                    kind="image",
                    role="portrait",
                    blob_ref=digest,
                    mime="image/webp",
                    size_bytes=1234,
                    width=512,
                    height=512,
                    focus=FaceFocus(x=64, y=32, s=256),
                    provenance=MediaProvenance(kind="uploaded"),
                    created_at=now,
                    updated_at=now,
                )
            )
            await (await e.load(EntityService)).update_entity(s.entity_ids["Mara"], avatar_ref=asset_id)
            version = await (await e.load(ModuleService)).save_version(s.module_id)
            game = await (await e.load(GameService)).open(version.id, title="Custom Harbor Table")
            seats = {seat.name: seat.id for seat in await repos.seats.for_game(game.id)}
        svc = await _invites(e)
        async with e.write():
            _, url = await svc.create(game.id, seats["Mara"], timedelta(hours=2))
        token = url.rsplit("/", 1)[1]
        async with e.read():
            preview = await svc.preview(token)
        assert preview.status == "valid"
        assert preview.game_title == "Custom Harbor Table"
        assert preview.module_title == "The Midnight Letter"
        assert preview.seat_portrait is not None
        assert preview.seat_portrait.key == digest
        assert preview.seat_portrait.width == 512
        assert preview.seat_portrait.height == 512
        assert preview.seat_portrait.face == "face-64-32-256"
        dumped = preview.model_dump_json()
        for forbidden in (SELF_NOTE, SECRET, WORLD_FACT, "Quinn", "Oren", token, hash_token(token)):
            assert forbidden not in dumped
    finally:
        await e.db.dispose()
