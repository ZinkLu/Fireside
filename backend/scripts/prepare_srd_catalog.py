"""Extract SRD 5.2.1 stat blocks and catalog headers into bundled Markdown front matter."""

import argparse
import re
from dataclasses import asdict
from pathlib import Path

from fireside_kernel.front_matter import split_front_matter
from fireside_world.application.rules import parse_rule_folder
from fireside_world.domain.doc_schemas import resolve_rule_schema
from fireside_world.domain.entry_markdown import file_text
from fireside_world.domain.world_markdown import parse_world_folder

SAMPLES = Path(__file__).resolve().parents[1] / "libs/fireside-samples/src/fireside_samples"
WORLD = SAMPLES / "worlds/dnd5e-srd"
ABILITIES = ("str", "dex", "con", "int", "wis", "cha")
DAMAGE_TYPES = r"Acid|Bludgeoning|Cold|Fire|Force|Lightning|Necrotic|Piercing|Poison|Psychic|Radiant|Slashing|Thunder"


def match(pattern, value):
    result = re.fullmatch(pattern, value)
    if result is None:
        raise ValueError(f"Unexpected SRD value {value!r} for {pattern!r}")
    return result


def subtitle(body):
    return next(line[1:-1] for line in body.splitlines() if line.startswith("_") and line.endswith("_"))


def table_rows(body):
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in body.splitlines() if line.startswith("|")]


def resolution_fields(effect, *, extract_roll):
    # Limit single-valued shortcuts to explicit base effects. Tables and embedded stat blocks
    # can describe several different outcomes with their own rolls.
    if "\n|" in effect or "\n##" in effect:
        return {}
    attrs = {}
    abilities = r"(Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma)"
    saves = set(re.findall(abilities + r" saving throws?\b", effect))
    if len(saves) == 1 and re.search(
        r"(?:makes?|succeed on) an? (?:DC \d+ )?" + abilities + r" saving throw\b", effect
    ):
        attrs["save_ability"] = saves.pop()[:3].lower()
    attacks = set(re.findall(r"\bmakes? a (ranged spell attack|melee spell attack)\b", effect, re.I))
    if len(attacks) == 1:
        attrs["attack"] = attacks.pop().lower()

    dice = r"\b\d+d\d+(?:\s*[+-]\s*\d+)?\b"
    if extract_roll and len(re.findall(dice, effect)) == 1:
        damage = re.search(
            r"\b(?:takes?|taking|deals?|dealing) (" + dice + r") (" + DAMAGE_TYPES + r") damage\b", effect
        )
        healing = re.search(
            r"regains (?:a number of )?Hit Points equal to (" + dice + r")( plus your spellcasting ability modifier)?",
            effect,
        )
        fixed_healing = re.search(r"regains (" + dice + r") Hit Points\b", effect)
        types = {t.lower() for t in re.findall(r"\b(?:" + DAMAGE_TYPES + r")\b", effect, re.I)}
        if damage and len(types) == 1:
            attrs.update(effect_dice=damage[1].replace(" ", ""), damage_type=damage[2])
        elif healing:
            attrs["effect_dice"] = healing[1].replace(" ", "")
            if healing[2]:
                attrs["effect_modifier"] = "spellcasting ability modifier"
        elif fixed_healing:
            attrs["effect_dice"] = fixed_healing[1].replace(" ", "")
        if "effect_dice" in attrs:
            attrs["effect"] = next(p.strip() for p in effect.split("\n\n") if re.search(dice, p))
    return attrs


