"""timeline 用例（04-timeline.md §3.2 / §4）。全部以 ``repos`` 为第一参数，不自己开事务。"""

from __future__ import annotations

import logging
from dataclasses import replace

from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import ActCommitted, ActDiscarded, ActOpened, BranchCreated, BranchUpdated, CanonChanged
from fireside_kernel.ids import new_act_id, new_branch_id
from fireside_kernel.text import act_no_zh

from fireside_timeline.domain.model import Act, Branch, Scene, Timeline, TimelineStructure
from fireside_timeline.domain.ports import FixedParallelLimit, ParallelLimitPolicy, TimelineRepos
from fireside_timeline.domain.tree import fork_point as _fork_point

logger = logging.getLogger(__name__)

CANON_NAME = "正传"


# ------------------------------------------------------------------ 读取辅助
async def get_act(repos: TimelineRepos, act_id: str) -> Act:
    a = await repos.acts.get(act_id)
    if a is None:
        raise NotFound("act", act_id)
    return a


async def get_branch(repos: TimelineRepos, branch_id: str) -> Branch:
    b = await repos.branches.get(branch_id)
    if b is None:
        raise NotFound("branch", branch_id)
    return b


async def get_timeline(repos: TimelineRepos, channel_id: str) -> Timeline:
    t = await repos.timelines.get(channel_id)
    if t is None:
        raise NotFound("timeline", channel_id)
    return t


async def head_act_id(repos: TimelineRepos, branch_id: str) -> str | None:
    """分支的"当前幕"：草稿 ?? tip。"""
    b = await get_branch(repos, branch_id)
    return b.draft_act_id or b.tip_act_id


# ------------------------------------------------------------------ 建立
async def ensure_timeline(repos: TimelineRepos, channel_id: str) -> Timeline:
    """建 Branch(name=正传, tip=null) 并设为 canon；幂等。"""
    t = await repos.timelines.get(channel_id)
    if t is not None:
        return t
    now = repos.clock.now()
    b = Branch(id=new_branch_id(), channel_id=channel_id, name=CANON_NAME, created_at=now, updated_at=now)
    await repos.branches.add(b)
    t = Timeline(channel_id=channel_id, canon_branch_id=b.id)
    await repos.timelines.add(t)
    repos.collect(BranchCreated(channel_id=channel_id, branch_id=b.id))
    logger.info("timeline ensured channel=%s canon=%s", channel_id, b.id)
    return t


async def _check_parallel(repos: TimelineRepos, channel_id: str, policy: ParallelLimitPolicy, force: bool) -> None:
    n = await repos.branches.count_active(channel_id)
    lim = await policy.limit_for(channel_id)
    if n >= lim and not force:
        logger.info("parallel limit reached channel=%s active=%d limit=%d", channel_id, n, lim)
        raise PreconditionFailed(ErrorCode.E_PARALLEL_LIMIT, f"已经有 {n} 条线在推进", {"active": n, "limit": lim})


# ------------------------------------------------------------------ 草稿
async def open_draft(
    repos: TimelineRepos,
    branch_id: str,
    *,
    title: str | None = None,
    scene: Scene | None = None,
    force: bool = False,
    reason: str = "rehearsal",
    policy: ParallelLimitPolicy | None = None,
) -> Act:
    b = await get_branch(repos, branch_id)
    if b.draft_act_id:
        raise PreconditionFailed(ErrorCode.E_DRAFT_EXISTS, "这条线已经有一幕草稿", {"draft_act_id": b.draft_act_id})
    if b.status == "abandoned":
        await _check_parallel(repos, b.channel_id, policy or FixedParallelLimit(), force)
        b = replace(b, status="active", updated_at=repos.clock.now())
        await repos.branches.save(b)
        logger.info("branch reactivated by open_draft id=%s", b.id)
    tip = await repos.acts.get(b.tip_act_id) if b.tip_act_id else None
    act = Act(
        id=new_act_id(),
        channel_id=b.channel_id,
        parent_act_id=tip.id if tip else None,
        depth=(tip.depth + 1) if tip else 1,
        branch_id=b.id,
        status="draft",
        title=title,
        scene=scene,
        created_at=repos.clock.now(),
    )
    await repos.acts.add(act)
    if not await repos.branches.set_draft(b.id, act.id, expected=None):
        raise PreconditionFailed(ErrorCode.E_DRAFT_EXISTS, "这条线已经有一幕草稿")
    repos.collect(ActOpened(channel_id=b.channel_id, branch_id=b.id, act_id=act.id, reason=reason))
    logger.info("draft opened act=%s branch=%s depth=%d reason=%s", act.id, b.id, act.depth, reason)
    return act


