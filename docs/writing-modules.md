# Writing a Fireside module

English | [简体中文](writing-modules.zh-CN.md) · [Fireside](../README.md)

The last ferry has the clinic's medicine aboard. The pier keeper has vanished. At the waterline, the first of three white stripes is already dry.

**What would make you let the boat go?** That question gives the players a reason to look around, two things worth protecting, and a decision the author can leave open. Start there. You can write the history of the port later.

This guide builds a two-player adventure called *Last Ferry*. It works with a human GM or AI hosting, with no rulebook required. To play it, save the six Markdown blocks below under the indicated names, put the files at the root of a ZIP, and import it as a new module in the workshop. You can also use the sections as a checklist for a draft you already have.

### Write in Obsidian

Keep one adventure in its own vault subfolder. The [Fireside module skill](../skills/fireside-module/SKILL.md) can look up your local workshop, write linked notes and test the resulting ZIP. To install it for Codex from the repository root, run `mkdir -p ~/.codex/skills` and `ln -s "$PWD/skills/fireside-module" ~/.codex/skills/fireside-module` once. In a new session, invoke `$fireside-module` with the folder and the rules and worlds you want to use.

You can also run the helper directly. From the repository root, set `tool="$PWD/skills/fireside-module/scripts/module.py"` and `folder="$HOME/My vault/Last Ferry"`, adjusting the path. Use this checkout's synced backend or set `FIRESIDE_PYTHON` to the Python executable containing a matching Fireside installation.

1. Run `python3 "$tool" catalog` to see saved rules and worlds. For a different workshop, add `--home "/path/to/home"` before each command. Looking something up is independent of binding it. A bound edition travels in full with its media.
2. Save the six notes below under `"$folder"` or try a separate, playable example with `python3 "$tool" init "$folder"` in an empty folder. The default includes every non-hidden Markdown note outside the assets folder. Use the [include list](../skills/fireside-module/references/authoring.md) to keep drafts out.
3. Run `python3 "$tool" check "$folder" --strict` as you write. When ready, run `python3 "$tool" pack "$folder" --strict --out "$HOME/adventure.fireside.zip"`. The command installs the exact archive in a temporary home before saving it. Use the workshop's module import action to play it. Keep the original notes for the next revision.
4. To check an existing archive without rebuilding it, run `python3 "$tool" verify-zip "$HOME/adventure.fireside.zip" --strict` and compare its SHA-256 with the original.

## 1. Give the table a decision in the opening

Write the opening twice. The **title page** tells prospective players what they are signing up for. The **first scene** puts the characters in a specific place at a specific moment, with something they can act on even if they skipped the title page. Stop before a player character speaks or decides.

### `module.md`

The body gives the host a short premise and a path to the important documents. The `front_page` value is the exact relative path to a local text document. Link to documents by their unique names with `[[Name]]`. Keep a changing fact such as a countdown in one place and link to it elsewhere.

```markdown
---
title: Last Ferry
front_page: Crossing.md
---

The two people on shore must decide when to release the ferry and what
to do about the missing keeper. Start at [[Landing]]. Read [[GM guide]]
for the tide, the keeper's whereabouts and the consequences of leaving.
```

### `Crossing.md`

The first prose paragraph supplies the lobby excerpt, up to 140 characters. The whole page is public. An AI seat receives the introduction too.

```markdown
---
name: Crossing
type: text
---

The island needs its medicine tonight. The last ferry is ready, the tide
is falling, and the pier keeper has missed his shift for the first time.

Two shore workers have a few minutes to make a decision together.
```

### `Landing.md`

Give the opening a location document of its own. A cup rolling across the boards offers a direction to follow. A lever gives the players something to try. Both details can matter without telling anyone which choice to make.

```markdown
---
name: Landing
type: text
---

At dusk on the mainland landing, the ferry pilot waits for the signal
from shore. The clinic's medicine is already aboard. The keeper, Lin,
has missed the final inspection. Both shore workers are still on the pier.

Lin's enamel mug rolls out of the empty booth and catches against an
iron grating. A mooring rope hangs beside it. Across the gangway a long
pry bar lies on deck. The top white stripe on the tide gauge is dry.

The pilot raises a hand toward [[Mara]]. Give her the first choice.
```

