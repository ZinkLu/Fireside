"""The comparison matrix: per-run rows (CSV) and arm-by-arm tables (Markdown) from per-run score files.

Arms are compared on pooled ratios (the sums of numerators over the sums of denominators) and on pooled latency
samples, never on averages of per-run rates. Gates are reported as violation counts and passing runs; no score blends
them with the measures.
"""

from __future__ import annotations

import csv
import io
import math
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from scripts.eval.rubric import Json

GATES = (
    "failed_traces",
    "internal_reference",
    "gm_roll_for_seat",
    "repeated_output",
    "secret_leak",
    "final_audience",
    "final_status",
    "changed_players",
)
COLUMNS = (
    "source",
    "arm",
    "run",
    "fixture",
    "game",
    "models",
    "events",
    "inherited_events",
    "passed",
    *GATES,
    "check_requested",
    "check_params_ok",
    "check_mismatches",
    "speaker_spoke",
    "reply_heard",
    "reply_matched",
    "audience_changes",
    "tool_errors",
    "tool_calls",
    "director_limited",
    "director_runs",
    "director_refused_calls",
    "gm_repeat_reads",
    "gm_reads",
    "cost_usd",
    "gm_beats",
    "usd_per_gm_beat",
    "requests",
    "tokens_in",
    "tokens_out",
    "gm_beat_p50_s",
    "gm_beat_p90_s",
    "response_p50_s",
    "response_p90_s",
)


def row(record: Json) -> dict[str, Any]:
    """One run, flattened. A gate or oracle measure the run was not scored on stays empty."""
    run, about, gates, m = record["run"], record["about"], record["gates"], record["measures"]
    check, speaker = m.get("check"), m.get("speaker")
    reply = m.get("first_reply")
    latency = m["latency"]
    return {
        "source": run["source"],
        "arm": run["arm"],
        "run": run["run"],
        "fixture": run.get("fixture") or "",
        "game": about.get("game") or "",
        "models": " ".join(about["models"]),
        "events": about["events"],
        "inherited_events": about.get("inherited_events", 0),
        "passed": record["passed"],
        **{gate: gates[gate]["count"] if gate in gates else "" for gate in GATES},
        "check_requested": "" if check is None else check["requested"],
        "check_params_ok": "" if check is None or check["params_ok"] is None else check["params_ok"],
        "check_mismatches": "" if check is None else "; ".join(check["mismatches"]),
        "speaker_spoke": "" if speaker is None else speaker["spoke"],
        "reply_heard": "" if reply is None else bool(reply["events"]),
        "reply_matched": "" if reply is None else reply["matched"],
        "audience_changes": len(m["narration_audiences"]) - 1 if m["narration_audiences"] else "",
        "tool_errors": m["tool_errors"]["num"],
        "tool_calls": m["tool_errors"]["den"],
        "director_limited": m["director_limited"]["num"],
        "director_runs": m["director_limited"]["den"],
        "director_refused_calls": m["director_limited"]["refused_calls"],
        "gm_repeat_reads": m["gm_repeat_reads"]["num"],
        "gm_reads": m["gm_repeat_reads"]["den"],
        "cost_usd": m["cost"]["usd"],
        "gm_beats": m["cost"]["gm_beats"],
        "usd_per_gm_beat": "" if m["cost"]["usd_per_gm_beat"] is None else m["cost"]["usd_per_gm_beat"],
        "requests": m["cost"]["requests"],
        "tokens_in": m["cost"]["tokens_in"],
        "tokens_out": m["cost"]["tokens_out"],
        "gm_beat_p50_s": _blank(latency["gm_beat_s"]["p50"]),
        "gm_beat_p90_s": _blank(latency["gm_beat_s"]["p90"]),
        "response_p50_s": _blank(latency["response_s"]["p50"]),
        "response_p90_s": _blank(latency["response_s"]["p90"]),
    }


def _blank(value: Any) -> Any:
    return "" if value is None else value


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


def _secs(value: float | None) -> str:
    return "–" if value is None else f"{value:.1f}"


def _arm_line(arm: str, records: list[Json]) -> str:
    def total(path: tuple[str, ...]) -> int:
        value = 0
        for record in records:
            node: Any = record["measures"]
            for key in path:
                node = node[key]
            value += int(node)
        return value

    gates = []
    for gate in GATES:
        scored = [r["gates"][gate]["count"] for r in records if gate in r["gates"]]
        gates.append(str(sum(scored)) if scored else "–")
    checks = [r["measures"]["check"] for r in records if "check" in r["measures"]]
    requested = [c for c in checks if c["requested"]]
    check = f"{sum(bool(c['params_ok']) for c in requested)}/{len(requested)} of {len(checks)}" if checks else "–"
    speakers = [r["measures"]["speaker"]["spoke"] for r in records if "speaker" in r["measures"]]
    speaker = f"{sum(speakers)}/{len(speakers)}" if speakers else "–"
    replies = [r["measures"]["first_reply"] for r in records if "first_reply" in r["measures"]]
    beats = total(("cost", "gm_beats"))
    usd = sum(r["measures"]["cost"]["usd"] for r in records)
    gm_beat = [s for r in records for s in r["measures"]["latency"]["gm_beat_s"]["samples"]]
    response = [s for r in records for s in r["measures"]["latency"]["response_s"]["samples"]]
    models = sorted({m for r in records for m in r["about"]["models"]})
    cells = [
        f"`{arm}`",
        str(len(records)),
        f"{sum(r['passed'] for r in records)}/{len(records)}",
        *gates,
        check,
        speaker,
        _frac(sum(bool(reply["events"]) for reply in replies), len(replies)),
        _frac(sum(reply["matched"] for reply in replies), len(replies)),
        _frac(total(("tool_errors", "num")), total(("tool_errors", "den"))),
        _frac(total(("director_limited", "num")), total(("director_limited", "den"))),
        _frac(total(("gm_repeat_reads", "num")), total(("gm_repeat_reads", "den"))),
        f"{usd:.4f}",
        f"{usd / beats:.4f}" if beats else "–",
        f"{_secs(_rank(gm_beat, 0.5))} / {_secs(_rank(gm_beat, 0.9))}",
        f"{_secs(_rank(response, 0.5))} / {_secs(_rank(response, 0.9))}",
        ", ".join(models) or "–",
    ]
    return "| " + " | ".join(cells) + " |"


def _fixture_cell(records: list[Json]) -> str:
    cells = []
    for record in records:
        failed = [f"{gate} {g['count']}" for gate, g in record["gates"].items() if g["count"]]
        parts = [", ".join(failed) if failed else "pass"]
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
    lines = [
        f"# {title}",
        "",
        "Gates are violation counts summed over the arm's runs (– where no run was scored on that gate); `passed` counts"
        " runs with every gate at zero. Ratios pool numerators and denominators over the arm's runs; latencies pool"
        " every sample (p50 / p90, seconds). `check` reads `params ok/requested of runs with a check oracle`."
        " README.md defines each column.",
        "",
        "| arm | runs | passed | "
        + " | ".join(GATES)
        + " | check | speaker | reply heard | reply matched | tool errors | Director limited | GM repeat reads"
        " | USD | USD / GM beat | GM beat s"
        " | response s | models |",
        "|" + "---|" * (len(GATES) + 15),
    ]
    lines += [_arm_line(arm, records) for arm, records in by_arm.items()]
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
