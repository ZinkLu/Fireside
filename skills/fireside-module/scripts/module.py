#!/usr/bin/env python3
"""Author Obsidian notes and validate a portable ZIP with Fireside's own importer."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]


def bootstrap():
    if importlib.util.find_spec("fireside_bootstrap"):
        return
    candidates = [SKILL.parent.parent / "backend/.venv/bin/python"]
    if executable := shutil.which("fireside"):
        candidates.append(Path(executable).resolve().with_name("python"))
    if env := os.environ.get("FIRESIDE_PYTHON"):
        candidates = [Path(env).expanduser()]
    if not os.environ.get("_FIRESIDE_MODULE_LAUNCHED"):
        for python in candidates:
            if python.is_file():
                os.environ["_FIRESIDE_MODULE_LAUNCHED"] = "1"
                os.execv(str(python), [str(python), *sys.argv])  # noqa: S606 - Re-enter the chosen Fireside interpreter.
    sys.exit("Run with Fireside's Python environment or set FIRESIDE_PYTHON to its Python executable.")


def parse():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--home", type=Path, help="Local Fireside workspace. Defaults to FIRESIDE_HOME or ~/.fireside.")
    subs = p.add_subparsers(dest="command", required=True)
    subs.add_parser("catalog", help="List installed rule systems and public worlds")
    schema = subs.add_parser("schema", help="Show usable document types, attribute keys, defaults and options")
    schema.add_argument("--rules", help="Omit for a freeform module")
    schema.add_argument("--type", help="Return just one document type")
    q = subs.add_parser("query", help="Search, browse or read a rule chapter or a world entry")
    source = q.add_mutually_exclusive_group(required=True)
    source.add_argument("--rules", metavar="SYSTEM")
    source.add_argument("--world", metavar="WORLD_ID")
    q.add_argument("--search", default="")
    q.add_argument("--type")
    q.add_argument("--doc", help="Exact ID, full path or unique name")
    q.add_argument("--limit", type=int, default=15)
    q.add_argument("--offset", type=int, default=0)
    init = subs.add_parser("init", help="Create an editable adventure in an empty module folder")
    init.add_argument("folder", type=Path)
    init.add_argument("--title")
    init.add_argument("--rules")
    init.add_argument("--world", help="Story world, whose rules are inherited when --rules is omitted")
    init.add_argument("--library", action="append", default=[], help="Additional reference world. Repeatable.")
    for name, help_text in [
        ("check", "Import a draft into a temporary, empty home"),
        ("pack", "Check, then save the exact tested ZIP"),
        ("verify-zip", "Import an existing module archive unchanged into a temporary, empty home"),
    ]:
        cmd = subs.add_parser(name, help=help_text)
        cmd.add_argument("archive" if name == "verify-zip" else "folder", type=Path)
        cmd.add_argument("--strict", action="store_true", help="Treat link and attribute warnings as errors")
        if name == "pack":
            cmd.add_argument("--out", required=True, type=Path)
            cmd.add_argument("--force", action="store_true", help="Replace an existing output ZIP")
    return p.parse_args()


def init(args):
    from vault import ROOT, note

    from fireside_authoring.markdown.entry import file_text

    folder = args.folder.expanduser()
    if folder.exists() and any(folder.iterdir()):
        raise ValueError("Choose a new or empty folder for this module")
    template = SKILL / "assets/starter"
    front, body = note(template, ROOT)
    if args.title:
        front["title"] = args.title
    if args.rules is not None:
        front["rules"] = args.rules
    if args.world:
        front["source_world_id"] = args.world
    if args.library:
        front["library_world_ids"] = args.library
    shutil.copytree(template, folder, dirs_exist_ok=True)
    (folder / ROOT).write_text(file_text(front, body), encoding="utf-8")
    return {"folder": str(folder.resolve()), "manifest": front}


async def verify(data, strict):
    from vault import check_content

    from fireside_authoring.service.packages import ModulePackageService
    from fireside_bootstrap.config import FiresideConfig
    from fireside_bootstrap.container import Container
    from fireside_store.orm.transaction import transaction_scope

    # No inherited database, blob store, credentials, plugins or server configuration.
    with tempfile.TemporaryDirectory(prefix="fireside-check-") as home:
        c = Container(FiresideConfig(home=home, model="test"))
        await c.start()
        try:
            service = await c.load(ModulePackageService)
            pkg = await service.prepare_import(data)
            warnings = check_content(pkg.content, pkg.rule)
            if warnings and strict:
                raise ValueError("\n".join(warnings))
            async with transaction_scope():
                version = await service.install(pkg)
            saved = await service.module_service.version(version.id)
            content = saved.content
            return {
                "validated": "installed in an empty temporary Fireside home",
                "title": content.title,
                "public_excerpt": content.front_page_card.description,
                "seats": [{"name": x.name, "seat": seat} for x, seat in content.seated],
                "documents": len(content.entities),
                "media": len(pkg.files),
                "rules": content.rules,
                "rule_snapshot": content.rule_snapshot_id,
                "worlds": [w.binding.model_dump() | {"documents": len(w.documents)} for w in pkg.worlds],
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "warnings": warnings,
            }
        finally:
            await c.shutdown()


def save(path, data, force):
    path = path.expanduser().absolute()
    if path.suffix.lower() != ".zip" or path.is_symlink():
        raise ValueError("Choose a regular .zip output path")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as staging:
        draft = Path(staging) / "module.zip"
        draft.write_bytes(data)
        if force:
            os.replace(draft, path)
        else:
            try:
                os.link(draft, path)
            except FileExistsError:
                raise ValueError(f"{path} already exists. Choose another name or pass --force.") from None
    return str(path)


async def run(args):
    from library import active, catalog, query, schema, workshop
    from vault import assemble

    if args.command == "init":
        return init(args)
    if args.command == "verify-zip":
        from fireside_authoring.service.packages import MAX_PACKAGE_BYTES

        archive = args.archive.expanduser()
        if archive.suffix.lower() != ".zip" or not archive.is_file():
            raise ValueError("Choose an existing .zip file")
        with archive.open("rb") as source:
            data = source.read(MAX_PACKAGE_BYTES + 1)
        return await verify(data, args.strict)
    if args.command in ("pack", "check"):
        data = await assemble(args.folder.expanduser().resolve(), args.home)
        result = await verify(data, args.strict)
        if args.command == "pack":
            result["zip"] = save(args.out, data, args.force)
        return result
    if args.command == "schema" and not args.rules:
        types = schema(None)
    else:
        async with workshop(args.home) as c:
            if args.command == "catalog":
                return await catalog(c)
            if args.command == "query":
                if not 1 <= args.limit <= 100 or args.offset < 0:
                    raise ValueError("Use a limit of 1–100 and a nonnegative offset")
                return await query(c, args)
            types = schema(await active(c, args.rules))
    if args.type:
        kind = types.doc_type(args.type)
        if not kind:
            raise ValueError(f"Unknown type {args.type!r} for {types.system or 'freeform'}")
        return kind.model_dump(mode="json")
    return types.model_dump(mode="json")


if __name__ == "__main__":
    args = parse()
    bootstrap()
    from fireside_kernel.errors import DomainError

    try:
        sys.stdout.write(json.dumps(asyncio.run(run(args)), ensure_ascii=False, indent=2) + "\n")
    except DomainError as exc:
        sys.exit(json.dumps({"error": exc.message, "details": exc.details}, ensure_ascii=False, default=str))
    except (ValueError, OSError, TypeError) as exc:
        sys.exit(str(exc))