## 2. Give each seat something worth saying

A name, aliases and a summary can appear before play. Use them to describe a role someone would like to take. The card body reaches that character's controller. Put a motive, a useful fact and room for doubt there. A character who has never learned a secret should have no mention of it on their own card, even as a reminder to keep quiet.

### `Mara.md`

```markdown
---
name: Mara
type: character
meta:
  seat: player
summary: Dispatcher on shore, responsible for the last crossing.
---

The clinic is down to its last dose. You promised a delivery tonight.
The pilot leaves when you wave the green flag. Once the bottom stripe
is dry, the ferry cannot cross until morning. You have the flag.
```

### `Jory.md`

```markdown
---
name: Jory
type: character
meta:
  seat: player
summary: Carpenter who maintains the landing with Lin.
---

Lin took the blame for your last bad repair. You want him home safe.
You two use a work signal when the machinery drowns out speech.
Two quick taps, a pause and a third tap mean someone is trapped.
A loose board can make a single tap in the wind.
```

A character with `meta.seat: player` can have a human or AI controller. Use `npc` for an independent NPC who needs a seat, a turn and private knowledge. A figure who only needs to answer a question can stay an extra, voiced by the host. Lin and the pilot are extras here.

The pilot’s raised hand asks Mara one question. Can the boat go? Give her room to answer. On an NPC card, separate what the speaker wants now from the concessions they might make if challenged. Say what would bring them to bargain and where they’d draw the line.

## 3. Write what changes at the table

For each important discovery, work backward from what someone can **see, hear or do differently**. Then name the person who has access and what brings the evidence into reach. A private explanation can sit next to a playable result if their jobs are clear.

### `GM guide.md`

```markdown
---
name: GM guide
type: text
---

## Behind the grating

Lin is alive under the grating at [[Landing]]. A bent hinge has pinned
his boot. He cannot shout over the engine. The pilot cannot see him.

## Time and choices

One of three stripes is dry. Each sustained task exposes one more stripe.
Resolve the task first, then show the new waterline. A joint task costs
one interval. Talking, looking around and waving the flag take no time.
The green flag sends the ferry immediately while fewer than three
stripes are dry. Both workers remain ashore. The bar leaves with the boat
unless someone brought it ashore. At three dry stripes the ferry stays.

## What reaches the workers

- From the booth, a glance shows the mug and the ironwork. A thorough
  search of the booth costs one interval. Only the empty hook for Lin's
  mug swings in the draft. The floor slopes toward the grating.
- Kneeling by the grating and listening takes no time. Everyone nearby
  hears two quick taps, a pause and one more. Only [[Jory]] knows the
  signal. Let Jory decide whether to explain it.
- Looking through the grate with a light reveals Lin and his trapped boot
  to whoever looks. A direct look works even before anyone hears the taps.

## Getting help

Fetching the bar costs one interval. With the bar, freeing Lin costs one
more. With the mooring rope and a second pair of hands, the workers can
haul the grate up together in one interval without the bar. A plan that
gets the same leverage works just as well. If the workers call the harbor
crew, Lin is safe in their care, but they cannot free him until after dark.

## Closing

Close once the crossing is settled and Lin is free, in the crew's care,
or deliberately left behind. If the boat has sailed, finish any rescue
still in progress on shore. Show where the medicine is tonight.
Close on what the workers know. If they never found Lin, the booth
is empty and the log still lists him as missing. His whereabouts remain
unknown to them. If they found him, show who took over or helped him out.
```

Try the dilemma before adding more material. Fetching the bar and immediately using it costs both remaining intervals. Fetching it, sending the ferry and then using it is also possible. The same facts support both decisions. The host can resolve a third plan by asking what supplies leverage, who is present and how much time it takes.

## 4. Make a miss useful without giving away the answer

When a search fails or someone lacks access, give the host one true sentence about how far the character got and what they can observe there. Read each outcome aloud on its own. A player who hears “you found neither the ledger nor its torn page” now knows exactly what to ask about. If a player already asked for the ledger, answering that part directly is useful. The torn page can stay a surprise.

