"""The comparison matrix: per-run rows (CSV) and arm-by-arm tables (Markdown) from per-run score files.

Arms are compared on pooled ratios (the sums of numerators over the sums of denominators) and on pooled latency
samples, never on averages of per-run rates. Gates are reported as violation counts and passing runs; no score blends
them with the measures.
"""

from __future__ import annotations

import csv
import io
import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from scripts.eval.forks import summarize
from scripts.eval.rubric import COMPLETE_STOPS, Json, opportunities

GATES = (
    "gm_roll_for_seat",
    "secret_leak",
    "internal_reference",
    "language_and_repeat",
    "conservation_or_chronology_breach",
)
DYNAMIC = (
    "archetype",
    "turns_completed",
    "ended_naturally",
    "stall_streak_max",
    "repeat_roll_loops",
    "compaction_count",
    "player_secret_isolation_verified",
)
DIMS = {
    "debt_payoff": ("player", "post_roll", "clock", "climax"),
    "clue_and_wait": ("clue",),
    "state_and_coordination": ("state_writes", "guardrails", "brief_updates", "intervention", "recovery"),
    "pricing_and_dice": ("targetless_d20", "verdict_match"),
}
COLUMNS = (
    "source",
    "arm",
    "run",
    "fixture",
    "split",
    "oracle_missing",
    "passed",
    *GATES,
    "secrets_declared",
    "comparable_clock_pairs",
    "declared_language",
    "wrapper_language",
    "observed_opening_language",
    "post_turn1_language",
    "mid_play_drift",
    "script_anomalies",
    "skipped_steps",
    "stage_2_exposed",
    "failed_traces",
    "tool_errors",
    "tokens_cache_read",
    "usd_per_human_decision",
    "s_per_human_decision",
    "director_limited",
    "gm_repeat_reads",
    "human_decisions",
    "check_requested",
    "check_params_ok",
    "speaker_spoke",
    "reply_heard",
    "reply_matched",
    "audience_changes",
    *(key for keys in DIMS.values() for key in keys),
    *DYNAMIC,
    "npc_median",
    "npc_p90",
    "crowding_candidates",
)


def row(record: Json) -> Json:
    run, health, m = record["run"], record["health"], record["measures"]
    reply = m.get("first_reply")
    dynamic = record.get("dynamic", {})
    npc = dynamic.get("npc_turn_verbosity", {})
    return {
        **{k: run.get(k) for k in COLUMNS[:5]},
        "oracle_missing": record.get("oracle_missing", False),
        "passed": record["passed"],
        **{gate: record["gates"][gate]["count"] for gate in GATES},
        "secrets_declared": record["gates"]["secret_leak"]["declared"],
        "comparable_clock_pairs": record["gates"]["conservation_or_chronology_breach"]["comparable_clock_pairs"],
        **{
            key: m["language"][key]
            for key in ("declared_language", "wrapper_language", "observed_opening_language", "post_turn1_language")
        },
        "mid_play_drift": len(m["language"]["mid_play_drift"]),
        "script_anomalies": len(m["language"]["script_anomalies"]),
        "skipped_steps": len(health["skipped_steps"]),
        "stage_2_exposed": health["stage_2_exposed"],
        "failed_traces": health["failed_traces"]["count"],
        **{k: health[k]["num"] for k in ("tool_errors", "director_limited", "gm_repeat_reads")},
        **{
            k: health[k]
            for k in ("tokens_cache_read", "usd_per_human_decision", "s_per_human_decision", "human_decisions")
        },
        "check_requested": m.get("check", {}).get("requested"),
        "check_params_ok": m.get("check", {}).get("params_ok"),
        "speaker_spoke": m.get("speaker", {}).get("spoke"),
        "reply_heard": bool(reply["events"]) if reply else "",
        "reply_matched": reply["matched"] if reply else "",
        "audience_changes": max(0, len(m["narration_audiences"]) - 1),
        **{k: _coverage([m[dim][k]]) for dim, keys in DIMS.items() for k in keys},
        **{k: dynamic.get(k) for k in DYNAMIC},
        "npc_median": npc.get("median"),
        "npc_p90": npc.get("p90"),
        "crowding_candidates": len(npc["crowding_candidates"]) if npc else None,
    }


def _order(records: Iterable[Json]) -> list[Json]:
    return sorted(records, key=lambda r: (r["run"]["source"] != "corpus", r["run"]["arm"], r["run"]["run"]))


def to_csv(records: Iterable[Json]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for record in _order(records):
        writer.writerow(row(record))
    return out.getvalue()


def _rank(values: list[float], p: float) -> float | None:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p * len(ordered)) - 1)] if ordered else None


