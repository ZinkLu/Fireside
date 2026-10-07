"""timeline 用例（04-timeline.md §3.2 / §4）。``TimelineService`` 的仓储由容器注入，不自己开事务。"""

from __future__ import annotations

import logging
from dataclasses import replace

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import (
    ActCommitted,
    ActDiscarded,
    ActOpened,
    BranchCreated,
    BranchUpdated,
    CanonChanged,
    EventCollector,
)
from fireside_kernel.ids import ActId, BranchId, ChannelId, new_act_id, new_branch_id
from fireside_kernel.text import act_no_zh

from fireside_timeline.domain.model import Act, Branch, Scene, Timeline, TimelineStructure
from fireside_timeline.domain.ports import (
    ActRepository,
    BranchRepository,
    FixedParallelLimit,
    ParallelLimitPolicy,
    TimelineRepository,
)
from fireside_timeline.domain.tree import fork_point as _fork_point

logger = logging.getLogger(__name__)

CANON_NAME = "正传"


class TimelineService(BaseService):
    """幕树、平行线、正传的用例。"""

    acts: ActRepository
    branches: BranchRepository
    clock: Clock
    timelines: TimelineRepository
    collector: EventCollector

    # -------------------------------------------------------------- 读取辅助
    async def get_act(self, act_id: ActId) -> Act:
        a = await self.acts.get(act_id)
        if a is None:
            raise NotFound("act", act_id)
        return a

    async def get_branch(self, branch_id: BranchId) -> Branch:
        b = await self.branches.get(branch_id)
        if b is None:
            raise NotFound("branch", branch_id)
        return b

    async def get_timeline(self, channel_id: ChannelId) -> Timeline:
        t = await self.timelines.get(channel_id)
        if t is None:
            raise NotFound("timeline", channel_id)
        return t

    async def head_act_id(self, branch_id: BranchId) -> ActId | None:
        """分支的"当前幕"：草稿 ?? tip。"""
        b = await self.get_branch(branch_id)
        return b.draft_act_id or b.tip_act_id

    # -------------------------------------------------------------- 建立
    async def ensure_timeline(self, channel_id: ChannelId) -> Timeline:
        """建 Branch(name=正传, tip=null) 并设为 canon；幂等。"""
        t = await self.timelines.get(channel_id)
        if t is not None:
            return t
        now = self.clock.now()
        b = Branch(id=new_branch_id(), channel_id=channel_id, name=CANON_NAME, created_at=now, updated_at=now)
        await self.branches.add(b)
        t = Timeline(channel_id=channel_id, canon_branch_id=b.id)
        await self.timelines.add(t)
        self.collector.collect(BranchCreated(channel_id=channel_id, branch_id=b.id))
        logger.info("timeline ensured channel=%s canon=%s", channel_id, b.id)
        return t

    async def _check_parallel(self, channel_id: ChannelId, policy: ParallelLimitPolicy, force: bool) -> None:
        n = await self.branches.count_active(channel_id)
        lim = await policy.limit_for(channel_id)
        if n >= lim and not force:
            logger.info("parallel limit reached channel=%s active=%d limit=%d", channel_id, n, lim)
            raise PreconditionFailed(ErrorCode.E_PARALLEL_LIMIT, f"已经有 {n} 条线在推进", {"active": n, "limit": lim})

    # -------------------------------------------------------------- 草稿
    async def open_draft(
        self,
        branch_id: BranchId,
        *,
        title: str | None = None,
        scene: Scene | None = None,
        force: bool = False,
        reason: str = "rehearsal",
        policy: ParallelLimitPolicy | None = None,
    ) -> Act:
        b = await self.get_branch(branch_id)
        if b.draft_act_id:
            raise PreconditionFailed(ErrorCode.E_DRAFT_EXISTS, "这条线已经有一幕草稿", {"draft_act_id": b.draft_act_id})
        if b.status == "abandoned":
            await self._check_parallel(b.channel_id, policy or FixedParallelLimit(), force)
            b = replace(b, status="active", updated_at=self.clock.now())
            await self.branches.save(b)
            logger.info("branch reactivated by open_draft id=%s", b.id)
        tip = await self.acts.get(b.tip_act_id) if b.tip_act_id else None
        act = Act(
            id=new_act_id(),
            channel_id=b.channel_id,
            parent_act_id=tip.id if tip else None,
            depth=(tip.depth + 1) if tip else 1,
            branch_id=b.id,
            status="draft",
            title=title,
            scene=scene,
            created_at=self.clock.now(),
        )
        await self.acts.add(act)
        if not await self.branches.set_draft(b.id, act.id, expected=None):
            raise PreconditionFailed(ErrorCode.E_DRAFT_EXISTS, "这条线已经有一幕草稿")
        self.collector.collect(ActOpened(channel_id=b.channel_id, branch_id=b.id, act_id=act.id, reason=reason))
        logger.info("draft opened act=%s branch=%s depth=%d reason=%s", act.id, b.id, act.depth, reason)
        return act

    async def update_draft_meta(self, act_id: ActId, *, title: str | None = None, scene: Scene | None = None) -> Act:
        a = await self.get_act(act_id)
        if a.status != "draft":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
        return await self.acts.update_draft_meta(
            act_id, title=title if title is not None else a.title, scene=scene if scene is not None else a.scene
        )

    async def commit_check(self, act_id: ActId) -> Act:
        """结构前置，快速失败、不留副作用。"""
        a = await self.get_act(act_id)
        if a.status != "draft":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿或弃掉了")
        b = await self.get_branch(a.branch_id)
        if b.tip_act_id != a.parent_act_id:
            raise PreconditionFailed(ErrorCode.E_TIP_MOVED, "这一幕所在的平行线已经往前走了，请回到最新一幕")
        if b.draft_act_id != a.id:
            raise PreconditionFailed(ErrorCode.E_INTERNAL, "draft pointer mismatch", {"branch_id": b.id})
        return a

    async def commit_apply(self, act_id: ActId) -> Act:
        a = await self.commit_check(act_id)
        ok = await self.branches.advance_tip(
            a.branch_id, expected_tip=a.parent_act_id, new_tip=a.id, expected_draft=a.id
        )
        if not ok:
            raise PreconditionFailed(ErrorCode.E_TIP_MOVED, "这一幕所在的平行线已经往前走了")
        if not await self.acts.mark_committed(a.id, self.clock.now()):
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "这一幕已经定稿")
        t = await self.timelines.get(a.channel_id)
        if t is not None and a.parent_act_id is None and t.root_act_id is None:
            await self.timelines.save(replace(t, root_act_id=a.id))
        self.collector.collect(ActCommitted(channel_id=a.channel_id, branch_id=a.branch_id, act_id=a.id))
        logger.info("act committed act=%s branch=%s depth=%d", a.id, a.branch_id, a.depth)
        return await self.get_act(act_id)

    async def discard(self, act_id: ActId) -> Act:
        a = await self.get_act(act_id)
        if a.status != "draft":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_DRAFT, "只有草稿可以弃掉")
        await self.acts.mark_discarded(a.id)
        await self.branches.set_draft(a.branch_id, None, expected=a.id)
        self.collector.collect(ActDiscarded(channel_id=a.channel_id, branch_id=a.branch_id, act_id=a.id))
        logger.info("draft discarded act=%s", a.id)
        return await self.get_act(act_id)

    # -------------------------------------------------------------- 分支
    async def branch_from(
        self,
        act_id: ActId,
        *,
        name: str | None = None,
        force: bool = False,
        policy: ParallelLimitPolicy | None = None,
    ) -> Branch:
        a = await self.get_act(act_id)
        if a.status != "committed":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_COMMITTED, "只能从已定稿的幕开平行线")
        await self._check_parallel(a.channel_id, policy or FixedParallelLimit(), force)
        return await self._new_branch(a.channel_id, tip=a.id, name=name or f"自{act_no_zh(a.depth)}")

    async def _new_branch(self, channel_id: ChannelId, *, tip: ActId | None, name: str) -> Branch:
        name = await self._unique_name(channel_id, name)
        now = self.clock.now()
        b = Branch(
            id=new_branch_id(),
            channel_id=channel_id,
            name=name,
            tip_act_id=tip,
            forked_from_act_id=tip,
            created_at=now,
            updated_at=now,
        )
        await self.branches.add(b)
        self.collector.collect(BranchCreated(channel_id=channel_id, branch_id=b.id, forked_from_act_id=tip))
        logger.info("branch created id=%s channel=%s from=%s name=%r", b.id, channel_id, tip, name)
        return b

    async def _unique_name(self, channel_id: ChannelId, name: str) -> str:
        existing = {b.name for b in await self.branches.by_channel(channel_id)}
        if name not in existing:
            return name
        i = 2
        while f"{name} {i}" in existing:
            i += 1
        return f"{name} {i}"

    async def redraft(
        self,
        act_id: ActId,
        *,
        name: str | None = None,
        force: bool = False,
        policy: ParallelLimitPolicy | None = None,
    ) -> tuple[Branch, Act]:
        """回到这里换一条路：新分支 tip = X.parent，草稿 depth = X.depth（首幕产生第二个根，D-037）。"""
        a = await self.get_act(act_id)
        if a.status != "committed":
            raise PreconditionFailed(ErrorCode.E_ACT_NOT_COMMITTED, "只能对已定稿的幕换一条路")
        await self._check_parallel(a.channel_id, policy or FixedParallelLimit(), force)
        label = a.title or act_no_zh(a.depth)
        b = await self._new_branch(a.channel_id, tip=a.parent_act_id, name=name or f"{label} · 另一种可能")
        draft = await self.open_draft(b.id, title=a.title, scene=a.scene, force=True, policy=policy)
        logger.info("redraft act=%s → branch=%s draft=%s", act_id, b.id, draft.id)
        return b, draft

    async def set_canon(self, channel_id: ChannelId, branch_id: BranchId) -> Timeline:
        b = await self.get_branch(branch_id)
        if b.channel_id != channel_id:
            raise ValidationError("这条线不属于这部剧本")
        t = await self.get_timeline(channel_id)
        t = replace(t, canon_branch_id=b.id)
        await self.timelines.save(t)
        if b.status == "abandoned":
            await self.branches.save(replace(b, status="active", updated_at=self.clock.now()))
        self.collector.collect(CanonChanged(channel_id=channel_id, branch_id=b.id))
        logger.info("canon changed channel=%s branch=%s", channel_id, b.id)
        return t

    async def update_branch(
        self,
        branch_id: BranchId,
        *,
        name: str | None = None,
        status: str | None = None,
        force: bool = False,
        policy: ParallelLimitPolicy | None = None,
    ) -> Branch:
        b = await self.get_branch(branch_id)
        if name is not None:
            name = name.strip()
            if not name:
                raise ValidationError("平行线需要一个名字")
            if any(o.name == name and o.id != b.id for o in await self.branches.by_channel(b.channel_id)):
                raise ValidationError("同一部剧本里已经有这个名字的线")
            b = replace(b, name=name)
        if status is not None and status != b.status:
            if status == "abandoned":
                t = await self.get_timeline(b.channel_id)
                if t.canon_branch_id == b.id:
                    raise ValidationError("先定另一条为正传，再把这条留作番外")
            elif status == "active":
                await self._check_parallel(b.channel_id, policy or FixedParallelLimit(), force)
            else:
                raise ValidationError("未知的线状态", {"status": status})
            b = replace(b, status=status)  # type: ignore[arg-type]
        b = replace(b, updated_at=self.clock.now())
        await self.branches.save(b)
        self.collector.collect(BranchUpdated(channel_id=b.channel_id, branch_id=b.id))
        logger.info("branch updated id=%s name=%r status=%s", b.id, b.name, b.status)
        return b

    # -------------------------------------------------------------- 查询
    async def lineage(self, act_id: ActId) -> list[Act]:
        await self.get_act(act_id)
        return list(await self.acts.lineage(act_id))

    async def branch_lineage(self, branch_id: BranchId, *, committed_only: bool = False) -> list[Act]:
        b = await self.get_branch(branch_id)
        head = b.tip_act_id if committed_only else (b.draft_act_id or b.tip_act_id)
        return list(await self.acts.lineage(head)) if head else []

    async def fork_point(self, a: ActId, b: ActId) -> Act | None:
        la = {x.id: x for x in await self.acts.lineage(a)}
        lb = {x.id: x for x in await self.acts.lineage(b)}
        acts = {**la, **lb}
        return _fork_point(acts, a, b)

    async def act_at_depth(self, branch_id: BranchId, depth: int) -> Act | None:
        lin = await self.branch_lineage(branch_id)
        return lin[depth - 1] if 1 <= depth <= len(lin) else None

    async def subtree(self, act_id: ActId) -> list[Act]:
        return list(await self.acts.subtree(act_id))

    async def timeline_structure(self, channel_id: ChannelId) -> TimelineStructure:
        t = await self.get_timeline(channel_id)
        acts = list(await self.acts.by_channel(channel_id, include_discarded=False))
        roots = [a.id for a in acts if a.parent_act_id is None and a.status == "committed"]
        return TimelineStructure(
            channel_id=channel_id,
            canon_branch_id=t.canon_branch_id,
            root_act_id=t.root_act_id,
            roots=roots,
            branches=list(await self.branches.by_channel(channel_id)),
            acts=acts,
        )
