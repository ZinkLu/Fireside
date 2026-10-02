import random

import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_store.testing import make_env, seed
from fireside_timeline.application import service as tl
from fireside_timeline.domain.ports import FixedParallelLimit
from fireside_timeline.domain.tree import check_invariants


def _commit(u, act_id):
    tl.commit_apply(u, act_id)


def test_open_commit_and_draft_exists():
    env = make_env()
    s = seed(env, open_act=False)
    with env.uow() as u:
        a1 = tl.open_draft(u, s.branch_id)
        assert a1.depth == 1 and a1.parent_act_id is None
        with pytest.raises(DomainError) as ei:
            tl.open_draft(u, s.branch_id)
        assert ei.value.code == ErrorCode.E_DRAFT_EXISTS
        _commit(u, a1.id)
        a2 = tl.open_draft(u, s.branch_id)
        assert a2.parent_act_id == a1.id and a2.depth == 2
        u.commit()
    with env.uow() as u:
        _commit(u, a2.id)
        with pytest.raises(DomainError) as ei:
            tl.commit_apply(u, a2.id)
        assert ei.value.code == ErrorCode.E_ACT_NOT_DRAFT
        u.commit()


def test_branch_redraft_canon_and_limit():
    env = make_env()
    s = seed(env, open_act=False)
    with env.uow() as u:
        ids = []
        for _ in range(3):
            a = tl.open_draft(u, s.branch_id)
            _commit(u, a.id)
            ids.append(a.id)
        b = tl.branch_from(u, ids[1])
        assert b.tip_act_id == ids[1]
        with pytest.raises(DomainError) as ei:
            tl.branch_from(u, ids[0], policy=FixedParallelLimit(2))
        assert ei.value.code == ErrorCode.E_PARALLEL_LIMIT
        b2, d2 = tl.redraft(u, ids[2], force=True)
        assert d2.depth == 3 and d2.parent_act_id == ids[1]
        b3, d3 = tl.redraft(u, ids[0], force=True)
        assert d3.parent_act_id is None  # 第二个根
        x = tl.open_draft(u, b.id)
        _commit(u, x.id)
        assert tl.fork_point(u, ids[2], x.id).id == ids[1]
        tl.set_canon(u, s.channel_id, b.id)
        with pytest.raises(DomainError):
            tl.update_branch(u, b.id, status="abandoned")
        st = tl.timeline_structure(u, s.channel_id)
        acts = {a.id: a for a in u.acts.by_channel(s.channel_id, include_discarded=True)}
        assert check_invariants(acts, st.branches, st.canon_branch_id) == []
        u.commit()


def test_random_operations_keep_invariants():
    env = make_env()
    s = seed(env, open_act=False)
    rng = random.Random(7)
    with env.uow() as u:
        for _ in range(120):
            branches = list(u.branches.by_channel(s.channel_id))
            b = rng.choice(branches)
            op = rng.choice(["open", "commit", "discard", "branch", "redraft"])
            try:
                if op == "open":
                    tl.open_draft(u, b.id, force=True)
                elif op == "commit" and b.draft_act_id:
                    _commit(u, b.draft_act_id)
                elif op == "discard" and b.draft_act_id:
                    tl.discard(u, b.draft_act_id)
                elif op == "branch" and b.tip_act_id:
                    tl.branch_from(u, b.tip_act_id, force=True)
                elif op == "redraft" and b.tip_act_id:
                    tl.redraft(u, b.tip_act_id, force=True)
            except DomainError as e:
                assert e.code in (ErrorCode.E_DRAFT_EXISTS,)
        st = tl.timeline_structure(u, s.channel_id)
        acts = {a.id: a for a in u.acts.by_channel(s.channel_id, include_discarded=True)}
        assert check_invariants(acts, st.branches, st.canon_branch_id) == []
        for a in acts.values():
            lin = u.acts.lineage_ids(a.id)
            assert lin[-1] == a.id and len(lin) == a.depth


def test_trigger_blocks_committed_act_update_and_tip_backward():
    env = make_env()
    s = seed(env, open_act=False)
    with env.uow() as u:
        a1 = tl.open_draft(u, s.branch_id)
        _commit(u, a1.id)
        a2 = tl.open_draft(u, s.branch_id)
        _commit(u, a2.id)
        u.commit()
    with env.uow() as u:
        with pytest.raises(DomainError) as ei:
            u.execute("UPDATE acts SET title='x' WHERE id=?", (a1.id,))
        assert ei.value.code == ErrorCode.E_ACT_NOT_DRAFT
    with env.uow() as u:
        u.execute("UPDATE branches SET tip_act_id=NULL WHERE id=?", (s.branch_id,))  # null 允许（防御）
        u.rollback()