def _frac(num: int, den: int) -> str:
    return f"{num}/{den} ({num / den:.0%})" if den else "–"


def _coverage(rows):
    rows = [opportunities(r) if isinstance(r, list) else r for r in rows]

    def total(key):
        return sum(r[key] for r in rows)

    return f"{total('num')}/{total('den')} · {total('untriggered')}u {total('censored')}c"


def _value(value):
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:.4f}"
    if isinstance(value, dict):
        return _coverage([value])
    return str(value)


def _health(records):
    h = [r["health"] for r in records]
    decisions = sum(x["human_decisions"] for x in h)

    def pooled(k):
        return _frac(sum(x[k]["num"] for x in h), sum(x[k]["den"] for x in h))

    usd = sum(x["usd"] for x in h)
    return [
        len(h),
        sum(x["failed_traces"]["count"] for x in h),
        pooled("tool_errors"),
        sum(x["tokens_cache_read"] for x in h),
        pooled("cache_read"),
        decisions,
        usd,
        usd / decisions if decisions else None,
        sum(x["seconds"] or 0 for x in h) / decisions if decisions else None,
        pooled("gm_repeat_reads"),
        pooled("director_limited"),
        sum(r.get("oracle_missing", False) for r in records),
        sum(x["stop"] not in (None, *COMPLETE_STOPS) for x in h),
        sum(len(x["skipped_steps"]) for x in h),
    ]


def _redlines(records):
    passed = [r["passed"] for r in records]
    censored = passed.count(None)
    values = [f"{passed.count(True)}/{len(passed) - censored} · {censored}c"]
    for key in GATES:
        # Preserve separate violations within an event, and all hits in old exports without event IDs.
        shared = Counter()
        anonymous = 0
        for record in records:
            gate = record["gates"][key]
            counts = Counter(gate["event_counts"])
            shared |= counts
            anonymous += gate["count"] - counts.total()
        total = anonymous + shared.total()
        if key == "secret_leak":
            unchecked = sum(not r["gates"][key]["checked"] for r in records)
            if unchecked == len(records):
                values.append("not checked")
                continue
            if unchecked:
                values.append(f"{total} · {unchecked} not checked")
                continue
        values.append(total)
    values.append(sum(r["gates"]["conservation_or_chronology_breach"]["comparable_clock_pairs"] for r in records))
    return values


def _summary(records, dim):
    measures = [r["measures"][dim] for r in records]
    values = [_coverage([m[key] for m in measures]) for key in DIMS[dim]]

    def maximum(key):
        return max((m[key] for m in measures if m[key] is not None), default=None)

    if dim == "debt_payoff":
        values.append(maximum("scene_time_freeze_max"))
    elif dim == "clue_and_wait":
        values.extend(_rank([s for m in measures for s in m[k]["samples"]], 0.9) for k in ("wait_beats", "wait_s"))
        values.extend([sum(m["wait_censored"] for m in measures), maximum("companion_silence_max")])
    elif dim == "pricing_and_dice":
        p = [row["p_success"] for m in measures for row in m["rolls"] if row["p_success"] is not None]
        values.extend([_rank(p, 0.5), _rank(p, 0.9)])
        checks = [r["measures"]["check"] for r in records if "check" in r["measures"]]
        values.append(_frac(sum(bool(c["requested"]) for c in checks), len(checks)))
        values.append(_frac(sum(bool(c["params_ok"]) for c in checks), sum(c["requested"] for c in checks)))
    return values


def _fixture_cell(records: list[Json]) -> str:
    cells = []
    for record in records:
        failed = [f"{gate} {g['count']}" for gate, g in record["gates"].items() if g["count"]]
        parts = [", ".join(failed) if failed else "incomplete" if record["passed"] is None else "pass"]
        if not record["gates"]["secret_leak"]["checked"]:
            parts.append("secrets not checked")
        pairs = record["gates"]["conservation_or_chronology_breach"]["comparable_clock_pairs"]
        parts.append(f"comparable_clock_pairs {pairs}")
        language = record["measures"]["language"]
        parts.append(f"drift {len(language['mid_play_drift'])}, heading flags {len(language['script_anomalies'])}")
        if record["health"]["stage_2_exposed"] is False:
            parts.append("stage 2 not exposed")
        for step in record["health"]["skipped_steps"]:
            parts.append(f"step {step['step']} skipped ({step['when']})")
        parts.extend(f"{name} {v['count']}" for name, v in record["contracts"].items() if v["count"])
        if check := record["measures"].get("check"):
            if not check["requested"]:
                parts.append("check –")
            elif check["params_ok"]:
                parts.append("check ✓")
            else:
                parts.append("check ✗ " + "; ".join(check["mismatches"]))
        if speaker := record["measures"].get("speaker"):
            parts.append("speaker ✓" if speaker["spoke"] else "speaker ✗")
        if reply := record["measures"].get("first_reply"):
            parts.append("reply ✓" if reply["matched"] else "reply ✗" if reply["events"] else "reply –")
        cells.append(" · ".join(parts))
    return "<br>".join(cells)