def spell(body, fields):
    heading = match(r"(Level (\d) (\w+)|(\w+) Cantrip) \((.+)\)", subtitle(body))
    components, _, material = fields["Components"].partition(" (")
    attrs = {
        "spell_level": int(heading[2] or 0),
        "school": heading[3] or heading[4],
        "classes": heading[5].split(", "),
        "casting_time": fields["Casting Time"],
        "ritual": "or Ritual" in fields["Casting Time"],
        "spell_range": fields["Range"],
        "components": components.split(", "),
        "duration": fields["Duration"],
        "concentration": fields["Duration"].startswith("Concentration"),
    }
    if material:
        attrs["material"] = match(r"(.+)\)", material)[1]
    effect = body.split("- **Duration:** ", 1)[1].partition("\n")[2]
    base_effect = re.split(
        r"^_\*\*(?:Cantrip Upgrade|Using a Higher-Level Spell Slot)\.", effect, maxsplit=1, flags=re.M
    )[0]
    attrs.update(resolution_fields(base_effect, extract_roll=fields["Duration"] == "Instantaneous"))
    projectiles = re.search(r"\b(?:create|hurl) (\d+|two|three|four) (?:\w+ )?(?:rays|darts)\b", base_effect)
    if projectiles:
        count = projectiles[1]
        attrs["projectiles"] = int(count) if count.isdigit() else {"two": 2, "three": 3, "four": 4}[count]
    target = re.search(r"\bEach (?:dart|ray) (?:strikes|targets) an? (creature|object) of your choice\b", base_effect)
    if target:
        attrs["target_kind"] = target[1]
    return attrs


def creature(body):
    # Some spellcasting actions also contain bold labels. Read only the stat block.
    header = body.partition("\n## ")[0]
    fields = dict(re.findall(r"^- \*\*(.+?)\*\* (.+)$", header, re.M))
    size, kind, alignment = match(r"(\w+(?: or \w+)?) (.+), ([^,]+)", subtitle(header)).groups()
    hp, dice = match(r"(\d+) \((.+)\)", fields["HP"]).groups()
    cr, pb = match(r"([\d/]+) \(.+; PB \+(\d+)\)", fields["CR"]).groups()
    scores = {row[0]: row[1:] for row in table_rows(header)}
    attrs = {
        "size": size,
        "creature_type": kind,
        "alignment": alignment,
        "ac": int(fields["AC"]),
        "hp": int(hp),
        "hp_dice": dice,
        "challenge_rating": cr,
        "proficiency": int(pb),
        **dict(zip(ABILITIES, map(int, scores["**Score**"]), strict=True)),
        "save_modifiers": dict(zip(ABILITIES, map(int, scores["**Saving Throw**"]), strict=True)),
    }
    walking, *movement = fields["Speed"].split(", ")
    attrs["speed"] = int(match(r"(\d+) ft\.", walking)[1])
    for mode in movement:
        speed = re.fullmatch(r"(Burrow|Climb|Fly|Swim) (\d+) ft\.( \(hover\))?", mode)
        if speed:
            attrs.setdefault("movement_speeds", {})[speed[1].lower()] = int(speed[2])
            if speed[3]:
                attrs["hover"] = True
        else:
            # Form-dependent speeds and the GM's choice of movement retain their conditions.
            attrs.setdefault("movement_options", []).append(mode)
    attrs["passive_perception"] = int(match(r"(?:.*; )?Passive Perception (\d+)", fields["Senses"])[1])
    if "Initiative" in fields:
        attrs["initiative"] = int(match(r"([+-]\d+) \(\d+\)", fields["Initiative"])[1])
    if "Skills" in fields:
        skills = [pair.rsplit(" ", 1) for pair in fields["Skills"].split(", ")]
        attrs["skill_modifiers"] = {name.lower().replace(" ", "_"): int(value) for name, value in skills}
    for label in ("Senses", "Languages", "Resistances", "Immunities", "Vulnerabilities", "Gear"):
        if label in fields:
            attrs[label.lower()] = fields[label]
    return attrs


def weapon(body, fields):
    category = next(line.removesuffix(" Weapons") for line in body.splitlines() if line.endswith(" Weapons"))
    damage, damage_type = fields["Damage"].split()
    props = [] if fields["Properties"] == "—" else fields["Properties"].split(", ")
    ability = "str" if category.endswith("Melee") else "dex"
    attrs = {
        "weapon_category": category,
        "attack_ability": "str or dex" if "Finesse" in props else ability,
        "damage_dice": damage,
        "damage_type": damage_type,
        "properties": props,
        "mastery": fields["Mastery"],
        "weight": fields["Weight"],
        "cost": fields["Cost"],
    }
    if distance := re.search(r"Range (\d+/\d+)", fields["Properties"]):
        attrs["range"] = distance[1] + " ft."
    return attrs


