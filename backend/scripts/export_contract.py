"""Export or verify the authoritative HTTP contract without using the user's data."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from fireside_server.app import create_app
from fireside_bootstrap.config import load_settings

DEFAULT = Path(__file__).resolve().parents[2] / "frontend/openapi.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="fireside-contract-") as directory:
        config = load_settings([], home=Path(directory), overrides={"model": "test"})
        schema = create_app(config).openapi()
    if args.check:
        if not args.out.exists() or json.loads(args.out.read_text()) != schema:
            parser.exit(1, "HTTP contract changed. Run pnpm gen:api to update the snapshot and generated client.\n")
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(schema, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