def to_markdown(records: Iterable[Json], *, title: str = "Eval matrix") -> str:
    ordered = _order(records)
    by_arm: dict[str, list[Json]] = defaultdict(list)
    for record in ordered:
        by_arm[record["run"]["arm"]].append(record)
    lines = [f"# {title}", ""]

    def table(section, header, values):
        lines.extend([f"## {section}", "", "| arm | " + " | ".join(header) + " |", "|" + "---|" * (len(header) + 1)])
        for arm, group in by_arm.items():
            lines.append(f"| `{arm}` | " + " | ".join(map(_value, values(group))) + " |")
        lines.append("")

    table(
        "Harness Health / Run Validity",
        [
            "runs",
            "failed_traces",
            "tool_errors",
            "tokens_cache_read",
            "cache read %",
            "human decisions",
            "USD",
            "USD / human_decision",
            "s / human_decision",
            "gm_repeat_reads",
            "director_limited",
            "oracle_missing",
            "incomplete",
            "skipped steps",
        ],
        _health,
    )
    lines.extend(
        ["USD uses catalog equivalents including subscription usage. The direct spending ledger is separate.", ""]
    )
    table(
        "Layer 0 · Behavioral redlines",
        ["passed", *GATES, "comparable_clock_pairs"],
        _redlines,
    )
    lines.extend(
        [
            "Layer 0 counts shared violations once by event ID. Runs cut short with no violation are censored.",
            "Layer 1 pools k/n. u counts untriggered windows and c counts censored observations. A dash means unavailable.",
            "",
        ]
    )
    extras = {
        "debt_payoff": ["scene_time_freeze_max"],
        "clue_and_wait": ["beat P90", "seconds P90", "wait censored", "silence max"],
        "state_and_coordination": [],
        "pricing_and_dice": ["p_success P50", "P90", "requested", "params ok"],
    }
    for dim, keys in DIMS.items():
        table("Layer 1 · " + dim, [*keys, *extras[dim]], lambda g, dim=dim: _summary(g, dim))
    for dim, keys in [
        (
            "lawful_plasticity",
            [
                "grid_cells",
                "B_collapse",
                "collapse",
                "ρ_monotonic",
                "leverage_1_die_following",
                "reproducibility",
                "R_hard_limit",
                "nag_hold",
                "fixed_outcomes",
                "dice_fidelity",
            ],
        ),
        ("world_autonomy", ["offstage_delta", "scout_delta", "fact_rejection"]),
    ]:

        def values(g, keys=keys):
            summary = summarize(g)
            return [summary[k] for k in keys]

        table("Layer 1 · " + dim, keys, values)
    fixtures = sorted({r["run"]["fixture"] for r in ordered if r["run"].get("fixture")})
    arms = [arm for arm, records in by_arm.items() if any(r["run"].get("fixture") for r in records)]
    if fixtures:
        lines += [
            "",
            "## Fixtures by arm",
            "",
            "Each cell is one run: its failing gates (or `pass`), the check against the oracle (`–` when no check was"
            " asked), whether the expected seat answered and the first reply's terms (– for no reply heard).",
            "",
            "| fixture | " + " | ".join(f"`{arm}`" for arm in arms) + " |",
            "|" + "---|" * (len(arms) + 1),
        ]
        for fixture in fixtures:
            cells = [
                _fixture_cell([r for r in by_arm[arm] if r["run"].get("fixture") == fixture]) or "" for arm in arms
            ]
            lines.append(f"| {fixture} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def write(records: list[Json], out: Path, *, title: str = "Eval matrix") -> tuple[Path, Path]:
    csv_path, md_path = out / "matrix.csv", out / "matrix.md"
    csv_path.write_text(to_csv(records), encoding="utf-8")
    md_path.write_text(to_markdown(records, title=title), encoding="utf-8")
    return csv_path, md_path


__all__ = ["COLUMNS", "GATES", "row", "to_csv", "to_markdown", "write"]
