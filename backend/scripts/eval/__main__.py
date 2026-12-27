"""Command line: `run` plays the suite and scores the corpus into one output directory; `pin` re-pins the corpus.

    uv run --locked python -m scripts.eval run --arm offline --out DIR            # pipeline self-test, no model calls
    uv run --locked python -m scripts.eval run --runs ROOT --out DIR              # score the recorded corpus only
    uv run --locked python -m scripts.eval run --arm luna --secrets FILE --runs ROOT --out DIR
    uv run --locked python -m scripts.eval run --include DIR_A --include DIR_B --out DIR   # matrix of earlier outputs
    uv run --locked python -m scripts.eval pin --runs ROOT                       # rewrite corpus.yaml

Run from backend/. README.md in this directory documents the rubric, the matrix and the output layout.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import subprocess
import sys
import tempfile
from dataclasses import replace
from datetime import UTC, datetime
from itertools import product
from pathlib import Path

from scripts.eval import corpus, matrix
from scripts.eval.live import route
from scripts.eval.rubric import Json, Oracle, describe, score
from scripts.eval.suite import CONFIG, Checkpoint, Suite, load_suite, play, window_json

#: Settings the shell may hold for a developer's own server; an arm's settings must not be overridden by them.
_ISOLATED_ENV = ("FIRESIDE_MODEL", "FIRESIDE_CONFIG")
BACKEND = Path(__file__).resolve().parents[2]


def _build() -> Json:
    """The commit the suite ran on, and whether backend/ differed from it, new files included."""

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=BACKEND, capture_output=True, text=True, check=True).stdout.strip()

    try:
        return {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", "."))}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}


def _dump(path: Path, data: Json) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False, default=str) + "\n"
    path.write_text(text, encoding="utf-8")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _record(run: Json, replay: Json, suite: Suite) -> Json:
    fixture = suite.fixtures.get(run.get("fixture") or "")
    title = replay["module"]["title"]
    module = suite.modules.get(title, Oracle())
    oracle = fixture.oracle if fixture else suite.archived.get(run.get("fixture"))
    missing = (
        not oracle or (run["source"] == "corpus" and oracle == Oracle())
        if run.get("fixture")
        else run["source"] == "corpus" and title not in suite.modules
    )
    if oracle:
        oracle = replace(
            oracle,
            secrets=tuple(dict.fromkeys(module.secrets + oracle.secrets)),
            voice_knowers=module.voice_knowers | oracle.voice_knowers,
            language=oracle.language or module.language,
            wait_pattern=oracle.wait_pattern or module.wait_pattern,
        )
    result = score(replay, oracle or module, window=run.get("window"))
    return {
        "run": run,
        "about": describe(replay),
        "oracle_missing": missing,
        "oracle_source": "fixture"
        if fixture
        else "archive"
        if oracle
        else "module"
        if title in suite.modules
        else None,
        **result,
    }


def _score_corpus(runs: Path, manifest: Path, suite: Suite, out: Path) -> tuple[list[Json], list[str]]:
    records, skipped = [], []
    for entry, replay, problem in corpus.read(runs, corpus.load_manifest(manifest)):
        if replay is None:
            skipped.append(f"{entry.path}: {problem}")
            continue
        run = {
            "source": "corpus",
            "arm": entry.arm,
            "run": entry.run,
            "fixture": entry.fixture,
            "family": entry.family,
            "path": entry.path,
            "sha256": entry.sha256,
        }
        record = _record(run, replay, suite)
        _dump(out / "scores" / entry.arm / f"{entry.run}.json", record)
        records.append(record)
    return records, skipped


async def _play_suite(args: argparse.Namespace, suite: Suite, out: Path, build: Json) -> list[Json]:
    records = []
    stamp = (build["commit"] or "unknown")[:8] + ("+dirty" if build["dirty"] else "")
    fixtures = [
        f.id
        for f in suite.fixtures.values()
        if (not args.fixture or f.id in args.fixture)
        and (not args.fast or f.fast)
        and (not args.split or f.split in args.split)
    ]
    if not fixtures:
        raise ValueError("No fixtures selected")
    for arm in dict.fromkeys(args.arm):
        label = f"{arm}@{stamp}"
        with tempfile.TemporaryDirectory(prefix="fireside-forks-") as root:
            checkpoints = {}
            for trial, fid in product(range(1, args.repeat + 1), fixtures):
                fixture = suite.fixtures[fid]
                run_id = f"trial-{trial}/{fid}" if args.repeat > 1 else fid
                print(f"[{label}] {run_id}: {fixture.about}", flush=True)
                checkpoint = None
                if fixture.fork:
                    key = trial, fixture.fork
                    checkpoint = checkpoints.setdefault(key, Checkpoint(Path(root) / str(len(checkpoints))))
                with route(arm, suite.arms[arm], out, args.secrets):
                    replay, window = await play(
                        fixture,
                        suite.arms[arm],
                        checkpoint=checkpoint,
                        max_kicks=args.max_kicks,
                        timeout_s=args.timeout,
                    )
                seats = []
                for n, seat in enumerate(window.seat_views):
                    file = Path("seats") / label / f"{run_id}-{n}.json"
                    seats.append({"path": file.as_posix(), "sha256": _dump(out / file, seat)})
                replay_path = Path("replays") / label / f"{run_id}.json"
                digest = _dump(out / replay_path, replay)
                run = {
                    "source": "suite",
                    "arm": label,
                    "run": run_id,
                    "fixture": fid,
                    "settings": arm,
                    "split": fixture.split,
                    "seats": seats,
                    "build": build,
                    "window": window_json(window),
                    "replay": replay_path.as_posix(),
                    "replay_sha256": digest,
                }
                record = _record(run, replay, suite)
                _dump(out / "scores" / label / f"{run_id}.json", record)
                failing = {gate: g["count"] for gate, g in record["gates"].items() if g["count"]}
                gates = failing or ("pass" if record["passed"] else "incomplete")
                print(f"[{label}] {run_id}: stop={window.stop} gates={gates} ({window.seconds}s)", flush=True)
                records.append(record)
    return records


def _included(dirs: list[Path], suite: Suite, manifest: Path, out: Path) -> tuple[list[Json], list[str]]:
    """An earlier output's suite runs, rescored from their saved replays so one rubric scores the whole matrix.

    Its corpus scores are left out: the corpus comes from `--runs`. A replay that is missing or no longer matches the
    digest its run recorded is refused, like a changed corpus file.
    """
    records, skipped = [], []
    for d in dirs:
        if not (d / "scores").is_dir():
            scored, refused = _score_corpus(d, manifest, suite, out)
            records.extend(scored)
            skipped.extend(refused)
            continue
        for path in sorted((d / "scores").rglob("*.json")):
            run = json.loads(path.read_text(encoding="utf-8"))["run"]
            if run["source"] != "suite":
                continue
            replay_path = d / run["replay"]
            if not replay_path.is_file():
                skipped.append(f"{replay_path}: missing")
                continue
            data = replay_path.read_bytes()
            if hashlib.sha256(data).hexdigest() != run["replay_sha256"]:
                skipped.append(f"{replay_path}: digest changed")
                continue
            records.append(_record(run, json.loads(data), suite))
    return records, skipped


def _replay_digest(record: Json) -> str:
    run = record["run"]
    return run.get("sha256") or run["replay_sha256"]


def _run(args: argparse.Namespace) -> int:
    for name in _ISOLATED_ENV:
        os.environ.pop(name, None)
    if args.repeat < 1:
        print("--repeat must be positive.", file=sys.stderr)
        return 2
    try:
        suite = load_suite(args.config)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    unknown = [a for a in args.arm if a not in suite.arms] + [f for f in args.fixture if f not in suite.fixtures]
    if unknown:
        print(f"Unknown arm or fixture: {', '.join(unknown)}", file=sys.stderr)
        return 2
    if not (args.arm or args.runs or args.include):
        print("Nothing to do: give --arm, --runs or --include.", file=sys.stderr)
        return 2
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    build = _build()
    records: list[Json] = []
    skipped: list[str] = []
    if args.runs:
        scored, skipped = _score_corpus(args.runs, args.manifest, suite, out)
        records += scored
        print(f"corpus: scored {len(scored)} runs, skipped {len(skipped)}", flush=True)
        for line in skipped:
            print(f"  skipped {line}", file=sys.stderr)
    if args.arm:
        try:
            records += asyncio.run(_play_suite(args, suite, out, build))
        except ValueError as error:
            print(error, file=sys.stderr)
            return 1
    included, refused = _included(args.include, suite, args.manifest, out)
    for line in refused:
        print(f"  skipped {line}", file=sys.stderr)
    skipped += refused
    # A run is its replay: one included twice, or an output including itself, still counts once.
    unique: dict[str, Json] = {}
    for record in records + included:
        unique.setdefault(_replay_digest(record), record)
    records = list(unique.values())
    for record in records:
        if record["oracle_missing"]:
            skipped.append("Missing oracle: " + (record["run"].get("fixture") or record["about"]["module"]))
            print(skipped[-1], file=sys.stderr)
    csv_path, md_path = matrix.write(records, out)
    _dump(
        out / "run.json",
        {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "argv": sys.argv[1:],
            "build": build,
            "config_sha256": hashlib.sha256(args.config.read_bytes()).hexdigest(),
            "manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest()
            if args.runs or any(not (d / "scores").is_dir() for d in args.include)
            else None,
            "runs": len(records),
            "oracle_missing": sum(r["oracle_missing"] for r in records),
            "dice": {
                r["run"]["arm"] + "/" + r["run"]["run"]: r["run"]["window"].get("dice")
                for r in records
                if "window" in r["run"]
            },
            "skipped": skipped,
        },
    )
    print(f"matrix: {csv_path} {md_path}")
    return 1 if skipped else 0


def _pin(args: argparse.Namespace) -> int:
    entries = corpus.pin(args.runs)
    corpus.write_manifest(entries, args.manifest)
    print(f"pinned {len(entries)} runs into {args.manifest}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.eval", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="play the suite, score the corpus, write per-run scores and the matrix")
    run.add_argument("--out", type=Path, required=True, help="output directory (created; existing scores overwritten)")
    run.add_argument("--config", type=Path, default=CONFIG, help="suite: arms and fixtures (default: eval.yaml)")
    run.add_argument("--arm", action="append", default=[], help="play the suite under this arm (repeatable)")
    run.add_argument("--fixture", action="append", default=[], help="only this fixture (repeatable; default all)")
    run.add_argument("--fast", action="store_true", help="paired development and holdout smoke suite")
    run.add_argument("--split", action="append", choices=["dev", "holdout"])
    run.add_argument("--repeat", type=int, default=1, help="independent plays of each selected fixture per arm")
    run.add_argument("--runs", type=Path, help="root of the recorded runs to score read-only (see corpus.yaml)")
    run.add_argument("--manifest", type=Path, default=corpus.MANIFEST, help="pinned corpus (default: corpus.yaml)")
    run.add_argument(
        "--include", type=Path, action="append", default=[], help="rescore an earlier output's suite runs (repeatable)"
    )
    run.add_argument("--secrets", type=Path, help="Luna provider secrets.yaml (read in memory)")
    run.add_argument("--max-kicks", type=int, default=3, help="continuations after a step budget stops the stage")
    run.add_argument("--timeout", type=float, default=1800.0, help="seconds per fixture before the table is paused")
    run.add_argument("-v", "--verbose", action="store_true", help="log the product's own messages")
    pin = sub.add_parser("pin", help="rewrite the corpus manifest from a runs root")
    pin.add_argument("--runs", type=Path, required=True)
    pin.add_argument("--manifest", type=Path, default=corpus.MANIFEST)
    calibration = sub.add_parser("export-calibration")
    calibration.add_argument("--runs", type=Path, required=True, action="append")
    calibration.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "export-calibration":
        from scripts.eval.calibration import export

        export(args.runs, args.out)
        return 0
    logging.basicConfig(level=logging.INFO if getattr(args, "verbose", False) else logging.WARNING)
    return _run(args) if args.command == "run" else _pin(args)


if __name__ == "__main__":
    sys.exit(main())