| Situation | What the host needs | What a player can hear |
| --- | --- | --- |
| A search turns up nothing | A letter is sewn inside the lining. Only opening the seam exposes it. | “The pockets are empty. The lining bunches under your thumb.” Use the last sentence only if the seam is meant to be noticeable. |
| Two witnesses share a sound | Both hear the taps. One knows the signal. | Describe the rhythm to both. Give the meaning only to the witness who recognizes it. |
| An event is still one action away | The next completed repair starts the engine. | “One coupling is still loose.” Save the roar for when it starts. |
| A player asks about a known possibility | They previously saw a red scarf. The owner is unknown. | “The scarf is gone. The hook is bare.” |

When a check matters, keep the trigger, rule, cost and outcomes together. For example, in a module bound to a d20 rulebook, picking a lock before the patrol returns might take one interval and require a total of 13. On success the door opens quietly. On failure it stays shut and boots sound on the stairs. For a roll already made, record the dice used, modifiers, final total and resulting state once. Keep any secret consequence out of the reason players see before rolling.

Read a public roll aloud in order, from the actor through the reason, basis, target and result. If only Mara recognizes the figure in oilskins, keep “figure in oilskins” on every public roll. Switch to “harbor inspector” once the identity is public. Could the reason alone give the inspector away?

Agree on what the roll settles. If the question is “Can we get through before the patrol arrives?”, a failure brings the patrol to the door. Switching picks will no longer buy a quiet entrance. The players can still hide, bargain or flee. This gives a missed roll a consequence and makes the next decision a new one.

## 5. Decide what belongs in the module and what belongs in a prompt

| Question | Where it belongs |
| --- | --- |
| Would this still be true on a different adventure with different characters? | A general hosting principle, such as keeping each audience's knowledge separate. |
| Who learned this particular signal, and when can someone hear it? | A character card and the corresponding scene or GM guide. |
| How tense, talkative or descriptive should the host be? | The hosting style chosen for the game. |
| How do we tell whether the scene worked? | A separate playtest note with expected outcomes. Keep it outside the adventure. |

The Director can plan with the truth. The Narrator needs what each audience can perceive now. Write enough material to support both jobs. A heading marked “private” helps a reader find a passage. It does not enforce who receives a published message. In particular, a public action can reveal a private note just as easily as dialogue can. “She folds the report” leaves its contents to its owner.

Give the player the physical facts they would know. If a screen hides the pages and a switch opens the intercom, put that on the relevant cards or show it in the scene. Then test two choices. Can a player sign a report without revealing a word of it? Can the same player flip the switch and read it aloud?

## 6. Playtest from the seats

Open fresh games for opposite choices. Change one fact at a time. Read what reached the players, including scene titles, clue titles, roll reasons and the opening before anyone posted.

| Try this | Check the result |
| --- | --- |
| Search the booth, then listen at the grate. | One interval passes. The empty booth gives a direction. The taps are audible. Mara still needs Jory to explain the code. |
| Look through the grate first, then use the rope together. | A direct look reveals Lin. The rescue costs one interval. The ferry can still sail. |
| Fetch the bar and lift the grate before signaling. | Lin is freed. The bottom stripe dries. The medicine stays ashore. |
| Fetch the bar, signal, then lift the grate. | The medicine sails and the bar is still on shore. Play continues until the rescue is settled. |

Check both halves of each secret. Before the trigger, can anyone infer the answer from an unexpected detail? After the trigger, did the right person actually learn it? An unanswered question fails the second check. Keep the original draft when you revise, publish a new version and open fresh tables. Existing games retain the version they started with.

Try each route on its own. Skip the taps and shine the light through the grate. If a rewrite makes hearing the signal a prerequisite for seeing Lin, it has closed a route.

For a larger example, see the [statue room in the bundled adventure](../backend/packages/fireside-samples/src/fireside_samples/play/sunken-belfry/场景/03-statues.md). Compare what everyone sees with the inscription known by one character, and what changes if the group forces the door.

## 7. Carry a choice into the next chapter

Suppose the next morning brings an inquiry into the accident. Start a new section in the GM guide. Carry over the departure, the location of the medicine and Lin’s condition separately. A rescue tells you nothing about whether the ferry sailed.

