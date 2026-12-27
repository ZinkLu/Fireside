# A small open rule pack

Choose an edition that permits adaptation and redistribution. For CC BY, put the title, authors, source URL, license version and link, required notices, changes and earlier credits in `Credits.md`. Check art and setting rights separately. Keep the pack outside the adventure folder.

Start with `rule.md` and add typed properties for the values the table will revisit.

```yaml
---
system: harbor
title: Harbor Watch
doc_types:
  - key: character
    label: Character
    properties:
      - {key: watch, kind: number}
      - {key: stress, kind: list}
---
```

In `Watch.md`, mark the short procedure as core so the Narrator has it at the start. Keep scenario triggers, witness permissions and individual deadlines in the adventure. The roll below applies when someone attempts the crossing in fog. Hearing about the route doesn't trigger it.

```markdown
---
type: text
attributes: {core: true}
---
When crossing in fog, roll 2d6 plus watch. At 8 or more, cross safely.
Otherwise choose to retreat or mark one empty stress box to cross. Clear marked boxes at rest.
```

Give a character `attributes: {watch: 1, stress: [false, false]}`. Set `rules: harbor` in the adventure's `module.md`. With Fireside's environment active and absolute paths for the tool, rule folder and adventure, test offline in a disposable home.

```sh
(
  set -eu
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  export FIRESIDE_HOME="$tmp/home" FIRESIDE_MODEL=test
  python -m zipfile -c "$tmp/rules.zip" "$rules/rule.md" "$rules/Watch.md" "$rules/Credits.md"
  fireside rules import "$tmp/rules.zip"
  python "$tool" schema --rules harbor --type character
  python "$tool" pack "$folder" --strict --out "$tmp/game.zip"
  python "$tool" verify-zip "$tmp/game.zip" --strict
)
```

## Dice and state

- **Fate** uses `4dF` with faces −1, 0, +1. Write `4dF+2+2` for approach +2 and a paid invoke +2. Debit the point once. Record an accepted compel separately. Mark the chosen stress box and clear its mark at recovery, keeping consequences separate.
- **Forged in the Dark** uses `Nd6kh1` for two or more dice and `1d6` for one. At zero dice roll `2d6kl1` and disallow criticals. Two sixes in a positive pool can be critical even though only one is kept. In `calculate`, inspect the matching roll before another roll intervenes.
- **GUMSHOE** grants the core lead automatically when the relevant investigative ability is used, even at zero remaining pool. Keep the rating intact. Spend from the pool only for an agreed extra benefit. Record any general test spend before rolling.

```python
r = roll_details[-1]
critical = r["formula"].lower() != "2d6kl1" and r["faces"].count(6) >= 2
[r["total"], r["kept"], critical]
```

Return JSON lists for multiple results. `rolls[-1]` is still the last total. Save each change with `set_doc`, for example `set_doc("Rowan", "stress", [False, True])` and later `set_doc("Rowan", "stress", [False, False])`. A direct edit to the sandbox copy disappears.
