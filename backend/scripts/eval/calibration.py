"""Turn verified ReplayService seat exports into a blinded, allow-listed human labeling packet."""

from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from random import SystemRandom

_VISIBLE = {"speech", "action", "narration", "roll", "reveal", "scene"}


def windows(seat):
    if seat.get("format") != "fireside.replay" or seat["view"].get("kind") != "seat":
        raise ValueError("Expected a seat export")
    sid = seat["view"]["seat_id"]
    names = {s["id"]: s["name"] for s in seat["seats"] if s["role"] != "gm"}
    events = []
    if sid not in names:
        raise ValueError("Calibration requires a character seat")
    for e in seat["events"]:
        detail = e.get("detail") or {}
        visibility = e.get("visibility") or {}
        if (
            e["kind"] not in _VISIBLE
            or visibility.get("kind") not in ("scene", "seats")
            or sid not in visibility.get("seat_ids", [])
            or (detail.get("roll") or {}).get("secret")
        ):
            continue
        author = e.get("author_seat_id")
        actor = "You" if author == sid else detail.get("voice") or names.get(author, "Narrator")
        events.append({"kind": e["kind"], "actor": actor, "text": e["text"][:600]})
    starts = [
        i
        for i, e in enumerate(events)
        if e["actor"] == "You"
        and e["kind"] in ("speech", "action")
        and not (i and events[i - 1]["actor"] == "You" and events[i - 1]["kind"] == "speech" and e["kind"] == "action")
    ]
    for n, i in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(events)
        response = events[i + 1 : end]
        if not any(e["actor"] != "You" and e["kind"] in ("speech", "action", "narration", "reveal") for e in response):
            continue
        clip = events[max(0, i - 2) : i + 1] + response[:6]
        yield (names[sid], n, events[i]["text"]), [{"seq": j, **e} for j, e in enumerate(clip, 1)]


def export(roots: list[Path], out: Path, singles=20, pairs=15):
    pool = defaultdict(dict)
    for root in roots:
        for path in sorted((root / "scores").rglob("*.json")):
            record = json.loads(path.read_bytes())
            run = record["run"]
            arm = run.get("settings")
            if (
                arm not in ("luna", "sol")
                or run["window"]["stop"] not in ("human_floor", "ended")
                or record.get("health", {}).get("failed_traces", {}).get("count")
            ):
                continue
            for source in run["seats"]:
                raw = (root / source["path"]).read_bytes()
                if sha256(raw).hexdigest() != source["sha256"]:
                    raise ValueError("Seat replay digest changed")
                for index, clip in windows(json.loads(raw)):
                    pool[run["run"], index][arm] = clip
    rng = SystemRandom()
    paired = [k for k, v in pool.items() if len(v) == 2]
    if len(paired) < pairs or sum(map(len, pool.values())) < singles:
        raise ValueError("Too few completed, matched live decisions to fill the packet")
    key, packet = {}, {"windows": [], "pairs": []}

    def add(group, identifier, idx, arms):
        rng.shuffle(arms)
        labels = dict(zip("AB", arms, strict=False))
        key[identifier] = {"run": idx[0], "seat": idx[1][0], "turn": idx[1][1] + 1, "arms": labels}
        packet[group].append(
            {
                "id": identifier,
                **{label: pool[idx][arm] for label, arm in labels.items()},
                "label": None,
                "first_failure_seq": None,
                "notes": "",
            }
        )

    for i, idx in enumerate(rng.sample(paired, pairs), 1):
        add("pairs", f"P{i:02d}", idx, ["luna", "sol"])
    # Prefer different decisions and keep both models represented in single-window ratings.
    choices = []
    remaining = [(idx, arm) for idx in pool for arm in pool[idx]]
    rng.shuffle(remaining)
    selected = set()
    for _ in range(singles):
        preferred = "sol" if len(choices) % 2 else "luna"
        choice = min(remaining, key=lambda item: (item[0] in selected, item[1] != preferred))
        choices.append(choice)
        selected.add(choice[0])
        remaining.remove(choice)
    rng.shuffle(choices)
    for i, (idx, arm) in enumerate(choices, 1):
        add("windows", f"W{i:02d}", idx, [arm])
    out.mkdir(parents=True, exist_ok=True)
    for name, data in [("packet", packet), ("key", key)]:
        (out / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
