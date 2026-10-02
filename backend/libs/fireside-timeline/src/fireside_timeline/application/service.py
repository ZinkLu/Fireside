"""timeline 用例（04-timeline.md §3.2 / §4）。全部以 ``uow`` 为第一参数，不自己开事务。"""

from __future__ import annotations

import logging
from dataclasses import replace

from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import ActCommitted, ActDiscarded, ActOpened, BranchCreated, BranchUpdated, CanonChanged
from fireside_kernel.ids import new_act_id, new_branch_id
from fireside_kernel.text import act_no_zh

from fireside_timeline.domain.model import Act, Branch, Scene, Timeline, TimelineStructure
from fireside_timeline.domain.ports import FixedParallelLimit, ParallelLimitPolicy, TimelineUow
from fireside_timeline.domain.tree import fork_point as _fork_point

logger = logging.getLogger(__name__)

CANON_NAME = "正传"


# ------------------------------------------------------------------ 读取辅助
def get_act(uow: TimelineUow, act_id: str) -> Act:
    a = uow.acts.get(act_id)
    if a is None:
        raise NotFound("act", act_id)
    return a


def get_branch(uow: TimelineUow, branch_id: str) -> Branch:
    b = uow.branches.get(branch_id)
    if b is None:
        raise NotFound("branch", branch_id)
    return b


def get_timeline(uow: TimelineUow, channel_id: str) -> Timeline:
    t = uow.timelines.get(channel_id)
    if t is None:
        raise NotFound("timeline", channel_id)
    return t


def head_act_id(uow: TimelineUow, branch_id: str) -> str | None:
    """分支的"当前幕"：草稿 ?? tip。"""
    b = get_branch(uow, branch_id)
    return b.draft_act_id or b.tip_act_id


# ------------------------------------------------------------------ 建立
def ensure_timeline(uow: TimelineUow, channel_id: str) -> Timeline:
    """建 Branch(name=正传, tip=null) 并设为 canon；幂等。"""
    t = uow.timelines.get(channel_id)
    if t is not None:
        return t
    now = uow.clock.now()
    b = Branch(id=new_branch_id(), channel_id=channel_id, name=CANON_NAME, created_at=now, updated_at=now)
    uow.branches.add(b)
    t = Timeline(channel_id=channel_id, canon_branch_id=b.id)
    uow.timelines.add(t)
    uow.collect(BranchCreated(channel_id=channel_id, branch_id=b.id))
    logger.info("timeline ensured channel=%s canon=%s", channel_id, b.id)
    return t


def _check_parallel(uow: TimelineUow, channel_id: str, policy: ParallelLimitPolicy, force: bool) -> None:
    n = uow.branches.count_active(channel_id)
    lim = policy.limit_for(channel_id)
    if n >= lim and not force:
        logger.info("parallel limit reached channel=%s active=%d limit=%d", channel_id, n, lim)
        raise PreconditionFailed(ErrorCode.E_PARALLEL_LIMIT, f"已经有 {n} 条线在推进", {"active": n, "limit": lim})


# ------------------------------------------------------------------ 草稿
def open_draft(
    uow: TimelineUow,
    branch_id: str,
    *,
    title: str | None = None,
    scene: Scene | None = None,
    force: bool = False,
    reason: str = "rehearsal",
    policy: ParallelLimitPolicy | None = None,
) -> Act:
    b = get_branch(uow, branch_id)
    if b.draft_act_id:
        raise PreconditionFailed(ErrorCode.E_DRAFT_EXISTS, "这条线已经有一幕草稿", {"draft_act_id": b.draft_act_id})
    if b.status == "abandoned":
        _check_parallel(uow, b.channel_id, policy or FixedParallelLimit(), force)
        b = replace(b, status="active", updated_at=uow.clock.now())
        uow.branches.save(b)
        logger.info("branch reactivated by open_draft id=%s", b.id)
    tip = uow.acts.get(b.tip_act_id) if b.tip_act_id else None
    act = Act(
        id=new_act_id(),
        channel_id=b.channel_id,
        parent_act_id=tip.id if tip else None,
        depth=(tip.depth + 1) if tip else 1,
        branch_id=b.id,
        status="draft",
        title=title,
        scene=scene,
        created_at=uow.clock.now(),
    )
    uow.acts.add(act)
    if not uow.branches.set_draft(b.id, act.id, expected=None):
        raise PreconditionFailed(ErrorCode.E_DRAFT_EXISTS, "这条线已经有一幕草稿")
    uow.collect(ActOpened(channel_id=b.channel_id, branch_id=b.id, act_id=act.id, reason=reason))
    logger.info("draft opened act=%s branch=%s depth=%d reason=%s", act.id, b.id, act.depth, reason)
    return act


