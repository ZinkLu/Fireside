"""T-ACC-01/03/04/05/06/07/08：访问与视角。"""

from __future__ import annotations

import asyncio
import pathlib
import re
from datetime import UTC, datetime, timedelta

import pytest

import fireside_access as acc
from fireside_channel.application import ChannelEventService, ChannelService
from fireside_channel.domain.model import Occupant
from fireside_kernel import events as ke
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_rehearsal.application import RepoCastProvider
from fireside_store.testing import make_env, seed


@pytest.fixture
async def env(tmp_path):
    e = await make_env(tmp_path)
    s = await seed(e)
    return e, s


async def _invite_service(e, config: acc.AccessConfig | None = None) -> acc.InviteService:
    e.container.bind_instance(acc.AccessConfig, config or acc.AccessConfig())
    return await e.load(acc.InviteService)


async def owner(e):
    async with e.write() as u:
        p = await (await e.load(acc.ViewResolverService)).ensure_owner()
    return p


# ------------------------------------------------------------------ AC-ACC-01
async def test_authenticate_and_startup_guard(env):
    e, s = env
    async with e.write() as u:
        a = await (await e.load(acc.ViewResolverService)).authenticate(
            authorization=None, remote_is_loopback=True, token=None
        )
        assert a.principal.kind == "owner"
        assert (await (await e.load(acc.ViewResolverService)).ensure_owner()).id == a.principal.id  # 幂等
        with pytest.raises(DomainError) as ei:
            await (await e.load(acc.ViewResolverService)).authenticate(
                authorization=None, remote_is_loopback=False, token="sekret"
            )
        assert ei.value.code == ErrorCode.E_AUTH_REQUIRED
        with pytest.raises(DomainError):
            await (await e.load(acc.ViewResolverService)).authenticate(
                authorization=None, remote_is_loopback=True, token="sekret"
            )
        ok = await (await e.load(acc.ViewResolverService)).authenticate(
            authorization="Bearer sekret", remote_is_loopback=False, token="sekret"
        )
        assert ok.principal.kind == "owner"
        with pytest.raises(DomainError) as ei:
            await (await e.load(acc.ViewResolverService)).authenticate(
                authorization="Bearer wrong", remote_is_loopback=False, token="sekret"
            )
        assert ei.value.code == ErrorCode.E_AUTH_REQUIRED
    acc.startup_guard("127.0.0.1", None)
    acc.startup_guard("localhost:8765", None)
    acc.startup_guard("::1", None)
    acc.startup_guard("0.0.0.0", "t")
    with pytest.raises(DomainError) as ei:
        acc.startup_guard("0.0.0.0", None)
    assert ei.value.code == ErrorCode.E_VALIDATION


# ------------------------------------------------------------------ T-ACC-06 / 07
async def test_resolve_view_owner(env):
    e, s = env
    p = await owner(e)
    async with e.write() as u:
        v = await (await e.load(acc.ViewResolverService)).resolve_view(
            principal=p, as_seat=None, channel_id=s.channel_id
        )
        assert v.is_author and acc.capabilities(v) == acc.ALL_CAPABILITIES
        acc.require(v, acc.Capability.drive)
        assert acc.redaction(v).is_empty
        sv = await (await e.load(acc.ViewResolverService)).resolve_view(
            principal=p, as_seat=s.seat_ids["张三"], channel_id=s.channel_id
        )
        assert not sv.is_author and sv.effective_seat_id == s.seat_ids["张三"]
        assert sv.effective_entity_id == s.entity_ids["张三"]
        assert acc.capabilities(sv) == {
            acc.Capability.human_turn_own_seat,
            acc.Capability.read_own_profile,
            acc.Capability.read_known_facts,
            acc.Capability.switch_view,
        }
        with pytest.raises(DomainError) as ei:
            acc.require(sv, acc.Capability.drive)
        assert ei.value.code == ErrorCode.E_VISIBILITY_DENIED and "作者视图" in ei.value.message
        plan = acc.redaction(sv)
        assert plan.filter_events and plan.filter_facts and "record.summary" in plan.drop_fields["ActDetail"]
        assert "profile.sheet" in plan.drop_fields["Entity"]
        with pytest.raises(DomainError) as ei:
            await (await e.load(acc.ViewResolverService)).resolve_view(
                principal=p, as_seat=s.driver_seat_id, channel_id=s.channel_id
            )
        assert ei.value.code == ErrorCode.E_VALIDATION
        with pytest.raises(DomainError) as ei:
            await (await e.load(acc.ViewResolverService)).resolve_view(
                principal=p, as_seat=s.seat_ids["张三"], channel_id="chn_other"
            )
        assert ei.value.code == ErrorCode.E_NOT_FOUND
        with pytest.raises(DomainError) as ei:
            await (await e.load(acc.ViewResolverService)).resolve_view(
                principal=p, as_seat="seat_nope", channel_id=s.channel_id
            )
        assert ei.value.code == ErrorCode.E_NOT_FOUND