def armor(body, fields):
    category = next(line.partition(" (")[0] for line in body.splitlines() if " to Don" in line)
    formula = fields["Armor Class (AC)"]
    attrs = {"armor_category": category, "armor_class": formula, "weight": fields["Weight"], "cost": fields["Cost"]}
    if formula.startswith("+"):
        attrs["ac_bonus"] = int(formula)
    else:
        attrs["base_ac"] = int(formula.split()[0])
        attrs["stealth_disadvantage"] = fields["Stealth"] == "Disadvantage"
        if cap := re.search(r"\(max (\d+)\)", formula):
            attrs["max_dex_bonus"] = int(cap[1])
        if fields["Strength"] != "—":
            attrs["strength_requirement"] = int(match(r"Str (\d+)", fields["Strength"])[1])
    return attrs


def magic_item(body):
    kind, rarity, attunement = match(
        r"([\w ]+(?: \([^)]*\))?), (.+?)(?: \((Requires Attunement.*?)\))?", subtitle(body)
    ).groups()
    attrs = {"magic_item_category": kind, "rarity": rarity, "requires_attunement": attunement is not None}
    if attunement and attunement != "Requires Attunement":
        attrs["attunement_requirement"] = attunement.removeprefix("Requires Attunement by ")
    return attrs


def entry(path, body, gear_weights):
    section = path.parts[0]
    fields = dict(re.findall(r"^(?:- )?\*\*(.+?):\*\* (.+)$", body, re.M))
    if section == "Spells":
        return "spell", spell(body, fields)
    if section == "Monsters":
        return "creature", creature(body)
    if section == "Magic Items":
        return "item", magic_item(body)
    if section == "Equipment":
        if path.parent.name == "Weapons":
            return "weapon", weapon(body, fields)
        if path.parent.name == "Armor":
            return "armor", armor(body, fields)
        if path.stem in {"Adventuring Gear", "Mounts and Vehicles"}:
            return "text", {}
        attrs = {"cost": fields["Cost"]}
        if weight := fields.get("Weight", gear_weights.get(path.stem)):
            attrs["weight"] = weight
        for label in ("Ability", "Utilize", "Craft", "Variants"):
            if label in fields:
                attrs[label.lower()] = fields[label]
        attrs.update(resolution_fields(body, extract_roll=True))
        return "item", attrs
    if section == "Feats":
        category, prerequisite = match(r"(.+) Feat(?: \(Prerequisite: (.+)\))?", subtitle(body)).groups()
        attrs = {"feat_category": category, "repeatable": "_**Repeatable.**_" in body}
        if prerequisite:
            attrs["prerequisite"] = prerequisite
        return "feat", attrs
    if section == "Species":
        return "species", {
            "creature_type": fields["Creature Type"],
            "size": fields["Size"],
            "speed": int(match(r"(\d+) feet", fields["Speed"])[1]),
        }
    if section == "Classes" and not path.stem.endswith(" Spell List"):
        traits = dict(row for row in table_rows(body) if len(row) == 2)
        return "class", {
            "primary_ability": traits["Primary Ability"],
            "hit_die": traits["Hit Point Die"].split()[0],
            "save_proficiencies": [s[:3].lower() for s in traits["Saving Throw Proficiencies"].split(" and ")],
        }
    if section == "Backgrounds":
        return "background", {
            "ability_scores": [s[:3].lower() for s in fields["Ability Scores"].split(", ")],
            "feat": fields["Feat"].partition(" (see ")[0],
            "skill_proficiencies": fields["Skill Proficiencies"].split(" and "),
            "tool_proficiencies": [fields["Tool Proficiency"].partition(" (see ")[0].strip("_")],
        }
    if section == "Gameplay" and not path.stem.startswith(("Example ", "Sample ")):
        if path.parent.name == "Poison":
            return "item", {"poison_type": subtitle(body).removesuffix(" Poison"), "cost": fields["Cost"]}
        attrs = {"hazard_type": subtitle(body)}
        if path.parent.name == "Traps":
            attrs.update(trigger=fields["Trigger"], duration=fields["Duration"])
        return "hazard", attrs
    # Spell lists, service tables, trinkets and the example indexes are reference documents.
    return "text", {}


