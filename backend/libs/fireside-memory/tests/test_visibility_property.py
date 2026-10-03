"""T-MEM-02 / V-1a / V-10b：随机拓扑属性测试（以固定种子的随机生成器代替 hypothesis，离线可复现）。

断言（对每个席位 S、若干幕 X，原文拼接替身）：
  - S 不在私聊成员中 ⇒ 该私聊哨兵不出现；
  - 幕前指令只对其对象可见；
  - S 不在场的幕，主公屏哨兵不出现；
  - 正样本：S 在私聊成员中 ⇒ 该私聊哨兵出现（防"全过滤"假阳性）。
"""

from __future__ import annotations

import random

import pytest

NAMES = ["甲", "乙", "丙", "丁", "戊", "己"]


async def _gen(seed: int, story_factory):
    rng = random.Random(seed)
    names = [f"{n}{seed}号" for n in NAMES[: rng.randint(3, 6)]]
    s = await story_factory(names)
    acts: list[dict] = []
    n_acts = rng.randint(4, 7)
    fork_at = rng.randint(1, n_acts - 1) if rng.random() < 0.5 else None
    branch = s.branch_id

    async def play(act_no: int, branch_id: str, tag: str) -> dict:
        present = rng.sample(names, rng.randint(2, len(names)))
        a = await s.open_act(present=present, branch_id=branch_id)
        info = {"act": a, "present": set(present), "main": [], "privs": {}, "dirs": {}}
        for k in range(rng.randint(2, 6)):
            sent = f"⟦MAIN-{tag}{act_no}-{k}⟧"
            await s.say(a, rng.choice(present), sent)
            info["main"].append(sent)
        for p in range(rng.randint(0, 2)):
            if len(present) < 2:
                break
            members = rng.sample(present, min(len(present), rng.choice([2, 3])))
            sub = await s.private(a, members)
            sents = []
            for k in range(rng.randint(1, 4)):
                sent = f"⟦PRIV-{tag}{act_no}-{p}-{k}⟧"
                await s.say(a, rng.choice(members), sent, sub=sub)
                sents.append(sent)
            info["privs"][sub] = (set(members), sents)
        for who in present:
            if rng.random() < 0.5:
                sent = f"⟦DIR-{tag}{act_no}-{who}⟧"
                await s.direct(a, who, sent)
                info["dirs"][who] = sent
        return info

    for i in range(1, n_acts + 1):
        info = await play(i, branch, "A")
        acts.append(info)
        await s.commit(info["act"])
    side: list[dict] = []
    if fork_at is not None:
        b = await s.branch_from(acts[fork_at - 1]["act"])
        info = await play(fork_at + 1, b, "B")
        side.append(info)
        await s.commit(info["act"])
    return s, names, acts, side, fork_at


def _check(text: str, who: str, history: list[dict]) -> None:
    for info in history:
        for sent in info["main"]:
            if who not in info["present"]:
                assert sent not in text, (who, sent)
            else:
                assert sent in text, (who, sent)
        for members, sents in info["privs"].values():
            for sent in sents:
                if who in members:
                    assert sent in text, (who, sent)  # 正样本
                else:
                    assert sent not in text, (who, sent)
        for target, sent in info["dirs"].items():
            if target == who:
                assert sent in text, (who, sent)
            else:
                assert sent not in text, (who, sent)


@pytest.mark.parametrize("seed", list(range(12)))
async def test_random_topology_visibility(seed, story_factory, helpers):
    s, names, acts, side, fork_at = await _gen(seed, story_factory)
    svc, _ = await helpers.make_service(s.env)
    u = s.repos
    for k in sorted({1, len(acts) // 2 + 1, len(acts)}):
        history = acts[:k]
        for who in names:
            ctx = await svc.hydrate(s.seats[who], history[-1]["act"], None, helpers.BIG, helpers.ATTR)
            _check(ctx.as_text(), who, history)
    if side:
        history = acts[:fork_at] + side
        for who in names:
            ctx = await svc.hydrate(s.seats[who], side[-1]["act"], None, helpers.BIG, helpers.ATTR)
            text = ctx.as_text()
            _check(text, who, history)
            for info in acts[fork_at:]:  # 另一条线分岔后的内容不得出现
                for sent in info["main"]:
                    assert sent not in text
