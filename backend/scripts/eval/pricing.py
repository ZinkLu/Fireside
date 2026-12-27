"""Exact finite dice distributions. Count outcomes, including ties within a keep pool."""

from collections import Counter
from functools import lru_cache
from math import comb
from operator import ge, gt, le, lt
from pathlib import Path
import re

import yaml
from fireside_dice import DiceError, Term, parse_formula

_COMPARE = {">=": ge, ">": gt, "<=": le, "<": lt}
_INITIATIVE = re.compile(yaml.safe_load(Path(__file__).with_name("cues.yaml").read_bytes())["initiative"], re.I)


@lru_cache(maxsize=128)
def _pool(term: Term):
    if not term.sides:
        return {term.sign * term.count: 1}
    faces = [-1, 0, 1] if term.sides == "F" else list(range(1, term.sides + 1))
    # In descending (kh) or ascending (kl) order, assign each face to some as-yet unassigned dice.
    # Once all kept positions are filled, every lower-ranked face is interchangeable.
    if term.keep == "h":
        faces.reverse()
    states = {(term.count, 0): 1}
    done = Counter()
    for i, face in enumerate(faces):
        left = len(faces) - i - 1
        next_states = Counter()
        for (free, total), ways in states.items():
            slots = term.kept - (term.count - free)
            for n in range(free + 1):
                value = total + term.sign * min(n, slots) * face
                count = ways * comb(free, n)
                if n >= slots:
                    done[value] += count * left ** (free - n)
                elif left:
                    next_states[free - n, value] += count
        states = next_states
    return done


def p_success(formula, target, comparator=">="):
    distribution = {0: 1}
    for term in parse_formula(formula):
        next_totals = Counter()
        for total, count in distribution.items():
            for value, ways in _pool(term).items():
                next_totals[total + value] += count * ways
        distribution = next_totals
    return sum(n for v, n in distribution.items() if _COMPARE[comparator](v, target)) / sum(distribution.values())


def _consistent(terms, faces, value):
    """Older exports can omit faces. If present, check the logged total against the actual keep selection."""
    if not faces:
        return True
    total = offset = 0
    for term in terms:
        if term.sides:
            pool = faces[offset : offset + term.count]
            offset += term.count
            lo, hi = (-1, 1) if term.sides == "F" else (1, term.sides)
            if any(not lo <= face <= hi for face in pool):
                return False
            total += term.sign * sum(term.select(pool))
        else:
            total += term.sign * term.count
    return len(faces) == offset and total == value


def pricing(events, *, tiered_seq=None):
    rolls, d20, matches = [], [], []
    for e in events:
        detail = e.get("detail") or {}
        roll = detail.get("roll")
        if not roll:
            continue
        formula, target = roll.get("formula", ""), roll.get("target")
        comparator = roll.get("comparator") or ">="
        row = dict(seq=e["seq"], formula=formula, p_success=None, verdict_match=None)
        try:
            terms = parse_formula(formula)
            initiative = _INITIATIVE.search(f"{roll.get('reason')} {roll.get('basis')}")
            if e["seq"] == tiered_seq:
                row["tiered"] = True
            elif any(t.sides == 20 for t in terms) and not (
                initiative or roll.get("combat") or (detail.get("mechanics") or {}).get("combat")
            ):
                d20.append(target is None)
            if target is not None and comparator in _COMPARE:
                row["p_success"] = p_success(formula, target, comparator)
                if roll.get("value") is not None and roll.get("success") is not None:
                    verdict = _COMPARE[comparator](roll["value"], target)
                    row["verdict_match"] = verdict == roll["success"] and _consistent(
                        terms, roll.get("dice"), roll["value"]
                    )
                matches.append(row["verdict_match"])
        except DiceError:
            row["invalid"] = True
        rolls.append(row)
    return {"rolls": rolls, "targetless_d20": d20, "verdict_match": matches}