def update_draft_meta(uow: TimelineUow, act_id: str, *, title: str | None = None, scene: Scene | None = None) -> Act:
    a = get_act(uow, act_id)
    if a.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
    return uow.acts.update_draft_meta(
        act_id, title=title if title is not None else a.title, scene=scene if scene is not None else a.scene
    )


def commit_check(uow: TimelineUow, act_id: str) -> Act:
    """结构前置，快速失败、不留副作用。"""
    a = get_act(uow, act_id)
    if a.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿或弃掉了")
    b = get_branch(uow, a.branch_id)
    if b.tip_act_id != a.parent_act_id:
        raise PreconditionFailed(ErrorCode.E_TIP_MOVED, "这一幕所在的平行线已经往前走了，请回到最新一幕")
    if b.draft_act_id != a.id:
        raise PreconditionFailed(ErrorCode.E_INTERNAL, "draft pointer mismatch", {"branch_id": b.id})
    return a


def commit_apply(uow: TimelineUow, act_id: str) -> Act:
    a = commit_check(uow, act_id)
    ok = uow.branches.advance_tip(a.branch_id, expected_tip=a.parent_act_id, new_tip=a.id, expected_draft=a.id)
    if not ok:
        raise PreconditionFailed(ErrorCode.E_TIP_MOVED, "这一幕所在的平行线已经往前走了")
    if not uow.acts.mark_committed(a.id, uow.clock.now()):
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
    t = uow.timelines.get(a.channel_id)
    if t is not None and a.parent_act_id is None and t.root_act_id is None:
        uow.timelines.save(replace(t, root_act_id=a.id))
    uow.collect(ActCommitted(channel_id=a.channel_id, branch_id=a.branch_id, act_id=a.id))
    logger.info("act committed act=%s branch=%s depth=%d", a.id, a.branch_id, a.depth)
    return get_act(uow, act_id)


def discard(uow: TimelineUow, act_id: str) -> Act:
    a = get_act(uow, act_id)
    if a.status != "draft":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "只有草稿可以弃掉")
    uow.acts.mark_discarded(a.id)
    uow.branches.set_draft(a.branch_id, None, expected=a.id)
    uow.collect(ActDiscarded(channel_id=a.channel_id, branch_id=a.branch_id, act_id=a.id))
    logger.info("draft discarded act=%s", a.id)
    return get_act(uow, act_id)


# ------------------------------------------------------------------ 分支
def branch_from(
    uow: TimelineUow,
    act_id: str,
    *,
    name: str | None = None,
    force: bool = False,
    policy: ParallelLimitPolicy | None = None,
) -> Branch:
    a = get_act(uow, act_id)
    if a.status != "committed":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_COMMITTED, "只能从已定稿的幕开平行线")
    _check_parallel(uow, a.channel_id, policy or FixedParallelLimit(), force)
    return _new_branch(uow, a.channel_id, tip=a.id, name=name or f"自{act_no_zh(a.depth)}")


def _new_branch(uow: TimelineUow, channel_id: str, *, tip: str | None, name: str) -> Branch:
    name = _unique_name(uow, channel_id, name)
    now = uow.clock.now()
    b = Branch(
        id=new_branch_id(),
        channel_id=channel_id,
        name=name,
        tip_act_id=tip,
        forked_from_act_id=tip,
        created_at=now,
        updated_at=now,
    )
    uow.branches.add(b)
    uow.collect(BranchCreated(channel_id=channel_id, branch_id=b.id, forked_from_act_id=tip))
    logger.info("branch created id=%s channel=%s from=%s name=%r", b.id, channel_id, tip, name)
    return b


def _unique_name(uow: TimelineUow, channel_id: str, name: str) -> str:
    existing = {b.name for b in uow.branches.by_channel(channel_id)}
    if name not in existing:
        return name
    i = 2
    while f"{name} {i}" in existing:
        i += 1
    return f"{name} {i}"


