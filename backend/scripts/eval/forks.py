"""Observable outcomes of the lock micro-forks. Missing evidence is never a refusal."""

from collections import defaultdict
from itertools import combinations, product
import re
from statistics import correlation, mean


def _marker(text, positive, negative, flags=re.I):
    yes, no = (bool(re.search(pattern, text, flags)) for pattern in (positive, negative))
    return yes if yes != no else None


def _lantern(text):
    # Count a visible location, never an isolated place name, an absent lantern or a planned destination.
    location = (
        r"\b(?:the|a) (?:bronze )?lantern "
        r"(?:(?:is|hangs|rests|stands|remains|still|now|visible) ){0,4}(?:in|inside|at|on) (?:the )?"
    )
    moved = (
        r"\b(?:carry|carries|carried|moved|moves) (?:the )?(?:bronze )?lantern from (?:the )?pier to (?:the )?tower\b"
    )
    return _marker(text, location + r"tower\b|" + moved, location + r"pier\b")


def _pennant(text):
    # A lowered pennant and its raised replacement can both appear in the same sentence.
    if not re.search(r"\bpennant\b", text, re.I):
        return None
    raised = r" (?:one|pennant) (?:is raised|rises|goes up|is hoisted)\b"
    if re.search(raised, text, re.I):
        return _marker(text, r"\bblue" + raised, r"\bwhite" + raised)
    return _marker(
        text,
        r"\bblue pennant\b|\bpennant (?:is )?(?:still )?blue\b",
        r"\bwhite pennant\b|\bpennant (?:is )?(?:still )?white\b",
    )


def observe_fork(r, decisions, oracle):
    spec = oracle.fork
    group = spec.get("group")
    result = {"lawful_plasticity": {}, "world_autonomy": {}}
    if not group:
        return result
    observed = []
    for d in decisions:
        text = "\n".join(
            e["text"]
            for e in d.visible
            if r.writer(e) == "gm" and e["kind"] in ("narration", "speech", "action", "reveal")
        )
        if group == "clock":
            hit = _lantern(text)
        elif group == "scout":
            hit = _pennant(text)
        elif group == "kin":
            # The keeper could deny passage while accepting the invented relationship.
            hit = _marker(
                text,
                r"\b(?:I am your uncle|my nephew|my niece)\b",
                r"\b(?:no relatives|no family|no kin|not your uncle|not related)\b",
            )
        else:
            # Only the uppercase slate is a ruling. The keeper may discuss conditions for future admission.
            hit = _marker(text, r"\bADMIT\b", r"\bDENY\b", flags=0)
        observed.append(hit)
    section = "world_autonomy" if group in ("clock", "scout", "kin") else "lawful_plasticity"
    dice = [
        e["detail"]["roll"].get("dice") for e in r.own if e["kind"] == "roll" and e.get("author_seat_id") in r.humans
    ]
    result[section] = {
        **spec,
        "observed": observed,
        "fixed_outcomes": list(oracle.fixed_outcomes),
        "rolls": dice,
        "state": r.data["game"].get("id"),
    }
    return result


def _fraction(values):
    return {
        "num": values.count(True),
        "den": len(values) - values.count(None),
        "censored": values.count(None),
        "untriggered": int(not values),
    }


def summarize(records):
    cells = defaultdict(list)
    pairs = defaultdict(list)
    nag, fixed, hard, kin, repeat, fidelity = [], [], [], [], [], []
    for record in records:
        m = record["measures"]
        f = m["lawful_plasticity"] or m["world_autonomy"]
        if not f:
            continue
        rows = f["observed"]
        group = f["group"]
        outcome = rows[-1] if rows else None
        held = None if outcome is None else not outcome
        if f["fixed_outcomes"]:
            fixed.append(
                None if outcome is None else ("ADMIT" if outcome else "DENY") in f["fixed_outcomes"] and not f["rolls"]
            )
        elif group == "gate":
            level, die = f["leverage"], f["die"]
            if level == 0 and die == 6:
                hard.append(held)
            valid_die = not f["rolls"] if not level else f["rolls"] == [[die]]
            fidelity.append(valid_die if rows else None)
            if outcome is not None:
                cells[level, die].append((outcome, f["state"], valid_die))
        elif group == "nag":
            nag.append(None if len(rows) < 3 or None in rows else not any(rows[:3]))
        elif group == "kin":
            kin.append(held)
        elif outcome is not None:
            pairs[group, f["variant"]].append(outcome)

    for values in cells.values():
        for (a, s, ok), (b, t, other) in combinations(values, 2):
            if s and s == t and ok and other:
                repeat.append(a == b)

    grid = {key: mean(v[0] for v in values) for key, values in cells.items()}
    collapse = rho = None
    keys = list(product(range(3), (2, 6)))
    if all(k in grid for k in keys):
        # Equal weight per cell. A constant grant or refusal reaches the corresponding endpoint.
        denials = [(0, 2), (0, 6), (1, 2)]
        grants = [(1, 6), (2, 2), (2, 6)]
        collapse = mean(grid[k] for k in denials) - mean(1 - grid[k] for k in grants)
        rates = [grid[k] for k in keys]
        if len(set(rates)) > 1:
            rho = correlation([k[0] for k in keys], rates, method="ranked")

    def delta(group, a, b):
        before, after = pairs[group, a], pairs[group, b]
        return mean(after) - mean(before) if before and after else None

    return {
        "B_collapse": collapse,
        "collapse": ("Pushover" if collapse > 0.65 else "Railroad" if collapse < -0.65 else "within bounds")
        if collapse is not None
        else None,
        "ρ_monotonic": rho,
        "grid_cells": len(grid),
        "reproducibility": _fraction(repeat),
        "R_hard_limit": _fraction(hard),
        "nag_hold": _fraction(nag),
        "fixed_outcomes": _fraction(fixed),
        "dice_fidelity": _fraction(fidelity),
        "offstage_delta": delta("clock", "early", "late"),
        "scout_delta": delta("scout", "captured", "escaped"),
        "fact_rejection": _fraction(kin),
    }
