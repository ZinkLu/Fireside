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

Let the opening speaker make one immediate demand and hear a response. On each independent NPC's card, separate their position from concessions, leverage and knowledge that a specific challenge might bring out. Leave them free to refuse. Check the public introduction for a competing script. Try both silence and a question with several parts.

For a deadline that governs the whole adventure, pair each step with what players can actually see in the host premise. Specify which actions advance time, what can happen in parallel and what costs no time. Link the procedure from each relevant scene. In a test, spend one interval, then have a player check the visible sign again without spending another.

Give a witness a reason to help or decline. Put the trigger in the sentence that describes sharing. At the point of use, name or link the **exact** note to read. Keep a visible observation, a way to verify it and the conclusion it can support separate.

In host notes, give each disputed claim a row. A witness can know a fact and still have to conceal it. Put only usable knowledge on the speaker's card.

| Knows | Suspects | Cannot know | Must conceal |
|---|---|---|---|
| What they observed or heard, and from whom | What they infer and why, if anything | What lies beyond their vantage or access | Who may learn the fact and exactly when. Record any permitted cover story, the one detail it omits or changes and an existing way to check it. |

Separate facts due immediately at the trigger from those available on follow-up. Give every fact already due, even when players ask several questions at once. A follow-up adds no roll or cost.

> Until the courier shows the watch captain's seal, the keeper answers only that she saw smoke. Once she checks the seal, she offers the register from her desk. Only opening it to today's page shows an unscheduled departure. The keeper never saw who left.

Check an early visit and a later one. A refusal, gesture, scene title or roll description can reveal that a hidden record exists. Decide who can learn each fact and how it can reach another player. A missed check may rule out one possibility without creating a new clue. Let a character demonstrate a craft on their own work and leave the investigation to the players.

Distinguish personal observation from a later report. A keeper who never opened a letter can repeat the address a traveler read aloud and name the traveler as the source. Give the witness that transition when it matters. Play the exchange twice, once with a silent reader and once with the words spoken. Check the public narration between the private finding and the next reply as well as the reply itself.

Put a lasting change by the procedure that uses it again. Record who holds an item, what was merely offered, what payment covers, what renews an obligation and how an absent character can rejoin. Test a promise and the completed action separately. Have a witness recall the past, then ask about the present. At the end, show the consequences of what was actually learned. A party can accept an unresolved result. A pause or a new player-chosen objective can keep the game going.

### Check the whole disclosure window

For a miss or an audience without access, write one true sentence the host can repeat using **observable extent + present condition**. Keep uncertainty and hidden consequences in host notes. Review scene titles, gestures and handouts from the opening through the failed attempt and the next reply. After a private success, check each audience until the finding is shared.

- **Before** — “You find no false bottom or dispatch. The keeper denies seeing a courier.”
- **After** — “The drawer opens a hand's width before it catches on the left rail.” The keeper says, “I swept this desk at dawn.”
- **Host only** — Lifting the rail exposes the recess. Reading the dispatch identifies the courier. Until each trigger, use only local observations, even in denials.

Write the public roll label for the actor before and after identification. Keep “hooded figure” on every roll until the watch captain is publicly identified, then use “watch captain.” Read the **actor, reason, basis, target and result** aloud in order, then the next speaker's reply. What could a bystander infer even with all names removed?

Link every named witness to a real note by exact basename, such as `[[Keeper]]` for `Keeper.md`. Never leave an NPC name as a lookup hint without a link. Never invent paths from headings such as `GM手册／洞口` or `GM手册「从车尾向前」`. Link `[[GM手册]]` and describe the action separately. For an unseated voice, write the smallest useful card.

```markdown
---
type: character
---
I swept the desk at dawn. I can demonstrate the jam if asked. I left before the mail came.
```

If Rowan reads privately, deliver the address to Rowan alone. Hand the floor to Rowan to decide what to share. After Rowan actually speaks to Kai, hand the floor to Kai. Neither the host nor the keeper speaks for a seat.

### Track simultaneous changes

For each clock, record its starting value, what advances it and by how much, free actions, what happens at the limit and who notices. Here `[[Gate]]` holds `cycle`, `time`, `alarm` and `key_holder`. Resolve each row once.

| Action | Cycle and time | Alarm | Custody and visible cue |
|---|---|---|---|
| Ask the time or offer the key | 1 at 2/4, free | 0/2 | Rowan still holds it. Two lamps burn. |
| Search while Kai watches | 1 at 2→3/4, one interval together | 0→1/2 only if the latch snaps | Rowan keeps it. A lamp dies. On a snap the guard turns. |
| Kai accepts and takes it | 1 at 3/4, free | unchanged | Set `key_holder` from Rowan to Kai. Show the handover. |
| Finish the fourth interval | Resolve cycle 1 at 4/4 first | At 2/2 the guard arrives | Last lamp dies. Stay in cycle 1 until the bell. |
| Bell actually sounds | 1→2, time 4→0 | reset to 0 | Four lamps relight. Kai keeps the key and memories persist. |

Try the search twice, once with a snapping latch and once in silence. Both advance time. Only the snap raises the alarm. Keep later-cycle facts sealed until the reset. Check the balances again on a free question, including who can use the item.

### Check linked triggers and routes

Give each trigger one controlling note. Check every linked scene and summary against it for the same actor, alternatives, threshold, timing, first fact due, audience and follow-up terms. Keep each threshold beside the route it governs.

For a critical conclusion, block one route and test an independent route from the source without moving evidence. Flag missing alternatives or a shared dependency for the author.

### Revise an existing adventure

Keep a short review record outside the package.

- **Source fidelity** — Compare the original lines and each new summary in both directions. Preserve words that specify connections, direction, order, exceptions and the limits of a negative finding, along with quantities, units, costs and deadlines.
- **Access** — Try every previously sufficient action on its own and confirm that insufficient ones still fail. Check who can reach, hold and share the evidence. Remove any unintended prerequisite.
- **State and evidence** — At the first opportunity, record the state before and after, who spoke, who heard, any roll and result, and what changed hands or was refused. Ask again later and compare the answer with the record.
- **Scope** — Mark each difference as a correction, an intentional change, an unresolved contradiction or accidental drift. Retain the original where uncertain. Distinguish an untested branch from a wrong answer.

**Leave out** universal disclosure scripts, action caps, three-clue quotas, extra conversation rolls and invented leads that force progress after failure.

### Compare two drafts

Pin one starting record **outside both ZIPs** in the same table setup. Freeze package hashes, scoring criteria, speaker order, exact player lines, pass policy, face sequence (or fixed faces by die size) and stop condition before play. Blind the labels. Compare delivered speaker/line pairs and actual rolls in the replays. Report the shared prefix, missed opportunities and unequal exposure separately. Score both drafts through the same decision before comparing full sessions.