def redraft(
    uow: TimelineUow,
    act_id: str,
    *,
    name: str | None = None,
    force: bool = False,
    policy: ParallelLimitPolicy | None = None,
) -> tuple[Branch, Act]:
    """回到这里换一条路：新分支 tip = X.parent，草稿 depth = X.depth（首幕产生第二个根，D-037）。"""
    a = get_act(uow, act_id)
    if a.status != "committed":
        raise PreconditionFailed(ErrorCode.E_ACT_NOT_COMMITTED, "只能对已定稿的幕换一条路")
    _check_parallel(uow, a.channel_id, policy or FixedParallelLimit(), force)
    label = a.title or act_no_zh(a.depth)
    b = _new_branch(uow, a.channel_id, tip=a.parent_act_id, name=name or f"{label} · 另一种可能")
    draft = open_draft(uow, b.id, title=a.title, scene=a.scene, force=True, policy=policy)
    logger.info("redraft act=%s → branch=%s draft=%s", act_id, b.id, draft.id)
    return b, draft


def set_canon(uow: TimelineUow, channel_id: str, branch_id: str) -> Timeline:
    b = get_branch(uow, branch_id)
    if b.channel_id != channel_id:
        raise ValidationError("这条线不属于这部剧本")
    t = get_timeline(uow, channel_id)
    t = replace(t, canon_branch_id=b.id)
    uow.timelines.save(t)
    if b.status == "abandoned":
        uow.branches.save(replace(b, status="active", updated_at=uow.clock.now()))
    uow.collect(CanonChanged(channel_id=channel_id, branch_id=b.id))
    logger.info("canon changed channel=%s branch=%s", channel_id, b.id)
    return t


def update_branch(
    uow: TimelineUow,
    branch_id: str,
    *,
    name: str | None = None,
    status: str | None = None,
    force: bool = False,
    policy: ParallelLimitPolicy | None = None,
) -> Branch:
    b = get_branch(uow, branch_id)
    if name is not None:
        name = name.strip()
        if not name:
            raise ValidationError("平行线需要一个名字")
        if any(o.name == name and o.id != b.id for o in uow.branches.by_channel(b.channel_id)):
            raise ValidationError("同一部剧本里已经有这个名字的线")
        b = replace(b, name=name)
    if status is not None and status != b.status:
        if status == "abandoned":
            t = get_timeline(uow, b.channel_id)
            if t.canon_branch_id == b.id:
                raise ValidationError("先定另一条为正传，再把这条留作番外")
        elif status == "active":
            _check_parallel(uow, b.channel_id, policy or FixedParallelLimit(), force)
        else:
            raise ValidationError("未知的线状态", {"status": status})
        b = replace(b, status=status)  # type: ignore[arg-type]
    b = replace(b, updated_at=uow.clock.now())
    uow.branches.save(b)
    uow.collect(BranchUpdated(channel_id=b.channel_id, branch_id=b.id))
    logger.info("branch updated id=%s name=%r status=%s", b.id, b.name, b.status)
    return b


# ------------------------------------------------------------------ 查询
def lineage(uow: TimelineUow, act_id: str) -> list[Act]:
    get_act(uow, act_id)
    return list(uow.acts.lineage(act_id))


def branch_lineage(uow: TimelineUow, branch_id: str, *, committed_only: bool = False) -> list[Act]:
    b = get_branch(uow, branch_id)
    head = b.tip_act_id if committed_only else (b.draft_act_id or b.tip_act_id)
    return list(uow.acts.lineage(head)) if head else []


def fork_point(uow: TimelineUow, a: str, b: str) -> Act | None:
    la = {x.id: x for x in uow.acts.lineage(a)}
    lb = {x.id: x for x in uow.acts.lineage(b)}
    acts = {**la, **lb}
    return _fork_point(acts, a, b)


def act_at_depth(uow: TimelineUow, branch_id: str, depth: int) -> Act | None:
    lin = branch_lineage(uow, branch_id)
    return lin[depth - 1] if 1 <= depth <= len(lin) else None


def subtree(uow: TimelineUow, act_id: str) -> list[Act]:
    return list(uow.acts.subtree(act_id))


def timeline_structure(uow: TimelineUow, channel_id: str) -> TimelineStructure:
    t = get_timeline(uow, channel_id)
    acts = list(uow.acts.by_channel(channel_id, include_discarded=False))
    roots = [a.id for a in acts if a.parent_act_id is None and a.status == "committed"]
    return TimelineStructure(
        channel_id=channel_id,
        canon_branch_id=t.canon_branch_id,
        root_act_id=t.root_act_id,
        roots=roots,
        branches=list(uow.branches.by_channel(channel_id)),
        acts=acts,
    )