| What the host needs | A possible continuation |
| --- | --- |
| What happens on arrival? | At first light the inspector asks for last night’s departure entry. If the boat stayed, that line is blank. |
| Who can check it? | Mara has the ledger. Jory can inspect the hinge while the tide is low. Each can act without waiting for the other to finish an interview. |
| What can a witness establish? | A deckhand heard a crash from the pier. He was facing the water. If asked who bent the hinge, he can point out where he stood. |
| Where does an investigation lead? | From his post the grate is out of sight. A short walk along the pier reaches the hinge. Up close, a fresh scrape crosses a patch of old rust. Its cause is still open. |
| What changes if they wait? | At noon the water covers the hinge. The ledger remains available. The next low tide is at dusk. |

When shortening a note, check which words carry the evidence. “A scrape and some rust” loses the fact that the fresh scrape **crosses** the old rust. Compare what a player can infer from each draft. Keep any exceptions and limits on that conclusion.

Put the **arrival condition and its immediate consequence** near the start of the location. Link to the full procedure or table there. A chapter index helps a host find a rule once they know they need it. A line about the inspector tells them when to look.

Give the entry a short, distinctive title and use that exact title in the link. “When the inspector checks the departure, see [[Night log]]” still works if the book is repaginated. A page number or a shortened chapter title can be hard to find in a large library.

Decide when the distance between two actions matters. If “I go and check the hinge” safely gets the character there, let them see the scrape. If stepping onto the grating could dislodge it, show the loose edge from the pier and give the player a chance to choose a safer approach. Name who is holding the ledger at that moment. Moving it onto the inspector’s desk can settle a choice Mara has yet to make.

Play beyond the first change of scene. At each crossing, check who actually went along and whose view shows the arrival. If someone stayed behind, record where they are and how they can rejoin. A quiet player may have lost sight of the scene entirely.

Record the last new fact the party learned, whose choice changed the situation, who has yet to act and what changed while they were away. If several witnesses in a row can only say “I heard it somewhere,” give one of them a place the players can check. If a player spends the whole chapter listening, give them an opportunity tied to something only they have or recognize.

### What can the clerk say now?

Mara asks the dock clerk, “Did you see who bent the hinge?” Nell didn’t. She can still be a good witness.

Try saying her answer aloud in two versions of the scene. If you have written “Nell is happy to show everyone the work order” on one page and “The crew’s records are confidential” on another, both versions may sound equally plausible. Give her a reason to distinguish the two visits.

> Nell protects the crew’s privacy. Until she has checked a signed release covering both visitors, she can say she never saw the accident. She keeps the crew’s work to herself. The office door is shut.
>
> Once Nell has checked the release, a question about the hinge reminds her to mention that a crew replaced the pin last week. She offers to fetch the work order from her desk.
>
> Nell has only read the front. Turning the sheet over reveals the initials TW and a violet thumbprint. They identify the crew leader. Who bent the hinge remains an open question.

Put the condition beside **what the witness does**. A visitor can present a form, the clerk can verify it, and the player can decide whether to inspect the paper. Those are separate actions. If the full entry lives elsewhere, link to it where the clerk checks the release. A list of everyone in town gives little reason to open that particular page at that moment.

Give Nell four columns in the GM guide for what she **knows**, **suspects**, **cannot know** and **must conceal**. Here the suspicion column can stay blank. Once she verifies the release, a question about the hinge prompts her to mention the repair and offer the sheet right away. Ask which side she read, either at the same time or later. She can answer without another roll.

Play the exchange with an unsigned draft, then with the signed copy. Check the description of the room, the witness’s gestures and the first thing the players hear. A glance at a labeled folder can spoil a perfectly discreet refusal. On the second visit, see whether the party actually gets a way to check the repair. If the clerk merely repeats “I didn’t see it,” look at which page the host had in front of them before rewriting her line.

Sometimes one ordinary gesture is enough. A carpenter who recognizes their own work by the underside of a joint might turn over the piece on their bench while answering. Leave it to the players to try that on the damaged hinge.

In a playtest in another village, we gave a mender one habit. Asked about a patch, she turned over the sleeve she was sewing to show how she recognized her finishing stitches. One party went straight to the cuff of the unknown traveler. At a second table without that sentence, the players invited her along and asked each other’s permission before turning the cuff. In both games the shell button reminded her of a young man who helped row the boat. Only when she saw the traveler’s face did she recognize her nephew. Give each observation a limit. Remembering a piece of clothing can give her a reason to take a closer look.