async def test_require_sub_channel_and_own_seat(env):
    e, s = env
    p = await owner(e)
    zh, li, zhou = (s.seat_ids[n] for n in ("张三", "李四", "周衡"))
    async with e.write() as u:
        sub = await (await e.load(ChannelEventService)).open_sub_channel(
            await e.load(RepoCastProvider),
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="private",
            member_seat_ids=[zh, li],
        )
        author = await (await e.load(acc.ViewResolverService)).resolve_view(
            principal=p, as_seat=None, channel_id=s.channel_id
        )
        assert (await (await e.load(acc.AuthorizeService)).require_sub_channel(author, sub.id)).id == sub.id
        v_zh = await (await e.load(acc.ViewResolverService)).resolve_view(
            principal=p, as_seat=zh, channel_id=s.channel_id
        )
        assert (await (await e.load(acc.AuthorizeService)).require_sub_channel(v_zh, sub.id)).id == sub.id
        v_zhou = await (await e.load(acc.ViewResolverService)).resolve_view(
            principal=p, as_seat=zhou, channel_id=s.channel_id
        )
        with pytest.raises(DomainError) as ei:
            await (await e.load(acc.AuthorizeService)).require_sub_channel(v_zhou, sub.id)
        assert ei.value.code == ErrorCode.E_VISIBILITY_DENIED
        acc.require_own_seat(v_zh, zh)
        acc.require_own_seat(author, li)
        with pytest.raises(DomainError):
            acc.require_own_seat(v_zh, li)


# ------------------------------------------------------------------ AC-ACC-03 / 04
async def test_invite_claim_guest_bound_view(env):
    e, s = env
    p_owner = await owner(e)
    svc = await _invite_service(e, acc.AccessConfig(public_base_url="https://fs.example/"))
    li = s.seat_ids["李四"]
    async with e.write() as u:
        inv, url = await svc.create(s.channel_id, li, timedelta(days=1))
    token = url.rsplit("/", 1)[1]
    assert url.startswith("https://fs.example/join/") and token not in inv.token_hash
    assert inv.token_hash == acc.hash_token(token)
    e.events.clear()
    async with e.write() as u:
        claimed = await svc.claim(token, "小王")
    assert any(isinstance(x, ke.SeatChanged) and x.seat_id == li for x in e.events)
    async with e.write() as u:
        seat = await u.seats.get(li)
        assert seat.occupant.kind == "human" and seat.occupant.principal_id == claimed.principal.id
        assert await u.sessions.get_by_token_hash(claimed.session.token_hash) is not None
        auth = await (await e.load(acc.ViewResolverService)).authenticate(
            authorization=f"Bearer {claimed.token}", remote_is_loopback=False, token="owner-t"
        )
        assert auth.principal.kind == "guest" and auth.session.bound_seat_id == li
        # as_seat 被忽略 → 按绑定席位
        v = await (await e.load(acc.ViewResolverService)).resolve_view(
            principal=auth.principal, as_seat=s.seat_ids["张三"], channel_id=s.channel_id, session=auth.session
        )
        assert v.effective_seat_id == li and v.is_guest and not v.is_author
        assert acc.Capability.switch_view not in acc.capabilities(v)
        with pytest.raises(DomainError) as ei:
            acc.require_own_seat(v, s.seat_ids["张三"])
        assert ei.value.code == ErrorCode.E_VISIBILITY_DENIED
        with pytest.raises(DomainError) as ei:
            await (await e.load(acc.ViewResolverService)).resolve_view(
                principal=auth.principal, as_seat=None, channel_id="chn_other"
            )
        assert ei.value.code == ErrorCode.E_VISIBILITY_DENIED
        # 第二次 claim → E_NOT_FOUND
        with pytest.raises(DomainError) as ei:
            await svc.claim(token, "又一个")
        assert ei.value.code == ErrorCode.E_NOT_FOUND
        # 踢人：席位改回 Agent → 会话失去席位
        await (await e.load(ChannelService)).change_occupant(li, Occupant(kind="agent"))
        with pytest.raises(DomainError) as ei:
            await (await e.load(acc.ViewResolverService)).resolve_view(
                principal=auth.principal, as_seat=None, channel_id=s.channel_id
            )
        assert ei.value.code == ErrorCode.E_VISIBILITY_DENIED
    assert p_owner.kind == "owner"


async def test_invite_expiry_revoke_and_limits(env):
    e, s = env
    svc = await _invite_service(e)
    zh = s.seat_ids["张三"]
    async with e.write() as u:
        with pytest.raises(DomainError):
            await svc.create(s.channel_id, zh, timedelta(days=8))
        with pytest.raises(DomainError):
            await svc.create(s.channel_id, s.driver_seat_id, timedelta(days=1))
        inv1, url1 = await svc.create(s.channel_id, zh, timedelta(hours=1))
        inv2, url2 = await svc.create(s.channel_id, zh, timedelta(hours=5))
    e.clock.tick(2 * 3600)
    async with e.write() as u:
        with pytest.raises(DomainError) as ei:
            await svc.claim(url1.rsplit("/", 1)[1], "迟到的")
        assert ei.value.code == ErrorCode.E_NOT_FOUND
        await svc.revoke(inv2.id)
        with pytest.raises(DomainError) as ei:
            await svc.claim(url2.rsplit("/", 1)[1], "被撤的")
        assert ei.value.code == ErrorCode.E_NOT_FOUND
        with pytest.raises(DomainError):
            await svc.revoke(inv2.id)
        with pytest.raises(DomainError):
            await svc.claim("garbage", "x")


