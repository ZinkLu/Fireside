import random

import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_store.testing import make_env, seed
from fireside_timeline.application import service as tl
from fireside_timeline.domain.ports import FixedParallelLimit
from fireside_timeline.domain.tree import check_invariants


async def _commit(u, act_id):
    await tl.commit_apply(u, act_id)


async def test_open_commit_and_draft_exists(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env, open_act=False)
    async with env.write() as u:
        a1 = await tl.open_draft(u, s.branch_id)
        assert a1.depth == 1 and a1.parent_act_id is None
        with pytest.raises(DomainError) as ei:
            await tl.open_draft(u, s.branch_id)
        assert ei.value.code == ErrorCode.E_DRAFT_EXISTS
        await _commit(u, a1.id)
        a2 = await tl.open_draft(u, s.branch_id)
        assert a2.parent_act_id == a1.id and a2.depth == 2
    async with env.write() as u:
        await _commit(u, a2.id)
        with pytest.raises(DomainError) as ei:
            await tl.commit_apply(u, a2.id)
        assert ei.value.code == ErrorCode.E_ACT_NOT_DRAFT


async def test_branch_redraft_canon_and_limit(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env, open_act=False)
    async with env.write() as u:
        ids = []
        for _ in range(3):
            a = await tl.open_draft(u, s.branch_id)
            await _commit(u, a.id)
            ids.append(a.id)
        b = await tl.branch_from(u, ids[1])
        assert b.tip_act_id == ids[1]
        with pytest.raises(DomainError) as ei:
            await tl.branch_from(u, ids[0], policy=FixedParallelLimit(2))
        assert ei.value.code == ErrorCode.E_PARALLEL_LIMIT
        b2, d2 = await tl.redraft(u, ids[2], force=True)
        assert d2.depth == 3 and d2.parent_act_id == ids[1]
        b3, d3 = await tl.redraft(u, ids[0], force=True)
        assert d3.parent_act_id is None  # 第二个根
        x = await tl.open_draft(u, b.id)
        await _commit(u, x.id)
        assert (await tl.fork_point(u, ids[2], x.id)).id == ids[1]
        await tl.set_canon(u, s.channel_id, b.id)
        with pytest.raises(DomainError):
            await tl.update_branch(u, b.id, status="abandoned")
        st = await tl.timeline_structure(u, s.channel_id)
        acts = {a.id: a for a in await u.acts.by_channel(s.channel_id, include_discarded=True)}
        assert check_invariants(acts, st.branches, st.canon_branch_id) == []


async def test_random_operations_keep_invariants(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env, open_act=False)
    rng = random.Random(7)
    async with env.write() as u:
        for _ in range(120):
            branches = list(await u.branches.by_channel(s.channel_id))
            b = rng.choice(branches)
            op = rng.choice(["open", "commit", "discard", "branch", "redraft"])
            try:
                if op == "open":
                    await tl.open_draft(u, b.id, force=True)
                elif op == "commit" and b.draft_act_id:
                    await _commit(u, b.draft_act_id)
                elif op == "discard" and b.draft_act_id:
                    await tl.discard(u, b.draft_act_id)
                elif op == "branch" and b.tip_act_id:
                    await tl.branch_from(u, b.tip_act_id, force=True)
                elif op == "redraft" and b.tip_act_id:
                    await tl.redraft(u, b.tip_act_id, force=True)
            except DomainError as e:
                assert e.code in (ErrorCode.E_DRAFT_EXISTS,)
        st = await tl.timeline_structure(u, s.channel_id)
        acts = {a.id: a for a in await u.acts.by_channel(s.channel_id, include_discarded=True)}
        assert check_invariants(acts, st.branches, st.canon_branch_id) == []
        for a in acts.values():
            lin = await u.acts.lineage_ids(a.id)
            assert lin[-1] == a.id and len(lin) == a.depth


async def test_trigger_blocks_committed_act_update_and_tip_backward(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env, open_act=False)
    async with env.write() as u:
        a1 = await tl.open_draft(u, s.branch_id)
        await _commit(u, a1.id)
        a2 = await tl.open_draft(u, s.branch_id)
        await _commit(u, a2.id)
    async with env.write() as u:
        with pytest.raises(DomainError) as ei:
            await env.sql("UPDATE acts SET title='x' WHERE id=?", (a1.id,))
        assert ei.value.code == ErrorCode.E_ACT_NOT_DRAFT

    class _Rollback(Exception):
        pass

    with pytest.raises(_Rollback):  # 写成功后主动回滚：null 允许（防御），但不留在库里
        async with env.write():
            await env.sql("UPDATE branches SET tip_act_id=NULL WHERE id=?", (s.branch_id,))
            raise _Rollback