def prepared_world():
    _front, gear = split_front_matter("Adventuring Gear.md", (WORLD / "Equipment/Adventuring Gear.md").read_text())
    weights = {name: weight for name, weight, _cost in table_rows(gear)}
    files = {}
    for path in sorted(WORLD.rglob("*.md")):
        relative = path.relative_to(WORLD)
        source = path.read_text()
        if relative == Path("world.md"):
            files[path] = source
            continue
        front, body = split_front_matter(str(relative), source)
        try:
            kind, attrs = entry(relative, body, weights)
        except (KeyError, ValueError, StopIteration) as exc:
            raise ValueError(f"{relative}: {exc}") from exc
        if kind == "text":
            front.pop("type", None)
        else:
            front["type"] = kind
        if attrs:
            front["attributes"] = attrs
        else:
            front.pop("attributes", None)
        files[path] = file_text(front, body) if front else body
    return files


def prepared_files():
    files = prepared_world()
    edition = parse_world_folder(WORLD.name, [(p.relative_to(WORLD).as_posix(), s) for p, s in files.items()])
    rule = parse_rule_folder([("rule.md", (SAMPLES / "rules" / WORLD.name / "rule.md").read_text())])
    if edition.edition.rules != rule.system:
        raise ValueError("Catalog and rule manifest declare different systems")
    schema = resolve_rule_schema(rule.system, extra_doc_types=rule.doc_types)
    for doc in edition.documents:
        definition = schema.doc_type(doc.doc_type)
        if definition is None:
            raise ValueError(f"{doc.name}: unknown document type {doc.doc_type}")
        properties = {p.key: p for p in definition.properties}
        for key, value in doc.attributes.items():
            if key not in properties or not properties[key].accepts(value):
                raise ValueError(f"{doc.name}: {key}={value!r} does not match the {doc.doc_type} schema")
    catalog_ids = {d.id for d in edition.documents}
    binding = asdict(edition.binding)
    for manifest in sorted((SAMPLES / "play").glob("*/module.md")):
        front, body = split_front_matter(str(manifest), manifest.read_text())
        sources = front.get("world_sources", [])
        own = next((s for s in sources if s["world_id"] == edition.binding.world_id), None)
        if own is None:
            continue
        if own != binding:
            own.update(binding)
            files[manifest] = file_text(front, body)
        other_pins = {s["snapshot_id"] for s in sources if s is not own}
        for path in manifest.parent.rglob("*.md"):
            meta, body = split_front_matter(str(path), path.read_text())
            source = meta.get("source")
            if not source or source["snapshot_id"] in other_pins:
                continue
            if source["document_id"] not in catalog_ids:
                raise ValueError(f"{path}: unknown SRD document {source['document_id']}")
            if source["snapshot_id"] != edition.binding.snapshot_id:
                source["snapshot_id"] = edition.binding.snapshot_id
                updated = file_text(meta, body)
                files[path] = updated if body else updated.rstrip("\n") + "\n"
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="update the catalog and adventure edition references")
    args = parser.parse_args()
    updated = prepared_files()
    changed = [p for p, content in updated.items() if p.read_text() != content]
    if args.write:
        for path in changed:
            path.write_text(updated[path])
    elif changed:
        raise SystemExit(f"{len(changed)} stale SRD files, starting with {changed[0].relative_to(SAMPLES)}")


if __name__ == "__main__":
    main()