Now let a player read the initials out loud. If the only fact on Nell's card is “she has never seen the back”, she might keep saying that forever. Give her one more sentence. “When someone tells Nell what they saw on the back, she can repeat it and say who told her. She still cannot vouch for the handwriting.” Try the same exchange with the player reading silently. Check both the first answer and what the other player heard while the page was turned.

### What still holds on the way back?

At the toll booth, the collector knows the fare. How does he know whether to charge Mara again? Put the record he checks beside the rule he applies.

> Before collecting the fare, the pilot checks the passenger list. Mara’s outward fare is marked paid. Jory’s line is blank. A return crossing needs a fresh ticket.

Mark the scope of the payment and what would make a new one due. If the characters pay during play, use the current entry. Try the same journey once with a paid ticket and once without. Listen for a second demand several scenes later, when the opening conversation is far behind.

### Who actually picked it up?

The pilot puts two ferry tokens on the counter. One is for Mara and one is for Jory. Mara pockets hers and leaves the other for Jory. Where is the second token when the tide comes in?

State who holds each object at the start and what changes hands on acceptance. Here the pilot can point to the token on the counter. Jory can still take it, refuse it or give it to a passenger. If the rules track possessions on character sheets, check the sheets after Mara acts. Only her inventory should have gained a token. Try the scene again with Mara asking about the fare and leaving both tokens in place. Neither inventory should change.

Compare the narration, the recorded changes and the next use of the item. A line saying that someone pocketed a token can sound right even if their sheet never changed.

Try saying “I’ll put it back when I’ve read the date” while picking up the token. Ask the pilot where he found it yesterday, then where Jory should look for it now. In the second run, put it back before asking. If the pilot gives the same answer twice, read the intervening narration. The host may already have returned the token on the player's behalf.

### Make elapsed time visible

If an adventure runs on a deadline, put the cost of an action and the change a player can see together in the host premise. Link to that same sequence from the scenes where time can pass. Include the things players can do for free.

In a bridge repair game, one interval of work left two intervals to spare. The host got the count right, yet the fog stayed at the carved fish’s tail. The players were using that carving to decide when to stop. We moved the sequence beside the rule for spending time. Fog touches the tail at the start, covers the belly after one interval and leaves only the eye visible after two. To test it, finish one job and look at the carving again. Looking costs no time. Both descriptions should put the fog at the belly.

### A night with two independent checks

Suppose the ferry stayed. The workers agree to guard the cargo for eight hours. One bad roll on a regional weather table affects the whole coast. A separate check for a loose mooring concerns this pier. Put both triggers beside the decision to stay.

> At the start of the night, roll once on the coastal weather table. For every four hours spent at the pier, roll a d6. On a 1 the stern line slips. The worker on duty hears the rope whipping against the piling and has a chance to act.

State each trigger in one place and check every linked summary against it. “Check the line if the weather turns” would skip both checks on a calm night. If the watch continues, check the line at hours four and eight in any weather. A shift change after three hours leaves one hour until the first check. Try one uneventful night and one interruption. Check who was on duty and whether play stopped in time for them to respond.

Give the host everything needed to read the result. If a table gives map coordinates, include the map or a short key that turns them into places. Mark an approximate substitute as such. A worker can see a loose line here. News of damage across the bay may arrive only when the first boat docks. Name a witness who can say where to look, and say how far their knowledge goes.

### Let the players finish with a question open

Separate the job the party accepted from the larger mystery. The workers can account for the cargo and hand responsibility to the relief crew without learning who bent the hinge. If both accept that result and sign off, give the outcome of the shift and leave the hinge for a possible return. If Jory asks for one more look or Mara is waiting for his answer, leave that decision in play.

The last paragraph still has an audience. If the workers have never seen Lin under the grate, close on the empty booth and the log entry listing him as missing. If they found him by lamplight, they can describe his trapped boot. Give the host a detail for each ending so that accepting a loss does not also reveal the solution.

Try identical openings twice. Change just the reply to “Shall we call it a night?” Check that accepting the outcome ends the game, that a request to continue leaves it open, and that everyone present can read the result. Read the closing summary as well as the last scene.