async def update_draft_meta(
    repos: TimelineRepos, act_id: str, *, title: str | None = None, scene: Scene | None = None
) -> Act:
    a = await get_act(repos, act_id)
    if a.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
    return await repos.acts.update_draft_meta(
        act_id, title=title if title is not None else a.title, scene=scene if scene is not None else a.scene
    )


async def commit_check(repos: TimelineRepos, act_id: str) -> Act:
    """结构前置，快速失败、不留副作用。"""
    a = await get_act(repos, act_id)
    if a.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿或弃掉了")
    b = await get_branch(repos, a.branch_id)
    if b.tip_act_id != a.parent_act_id:
        raise PreconditionFailed(ErrorCode.E_TIP_MOVED, "这一幕所在的平行线已经往前走了，请回到最新一幕")
    if b.draft_act_id != a.id:
        raise PreconditionFailed(ErrorCode.E_INTERNAL, "draft pointer mismatch", {"branch_id": b.id})
    return a


async def commit_apply(repos: TimelineRepos, act_id: str) -> Act:
    a = await commit_check(repos, act_id)
    ok = await repos.branches.advance_tip(a.branch_id, expected_tip=a.parent_act_id, new_tip=a.id, expected_draft=a.id)
    if not ok:
        raise PreconditionFailed(ErrorCode.E_TIP_MOVED, "这一幕所在的平行线已经往前走了")
    if not await repos.acts.mark_committed(a.id, repos.clock.now()):
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
    t = await repos.timelines.get(a.channel_id)
    if t is not None and a.parent_act_id is None and t.root_act_id is None:
        await repos.timelines.save(replace(t, root_act_id=a.id))
    repos.collect(ActCommitted(channel_id=a.channel_id, branch_id=a.branch_id, act_id=a.id))
    logger.info("act committed act=%s branch=%s depth=%d", a.id, a.branch_id, a.depth)
    return await get_act(repos, act_id)


async def discard(repos: TimelineRepos, act_id: str) -> Act:
    a = await get_act(repos, act_id)
    if a.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "只有草稿可以弃掉")
    await repos.acts.mark_discarded(a.id)
    await repos.branches.set_draft(a.branch_id, None, expected=a.id)
    repos.collect(ActDiscarded(channel_id=a.channel_id, branch_id=a.branch_id, act_id=a.id))
    logger.info("draft discarded act=%s", a.id)
    return await get_act(repos, act_id)


# ------------------------------------------------------------------ 分支
async def branch_from(
    repos: TimelineRepos,
    act_id: str,
    *,
    name: str | None = None,
    force: bool = False,
    policy: ParallelLimitPolicy | None = None,
) -> Branch:
    a = await get_act(repos, act_id)
    if a.status != "committed":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_COMMITTED, "只能从已定稿的幕开平行线")
    await _check_parallel(repos, a.channel_id, policy or FixedParallelLimit(), force)
    return await _new_branch(repos, a.channel_id, tip=a.id, name=name or f"自{act_no_zh(a.depth)}")


async def _new_branch(repos: TimelineRepos, channel_id: str, *, tip: str | None, name: str) -> Branch:
    name = await _unique_name(repos, channel_id, name)
    now = repos.clock.now()
    b = Branch(
        id=new_branch_id(),
        channel_id=channel_id,
        name=name,
        tip_act_id=tip,
        forked_from_act_id=tip,
        created_at=now,
        updated_at=now,
    )
    await repos.branches.add(b)
    repos.collect(BranchCreated(channel_id=channel_id, branch_id=b.id, forked_from_act_id=tip))
    logger.info("branch created id=%s channel=%s from=%s name=%r", b.id, channel_id, tip, name)
    return b


async def _unique_name(repos: TimelineRepos, channel_id: str, name: str) -> str:
    existing = {b.name for b in await repos.branches.by_channel(channel_id)}
    if name not in existing:
        return name
    i = 2
    while f"{name} {i}" in existing:
        i += 1
    return f"{name} {i}"


