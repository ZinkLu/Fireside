"""Access control, invitations and guest sessions."""

from __future__ import annotations

import asyncio
import pathlib
import re
from collections.abc import AsyncGenerator
from datetime import timedelta

import fireside.access
import pytest
from fireside.models import events as ke
from fireside_kernel.errors import DomainError, ErrorCode
from fireside.models.ids import GameId, SeatId
from fireside.play.service.games import GameService
from fireside.play.service.table import TableService
from fireside.models.play import Occupant
from tests.support.env import Env, Seeded, make_env, seed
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