async def test_concurrent_claims_exactly_one_wins(env):
    """并发 claim（各自一个任务 = 各自一个会话 / 事务）：恰好一个成功。"""
    e, s = env
    svc = await _invite_service(e)
    async with e.write() as u:
        _, url = await svc.create(s.channel_id, s.seat_ids["周衡"], timedelta(days=1))
    token = url.rsplit("/", 1)[1]

    async def worker(i: int) -> str:
        try:
            async with e.write() as u:
                await svc.claim(token, f"客人{i}")
        except DomainError as exc:
            return exc.code.value
        return "ok"

    results = await asyncio.gather(*(worker(i) for i in range(4)))
    assert results.count("ok") == 1 and results.count("E_NOT_FOUND") == 3


async def test_expired_session_requires_auth(env):
    e, s = env
    svc = await _invite_service(e, acc.AccessConfig(session_days=1))
    async with e.write() as u:
        _, url = await svc.create(s.channel_id, s.seat_ids["张三"], timedelta(days=1))
        c = await svc.claim(url.rsplit("/", 1)[1], "客")
    e.clock.tick(2 * 86400)
    async with e.write() as u:
        with pytest.raises(DomainError) as ei:
            await (await e.load(acc.ViewResolverService)).authenticate(
                authorization=f"Bearer {c.token}", remote_is_loopback=True, token=None
            )
        assert ei.value.code == ErrorCode.E_AUTH_REQUIRED
        assert await svc.purge_expired_sessions() == 1


# ------------------------------------------------------------------ T-ACC-05 should_deliver 真值表
def _views():
    p = acc.Principal(id="prn_o", kind="owner", created_at=datetime.now(UTC))
    author = acc.ViewContext(principal=p, view=acc.ViewKind.author)
    member = acc.ViewContext(principal=p, view=acc.ViewKind.seat, effective_seat_id="seat_a", entity_id="ent_a")
    other = acc.ViewContext(principal=p, view=acc.ViewKind.seat, effective_seat_id="seat_x", entity_id="ent_x")
    return author, member, other


@pytest.mark.parametrize(
    ("rule", "expected"),
    [
        (acc.Everyone(), (True, True, True)),
        (acc.AuthorOnly(), (True, False, False)),
        (acc.Audience(frozenset({"seat_a"})), (True, True, False)),
        (acc.SeatOrAuthor("seat_a"), (True, True, False)),
        (acc.MembersOrAuthor(frozenset({"seat_a", "seat_b"})), (True, True, False)),
        (acc.Knowledge("secret", frozenset({"ent_a"})), (True, True, False)),
        (acc.Knowledge("common", frozenset()), (True, True, True)),
    ],
)
async def test_should_deliver_truth_table(rule, expected):
    assert tuple(acc.should_deliver(v, rule) for v in _views()) == expected


async def test_rule_for_domain_events():
    author, member, other = _views()
    cases = [
        (
            ke.EventAppended(
                channel_id="c", act_id="a", event_id="e", sub_channel_id=None, audience_seat_ids=("seat_a",)
            ),
            (True, True, False),
        ),
        (
            ke.RunAwaitingHuman(channel_id="c", branch_id="b", act_id="a", run_id="r", seat_id="seat_a"),
            (True, True, False),
        ),
        (
            ke.SubChannelOpened(channel_id="c", act_id="a", sub_channel_id="s", member_seat_ids=("seat_a",)),
            (True, True, False),
        ),
        (
            ke.FactCreated(
                world_id="w", fact_id="f", layer="world", channel_id=None, knowledge_scope="secret", known_by=("ent_x",)
            ),
            (True, False, True),
        ),
        (ke.ActCommitted(channel_id="c", branch_id="b", act_id="a"), (True, True, True)),
        (ke.SummaryReady(channel_id="c", act_id="a"), (True, False, False)),
        (ke.CandidateDecided(channel_id="c", act_id="a", candidate_id="x", status="adopted"), (True, False, False)),
        (ke.UsageRecorded(cost_usd_micros=1), (True, False, False)),
    ]
    for evt, expected in cases:
        rule = acc.rule_for(evt)
        assert tuple(acc.should_deliver(v, rule) for v in (author, member, other)) == expected, evt


async def test_no_plain_equality_on_secrets():
    """T-ACC-08：秘密字段比较只走 constant_time_eq。"""
    root = pathlib.Path(acc.__file__).parent
    pat = re.compile(r"(token|token_hash|bearer)\s*==|==\s*(token|token_hash|bearer)\b")
    for p in root.rglob("*.py"):
        assert not pat.search(p.read_text("utf-8")), p