async def redraft(
    repos: TimelineRepos,
    act_id: str,
    *,
    name: str | None = None,
    force: bool = False,
    policy: ParallelLimitPolicy | None = None,
) -> tuple[Branch, Act]:
    """回到这里换一条路：新分支 tip = X.parent，草稿 depth = X.depth（首幕产生第二个根，D-037）。"""
    a = await get_act(repos, act_id)
    if a.status != "committed":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_COMMITTED, "只能对已定稿的幕换一条路")
    await _check_parallel(repos, a.channel_id, policy or FixedParallelLimit(), force)
    label = a.title or act_no_zh(a.depth)
    b = await _new_branch(repos, a.channel_id, tip=a.parent_act_id, name=name or f"{label} · 另一种可能")
    draft = await open_draft(repos, b.id, title=a.title, scene=a.scene, force=True, policy=policy)
    logger.info("redraft act=%s → branch=%s draft=%s", act_id, b.id, draft.id)
    return b, draft


async def set_canon(repos: TimelineRepos, channel_id: str, branch_id: str) -> Timeline:
    b = await get_branch(repos, branch_id)
    if b.channel_id != channel_id:
        raise ValidationError("这条线不属于这部剧本")
    t = await get_timeline(repos, channel_id)
    t = replace(t, canon_branch_id=b.id)
    await repos.timelines.save(t)
    if b.status == "abandoned":
        await repos.branches.save(replace(b, status="active", updated_at=repos.clock.now()))
    repos.collect(CanonChanged(channel_id=channel_id, branch_id=b.id))
    logger.info("canon changed channel=%s branch=%s", channel_id, b.id)
    return t


async def update_branch(
    repos: TimelineRepos,
    branch_id: str,
    *,
    name: str | None = None,
    status: str | None = None,
    force: bool = False,
    policy: ParallelLimitPolicy | None = None,
) -> Branch:
    b = await get_branch(repos, branch_id)
    if name is not None:
        name = name.strip()
        if not name:
            raise ValidationError("平行线需要一个名字")
        if any(o.name == name and o.id != b.id for o in await repos.branches.by_channel(b.channel_id)):
            raise ValidationError("同一部剧本里已经有这个名字的线")
        b = replace(b, name=name)
    if status is not None and status != b.status:
        if status == "abandoned":
            t = await get_timeline(repos, b.channel_id)
            if t.canon_branch_id == b.id:
                raise ValidationError("先定另一条为正传，再把这条留作番外")
        elif status == "active":
            await _check_parallel(repos, b.channel_id, policy or FixedParallelLimit(), force)
        else:
            raise ValidationError("未知的线状态", {"status": status})
        b = replace(b, status=status)  # type: ignore[arg-type]
    b = replace(b, updated_at=repos.clock.now())
    await repos.branches.save(b)
    repos.collect(BranchUpdated(channel_id=b.channel_id, branch_id=b.id))
    logger.info("branch updated id=%s name=%r status=%s", b.id, b.name, b.status)
    return b


# ------------------------------------------------------------------ 查询
async def lineage(repos: TimelineRepos, act_id: str) -> list[Act]:
    await get_act(repos, act_id)
    return list(await repos.acts.lineage(act_id))


async def branch_lineage(repos: TimelineRepos, branch_id: str, *, committed_only: bool = False) -> list[Act]:
    b = await get_branch(repos, branch_id)
    head = b.tip_act_id if committed_only else (b.draft_act_id or b.tip_act_id)
    return list(await repos.acts.lineage(head)) if head else []


async def fork_point(repos: TimelineRepos, a: str, b: str) -> Act | None:
    la = {x.id: x for x in await repos.acts.lineage(a)}
    lb = {x.id: x for x in await repos.acts.lineage(b)}
    acts = {**la, **lb}
    return _fork_point(acts, a, b)


async def act_at_depth(repos: TimelineRepos, branch_id: str, depth: int) -> Act | None:
    lin = await branch_lineage(repos, branch_id)
    return lin[depth - 1] if 1 <= depth <= len(lin) else None


async def subtree(repos: TimelineRepos, act_id: str) -> list[Act]:
    return list(await repos.acts.subtree(act_id))


async def timeline_structure(repos: TimelineRepos, channel_id: str) -> TimelineStructure:
    t = await get_timeline(repos, channel_id)
    acts = list(await repos.acts.by_channel(channel_id, include_discarded=False))
    roots = [a.id for a in acts if a.parent_act_id is None and a.status == "committed"]
    return TimelineStructure(
        channel_id=channel_id,
        canon_branch_id=t.canon_branch_id,
        root_act_id=t.root_act_id,
        roots=roots,
        branches=list(await repos.branches.by_channel(channel_id)),
        acts=acts,
    )
