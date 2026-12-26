"""Exercise the installed skill's command line against a disposable workshop."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

from fireside_authoring.service.entities import EntityService
from fireside_authoring.service.rules import RuleService, parse_rule_folder
from fireside_authoring.service.worlds import WorldService
from tests.support.env import make_env
from tests.support.media import png_bytes

SCRIPT = Path(__file__).resolve().parents[2] / "skills/fireside-module/scripts/module.py"
RULE = """---
system: workshop-signals
title: Signal Book
doc_types:
  - key: gadget
    label: Gadget
    properties:
      - {key: charge, kind: number}
---
"""


def command(home: Path, *args: str | Path, error: str = "") -> dict:
    proc = subprocess.run(
        [sys.executable, "-B", SCRIPT, "--home", home, *args],
        env={k: v for k, v in os.environ.items() if not k.startswith("FIRESIDE_")},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if error:
        assert proc.returncode != 0 and error in proc.stderr, proc
        return {}
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


async def test_bind_custom_rule_and_world(tmp_path: Path) -> None:
    env = await make_env(tmp_path)
    try:
        async with env.write():
            rules = await env.load(RuleService)
            rule = await rules.install(parse_rule_folder([("rule.md", RULE), ("Watch.md", "Spend one charge.")]))
            world = await (await env.load(WorldService)).create_world(name="The Spire", rules=rule.system)
            entities = await env.load(EntityService)
            await entities.create_entity(world.id, name="Arcade", body_markdown="The relay is missing.")
            relay = await entities.create_entity(
                world.id, name="Relay", doc_type="gadget", attributes={"charge": 3}, body_markdown="Blue glass."
            )
        catalog = command(tmp_path, "catalog")
        assert [w["id"] for w in catalog["worlds"]] == [world.id]
        system = catalog["rules"][0]
        assert system["system"] == rule.system
        schema = command(tmp_path, "schema", "--rules", rule.system, "--type", "gadget")
        assert schema["properties"][0]["key"] == "charge"
        chapter = command(tmp_path, "query", "--rules", rule.system, "--doc", "Watch")
        assert chapter["document"]["body_markdown"].strip() == "Spend one charge."
        hits = command(tmp_path, "query", "--world", world.id, "--search", "relay", "--limit", "1")
        assert hits["next_offset"] == 1 and hits["results"][0]["id"] == relay.id
        note = command(tmp_path, "query", "--world", world.id, "--doc", relay.id)
        assert note["document"]["attributes"]["charge"] == 3

        folder = tmp_path / "My vault" / "Game"
        command(tmp_path, "init", folder, "--world", world.id)
        (folder / "Relay.md").write_text(
            f"---\ntype: gadget\nsource:\n  world_id: {world.id}\n  document_id: {relay.id}\n---\n",
            encoding="utf-8",
        )
        out = tmp_path / "game.fireside.zip"
        packed = command(tmp_path, "pack", folder, "--strict", "--out", out)
        assert packed["rules"] == rule.system
        assert packed["rule_snapshot"] == system["snapshot"]
        assert packed["worlds"] == [hits["world"] | {"documents": 2}]
        assert packed["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
        verified = command(tmp_path / "absent", "verify-zip", out, "--strict")
        assert verified == {k: v for k, v in packed.items() if k != "zip"}
        assert not (tmp_path / "absent").exists()
        with ZipFile(out) as z:
            assert {".fireside/rule.json", ".fireside/worlds.json"} <= set(z.namelist())
            z.extractall(tmp_path / "export")
        rechecked = command(tmp_path / "absent", "check", tmp_path / "export", "--strict")
        assert rechecked["worlds"] == packed["worlds"]
        assert rechecked["rule_snapshot"] == packed["rule_snapshot"]
    finally:
        await env.db.dispose()


def test_pack_selected_notes_and_images_without_a_home(tmp_path: Path) -> None:
    home = tmp_path / "absent"
    folder = tmp_path / "Adventure"
    command(home, "init", folder)
    names = [p.relative_to(folder).as_posix() for p in folder.rglob("*.md") if p.name != "module.md"]
    manifest = folder / "module.md"
    manifest.write_text(manifest.read_text().replace("title:", f"include: {json.dumps(names)}\ntitle:"))
    (folder / "Private notes.md").write_text("Unpublished")
    (folder / "assets").mkdir()
    (folder / "assets/art.png").write_bytes(png_bytes())
    invitation = folder / "Invitation.md"
    text = "---\ntags: [draft]\navatar_ref: assets/art.png\n---\n" + invitation.read_text() + "\n\n![[art.png|640]]\n"
    invitation.write_text(text)
    out = tmp_path / "result.zip"
    result = command(home, "pack", folder, "--strict", "--out", out)
    assert result["media"] == 1 and len(result["seats"]) == 2 and not result["warnings"]
    assert invitation.read_text() == text and not home.exists()
    with ZipFile(out) as z:
        notes = b"\n".join(z.read(name) for name in z.namelist() if name.endswith(".md"))
        assert b"Unpublished" not in notes and b"tags:" not in notes
        assert b"![art](assets/" in notes and b"![[" not in notes
    command(home, "pack", folder, "--out", out, error="already exists")
    assert result["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()


def test_do_not_export_invalid_or_outside_notes(tmp_path: Path) -> None:
    folder, out = tmp_path / "Module", tmp_path / "invalid.zip"
    command(tmp_path, "init", folder)
    (folder / ".obsidian").mkdir()
    (folder / ".obsidian/secret.md").write_text("[[ignore me]]")
    note = folder / "New.md"
    note.write_text("[[missing witness]]\n\n%%Private outline%%")
    command(tmp_path, "pack", folder, "--strict", "--out", out, error="[[missing witness]]")
    note.write_text("%%Private outline%%")
    command(tmp_path, "pack", folder, "--strict", "--out", out, error="comments travel")
    note.write_text("![Failed embed](assets/a file.png)")
    command(tmp_path, "pack", folder, "--out", out, error="standalone image")
    note.write_text("![[assets/../secret.png]]")
    command(tmp_path, "pack", folder, "--out", out, error="Invalid path")
    note.unlink()
    note.symlink_to(tmp_path / "private.md")
    command(tmp_path, "pack", folder, "--out", out, error="Symlink")
    assert not out.exists()


def test_verify_existing_archive_checks_warnings_without_repacking(tmp_path: Path) -> None:
    home, folder, archive = tmp_path / "absent", tmp_path / "Draft", tmp_path / "draft.zip"
    command(home, "init", folder)
    (folder / "Visitor.md").write_text("Ask [[missing witness]].")
    packed = command(home, "pack", folder, "--out", archive)
    original = archive.read_bytes()
    checked = command(home, "verify-zip", archive)
    assert checked["warnings"] == packed["warnings"]
    assert checked["sha256"] == hashlib.sha256(original).hexdigest()
    command(home, "verify-zip", archive, "--strict", error="[[missing witness]]")
    assert archive.read_bytes() == original
    archive.write_bytes(b"broken")
    command(home, "verify-zip", archive, "--strict", error="Invalid module archive")
    command(home, "verify-zip", folder, error="existing .zip file")
    assert not home.exists()
