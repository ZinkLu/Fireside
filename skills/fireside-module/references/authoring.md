# A playable folder

Use UTF-8 Markdown, YAML front matter and relative paths with forward slashes. Start with the [complete starter](../assets/starter/module.md) or adapt the following patterns. Names in examples are replaceable.

## What the table reads

The root file is `module.md`. The title has 1–200 characters. Its body is the host premise. Put the starting place and a direct link to the first decision here. The public page is a **local text note**, selected by exact relative filename including `.md`. Its first prose paragraph provides the lobby excerpt of up to 140 characters. The full introduction can reach players and AI seats. Check the title, excerpt and images for spoilers.

```markdown
---
title: Lantern Keep
front_page: Welcome.md
tree_order:
  - Welcome.md
  - Cast/
  - Cast/Rowan.md
  - Gate.md
---

Start at [[Gate]] just before sunset. Read [[Watch rules]] when the horn sounds.
```

The example needs the four named notes, including `Watch rules.md`. The optional `tree_order` sets display and seat order. Unlisted notes still ship. To limit packaging use the skill's `include` field instead, for example `include: [Welcome.md, Cast/Rowan.md, Gate.md, Watch rules.md]`. Omit `module.md` from that list. Use one module per subfolder. Leave private planning material outside the selected notes. The importer accepts up to 500 Markdown files including the manifest, 500,000 characters per entry and a ZIP up to 64 MiB.

## Characters and notes

A note's basename supplies its name and the default type is `text`. A unique name makes it easier to read a linked note during play. Use `[[Name]]`, `[[Name|label]]` or `[[Folder/Name]]` for a duplicate. Use the declared note name without the file extension. Prefer ordinary note links to headings, block anchors and note transclusions. Keep important details in the body, which the host can read when needed.

```markdown
---
name: Rowan
type: character
aliases: [The courier]
meta:
  seat: player
---

You promised to bring the mail before the horn. You saw smoke from the north road. Your sister is still on that road. You have the only dry map.
```

- At least one character must hold a seat. A `player` or `npc` seat has its own controller and private perspective. Seated NPCs start off scene. Use an unseated `character` with no `meta.seat` for someone the host voices. Put only the knowledge that character may use in their card. Keep hidden causes and other people's secrets in host notes.
- Optional entry fields include `summary`, `attributes`, `aliases`, `avatar_ref` and typed `meta`. Put goals in prose. Use the active schema for additional document types and attributes. Obsidian `tags`, `cssclasses` and `cssclass` are stripped only in the package. Unknown entry fields can fail import.
- A module folder can contain nested notes. Put art in `assets/`. Hidden folders such as `.obsidian` stay out of the archive. Obsidian and HTML comments travel with the text. Strict checks flag comment markers so you can move private notes out before shipping. Symlinks are refused. An extracted export may include special pinned files under `.fireside/`.

## How to write for an AI host

Write the opening up to the first player choice. Establish where, when, the reason for being there, a visible change and what can be acted on. Leave the characters' decisions and dialogue to them. Give competing goals a cost. State what happens if the party waits, splits or finds another way.

For a deadline that governs the whole adventure, pair each step with what players can actually see in the host premise. Specify which actions advance time, what can happen in parallel and what costs no time. Link the procedure from each relevant scene. In a test, spend one interval, then have a player check the visible sign again without spending another.

Give a witness a reason to help or decline. Put the trigger in the sentence that describes sharing. At the point of use, name or link the **exact** note to read. Keep a visible observation, a way to verify it and the conclusion it can support separate.

> Until the courier shows the watch captain's seal, the keeper answers only that she saw smoke. Once she checks the seal, she offers the register from her desk. Only opening it to today's page shows an unscheduled departure. The keeper never saw who left.

Check an early visit and a later one. A refusal, gesture, scene title or roll description can reveal that a hidden record exists. Decide who can learn each fact and how it can reach another player. A missed check may rule out one possibility without creating a new clue. Let a character demonstrate a craft on their own work and leave the investigation to the players.

Distinguish personal observation from a later report. A keeper who never opened a letter can repeat the address a traveler read aloud and name the traveler as the source. Give the witness that transition when it matters. Play the exchange twice, once with a silent reader and once with the words spoken. Check the public narration between the private finding and the next reply as well as the reply itself.

Put a lasting change by the procedure that uses it again. Record who holds an item, what was merely offered, what payment covers, what renews an obligation and how an absent character can rejoin. Test a promise and the completed action separately. Have a witness recall the past, then ask about the present. At the end, show the consequences of what was actually learned. A party can accept an unresolved result. A pause or a new player-chosen objective can keep the game going.

### Check the whole disclosure window

Before the trigger, review everything from the opening through the failed attempt and the next voiced reply. Include scene titles, gestures, handouts, roll labels, reason, basis and target. Keep hidden consequences in private host instructions. Check each audience again after a private success, up to actual sharing.

- **Before** — “You find no false bottom or dispatch. The keeper denies seeing a courier.”
- **After** — “Dry grit sticks to your fingers. The drawer catches on the left rail.” The keeper says, “I swept this desk at dawn.”
- **Host only** — Lifting the rail exposes the recess. Reading the dispatch identifies the courier. Until each trigger, use only local observations, even in denials.

Link every named witness to a real note by exact basename, such as `[[Keeper]]` for `Keeper.md`. Never leave an NPC name as a lookup hint without a link. Never invent paths from headings such as `GM手册／洞口` or `GM手册「从车尾向前」`. Link `[[GM手册]]` and describe the action separately. For an unseated voice, write the smallest useful card.

```markdown
---
type: character
---
I swept the desk at dawn. I can demonstrate the jam if asked. I left before the mail came.
```

If Rowan reads privately, deliver the address to Rowan alone. Hand the floor to Rowan to decide what to share. After Rowan actually speaks to Kai, hand the floor to Kai. Neither the host nor the keeper speaks for a seat.

### Track simultaneous changes

Put the initial values, triggers and cues together on a linked note. Here `[[Gate]]` holds `cycle`, `time`, `alarm` and `key_holder`. Resolve each row once.

| Action | Cycle and time | Alarm | Custody and visible cue |
|---|---|---|---|
| Ask the time or offer the key | 1 at 2/4, free | 0/2 | Rowan still holds it. Two lamps burn. |
| Search while Kai watches | 1 at 2→3/4, one interval together | 0→1/2 only if the latch snaps | Rowan keeps it. A lamp dies. On a snap the guard turns. |
| Kai accepts and takes it | 1 at 3/4, free | unchanged | Set `key_holder` from Rowan to Kai. Show the handover. |
| Finish the fourth interval | Resolve cycle 1 at 4/4 first | At 2/2 the guard arrives | Last lamp dies. Stay in cycle 1 until the bell. |
| Bell actually sounds | 1→2, time 4→0 | reset to 0 | Four lamps relight. Kai keeps the key and memories persist. |

Keep later-cycle facts sealed until the reset. Check the balances again on a free question, including who can use the item.

### Compare two drafts

Pin one starting record **outside both ZIPs** in the same table setup. Freeze package hashes, scoring criteria, speaker order, exact player lines, pass policy, face sequence (or fixed faces by die size) and stop condition before play. Blind the labels. Compare delivered speaker/line pairs and actual rolls in the replays. Report the shared prefix, missed opportunities and unequal exposure separately. Score both drafts through the same decision before comparing full sessions.
