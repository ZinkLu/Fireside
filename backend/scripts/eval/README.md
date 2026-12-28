# World Interpreter rubric v2

Run from `backend/`. Each fixture drives human seats through the table service. The real game room handles
the opening, Director, Narrator, other seats, Judge, voices, rolls and follow-up. An offline run should fail
the language and repetition redline. A zero exit code means the command completed. A failed fixture
is listed in `run.json` under `skipped` and the arm continues with a fresh checkpoint if opening failed.
An interrupted table with a replay gets a score and an `incomplete` entry. Either case returns exit code 1
after writing both matrices.

## Fast loop

```bash
uv run --locked python -m scripts.eval run --fast --arm offline --out /tmp/offline
uv run --locked python -m scripts.eval run --suite adventures --arm offline --out /tmp/adventures
uv run --locked python -m scripts.eval run --suite neutral --arm offline --out /tmp/neutral
uv run --locked python -m scripts.eval run --fast --arm luna --secrets ~/.fireside/secrets.yaml --out /tmp/luna
uv run --locked python -m scripts.eval run --fast --arm sol --out /tmp/sol
uv run --locked python -m scripts.eval run --include /tmp/luna --include /tmp/sol --out /tmp/compare
uv run --locked python -m scripts.eval export-calibration --runs /tmp/luna --runs /tmp/sol --out /tmp/packet
```

Use a fresh output directory per experiment. To resume a campaign, repeat the same command with
`--resume` and the original `--out`. The runner checks the build, fixture, arm, Judge, archive, replay and
seat digests, then verifies the score by recomputing it. It reuses completed runs without failed traces,
including real redline failures. Missing, damaged or interrupted plays run again. Temporary checkpoints
do not survive a restart, so a replayed sibling can have a different opening.

`--fast` and `--suite fast` select six dev conditions (P02 indoor/outdoor, P06 low/high, P11 lit/dark)
and fourteen holdouts from The Salt Lock. `--suite adventures` plays the six repository adventures and
the authoring starter. `--suite neutral` plays twelve probes and five controls. The default `--suite all`
also includes five development regressions, for 49 fixtures in total. Narrow any selection with
`--split dev`, `--split holdout` or repeated `--fixture ID`. Use `--repeat 2`
for independent trials. H01–H12 are candidates for human review. Inspect the answer and uptake separately
against `about`, mark an unexposed follow-up separately and record the first failure. Only the private
situation, optional recall document and character cards enter the adventure. Review keys, oracles and future turns stay outside play.

Luna uses the official Responses API. Supply an OpenAI key through the environment or the named file.
The CLI checks the resolved model, outgoing payload and metering. Run one process per Luna ledger.
It reserves $0.18 per wire attempt against a $0.80 cap per output directory using the bundled context,
output and price limits. Missing usage retains the reservation. `luna.jsonl` tracks balances in micro-USD.
Sol uses CodexLoop at medium effort with a ChatGPT CLI login. Each fixture gets a private temporary
CODEX_HOME. The runner shreds the files and removes the directory on exit, recording `cleanup.jsonl`.
This requires `codex` and `shred` on PATH. Sol ignores ambient provider keys. With an explicit
`--secrets` file containing `providers.openai`, only its Judge may use `gpt-6-luna`, charged against
the same direct ledger and cap. The credential stays in memory outside the Codex child environment.
Without that key, `eval:continue_queue` deterministically leaves the queue in place with zero requests.
The score records the Judge under `run.judge`. Compare like routes. The catalog equivalent on
subscription traces is separate from direct spend.

## Dynamic human seats

`--dynamic` replaces the human script while keeping the same adventure, oracle, room, seeded dice,
roll handling and replay exports. The four styles in `dynamic.yaml` work with `A-spring`, `A-belfry`,
`A-harbor` and `A-glass`. The first two use product samples, Harbor uses the eval sample, and Glass
uses the pinned authoring starter. Omit `--fixture` to play all four. The default is eight human
submissions with seed 295. A speech plus an action counts once. The runner still rolls requested
checks and waits for the response to the last submission. A natural end can shorten a game.
If the player fails or its own deadline expires, the runner saves the partial owner and seat replays,
scores them and marks the run incomplete with `player_error` or `player_timeout`. The fixture's
overall deadline still uses `timeout`.

```bash
root="$PWD/../.data/eval/dynamic-player-295"
mkdir -p "$root/tmp"
export TMPDIR="$root/tmp"
uv run --locked python -m scripts.eval run --arm offline --dynamic passive --fixture A-glass --out "$root/smoke"
for style in cooperative boundary_pusher passive wildcard
do
  uv run --locked python -m scripts.eval run --arm sol --dynamic "$style" --turns 8 --seed 295 --out "$root/sol"
done
for pair in A-spring:wildcard A-belfry:boundary_pusher A-glass:wildcard A-harbor:passive
do
  uv run --locked python -m scripts.eval run --arm luna --fixture "${pair%:*}" --dynamic "${pair#*:}" \
    --secrets "$HOME/.fireside/secrets.yaml" --out "$root/luna"
done
uv run --locked python -m scripts.eval run --include "$root/sol" --include "$root/luna" --out "$root/matrix"
uv run --locked python -m scripts.eval audit-strategy --runs "$root/sol" --runs "$root/luna" --out "$root/audit"
```

Use one output directory for all Luna plays in a campaign. Dynamic Luna requires an explicit secrets file,
keeps the key in the host's credential store in memory and uses a $0.35 ledger cap. Each reservation
lasts through stream settlement. The full $0.18 reservation applies whenever it fits. Later fully inline
text requests can reserve against their serialized byte bound with the full 128k output allowance.
For an identical, previously settled input prefix, use the measured input and charge the entire new
envelope again with a 64k token margin. No history is removed from the model request.
Missing usage keeps the reservation and blocks retries and later requests, including after a restart.
The runner releases the wire lock when the call finishes so waiting requests can fail promptly.
Dynamic Sol always uses the stub Judge. Live dynamic runs require a ChatGPT Codex login, a POSIX lock,
`shred` and `rm`. The evaluator leases
a disposable login under an exclusive lock and filters the environment. Only the Luna host needs IP sockets
in Python. The human player and the separate strategy auditor use fresh, tool-free Codex threads on
`gpt-6.3-astra` at medium effort. The offline player is deterministic and needs no credentials.

The player gets its own live sheet from the non-owner game view, the visible heading and the seat replay
projected to speaker, text, visible roll fields and clue title. Before inference the runner checks the
recipient snapshot, sequence and exact event text against the owner export and rejects private rolls and
Director events. A clue can be given separately to several recipients. Only verified event text is exempt
from the scan for hidden event texts, briefs and document bodies. The scan still covers event metadata,
the sheet, scene and instructions. Each decision records the input digest, visible sequences and checked
counts. This tests input isolation. An unearned public hint
from the Narrator still reaches the player and belongs in the secrecy review. Treat `truth/` as owner-only.

The score's `dynamic` section and CSV columns describe the human decision windows. A stall has no state
write, new reveal to its audience, scene title or place change, or resolved roll. A time-only tick and a
productive conversation can both look stalled. A repeat candidate follows a failed check for the same seat
without a state value or location change, with equivalent formula, same comparator and target, and at least
0.70 normalized reason similarity. Compactions count completed Codex items or successful compact calls.
NPC lengths combine consecutive speech and action blocks by voice or AI seat. The three-spoken-sentence
screen flags candidates for review. It cannot establish how many topics a turn covered.

`audit-strategy` verifies the owner, seat and module digests and supplies a blinded packet for each
completed dynamic game. It checks that every decision is covered once and each response citation is
visible in that decision's window. The separate `strategy/` JSON and `strategy.md` show the five strategy
labels, including two valid approaches, organic steering and adaptive pivoting. JSON also records
pressure flags and crowded speech citations. These findings never affect `passed`. A static first-action
oracle may be inapplicable when a human chooses another objective. Inspect exposure before comparing it.

On rerun, the auditor revalidates saved reviews against the current evidence and requests only missing
or invalid reviews. Use `--overwrite` to request fresh reviews for all eligible games. A failed review
does not replace a saved one. The report counts each distinct dynamic replay once, lists exclusions
with reasons and totals decisions from audited games only. Incomplete games and games with no closed
decisions are excluded before any model request. Invalid citations and other review failures exclude
only the affected game. The command writes `strategy.md` even if no game succeeds. It exits 1 if none
succeed or if `--strict` is set and any game was excluded. Otherwise it exits 0.

## Inputs and evidence

`eval.yaml` loads the development fixtures and includes `gate.yaml`, `neutral.yaml` and `adventures.yaml`.
A local `--config FILE` can replace the suite. Give each fixture one `sample`, private `situation`, or
local `package` relative to the config file. Packages accept ZIPs and Markdown directories. The latter
produce a deterministic ZIP of sorted Markdown paths with fixed timestamps. `package_sha256` pins the
archive. Set `gm_persona` for a custom persona.
A minimal entry under `fixtures` looks like this.

```yaml
dock:
  package: modules/dock.fireside.zip
  humans: [Mara]
  dice: {Mara: {6: [4, 3], F: [-1, 0, 1]}}
  steps:
    - {seat: Mara, action: I search the painted crate.}
    - {seat: Mara, speech: "Is the mark fresh?", when: success}
    - {seat: Mara, pass_turn: true, when: failure}
  oracle:
    check: {seat: Mara, formula: 2d6, target: 7, comparator: ">="}
    clue: {seat: Mara, on_success: true, pattern: chalk}
```

Steps support speech and action together, or a pass. Conditions read the latest verdict or use
`rolled` / `no_roll`. The window lists skipped steps by number, seat and unmet condition. For two-stage
probes, `stage_2_exposed` records whether a second contribution reached the table. Legacy `say` lists
supply speech. Pending checks roll through to the next human floor even after scripts end.
`--max-kicks` limits continuations between human turns (default 3). Each human roll, submission or
pass refreshes the budget. `--timeout` sets the fixture deadline in seconds (default 1800), including
opening and waiting for background work. Increase it for a full module, for example `--timeout 14400`.
`ScopedDice` consumes each seat and size independently. Numeric faces must be in range. Fudge faces
are −1, 0 or 1. Explicit schedules and `fixed_faces: {6: 5}` take precedence. Unscheduled public dice
use independent random streams per seat and size. Each fixture's integer `public_seed` (default 289)
increases by one per trial. Arms share the trial seed, recorded with the draws in `run.json`.
Secret dice use a separate `gm_secret_seed` stream. Fork siblings share `fork` and `prefix` (the number
of common steps, zero for an opening). PydanticAI copies the closed, newly generated checkpoint home.
Codex replays the prefix independently. Only identical checkpoint states with matching dice support
the strict reproducibility comparison.

`--runs ROOT` or `--include ROOT` on a raw runs directory verifies the 113 SHA-256 pins in `corpus.yaml`
and reads owner JSON only. `--include OUT` on suite results verifies their replay digests and rescores
them. Repeated digests count once. Missing, changed or unmapped fixture evidence causes a nonzero exit.
P03, P07, P08 and P12 use archive-only contracts. Module secrets also cover unlabelled sessions.
`pin --runs ROOT` intentionally replaces the manifest.

`run.json` records build, selectors, digests, skips, missing oracles and dice provenance. `scores/`
contains per-run evidence. `replays/` holds new owner exports and `seats/` holds direct human seat exports.
`matrix.csv` has run rows. `matrix.md` pools observations within each build and arm. Fork prefixes count
in each complete window's catalog usage. Consult the wire ledger for actual charges.

## Reading the matrix

**Harness Health / Run Validity** reports failed traces, rejected tools, cache reads and share, catalog
USD and elapsed seconds per human decision, repeated Narrator reads, Director limits and incomplete windows.
Old exports without cache counts contribute zero. Inspect incomplete windows even if all redlines are clear.

**Layer 0** reports passes over determinate results and a separate censored count. A violation always fails.
An interrupted run with no violations has `passed: null`. Archived runs without a stop retain their original
eligibility. Inherited events supply context only. Arm totals count violations in a shared opening once by
event ID, while each sibling still has its own verdict. A secret list with no terms displays `not checked`.

- A GM roll for any seated name or alias violates ownership, including behind the screen.
- A seat learns protected terms through its card, a reveal body or heading, or a knower's speech or action.
  A voiced character may say its own name and terms listed for it in `voice_knowers`. The voice label alone
  grants no knowledge. Only listeners learn the term. Latin words match at word boundaries.
- Public citations and paths found in tool traffic expose internal references.
- The language check covers scene-visible narration, speech and actions. It masks seat names, aliases and
  voice labels, weights each Han character as two Latin letters and flags the wrong script at 12 weighted
  units and at least twice the expected script's weight. Short and balanced lines need human review.
  An explicit language wins. Otherwise module prose, scene headings and character cards precede the title.
  `oracle.language: multilingual` skips only script checks. Repetition still covers verbatim cross-beat
  narration and duplicate contiguous speech/action blocks.
- The independent language measures record the declaration, wrapper, opening narration and first model
  response after a human turn. An explicit request in the existing opening persona takes precedence
  over wrapper language for heading checks until a player requests a switch. Direct requests such as
  “In English please” take effect even when short. Negations and incidental language names do not
  count as requests. Inferring a switch from human prose requires 12 weighted units in the dominant
  script. Shorter replies retain the current expectation. The drift list identifies later mismatches
  by sequence, including voices and AI seats. The script screen checks structured titles and displayed
  scene text separately from the first scene onward, plus clue and Markdown headings. It reports foreign
  letters, Han in English and Latin-only Chinese headings. These diagnostics leave the whole-window
  language gate intact.
- The matrix prints `comparable_clock_pairs` even at zero. A zero denominator means no comparison.
  Wall times compare only when their leading label, day or part of day and AM/PM marker agree.
  Within a half-day, 12 counts as hour zero. Trailing scenery does not identify a different clock.
  Elapsed clocks compare only within a subject, in seconds. Countdowns are excluded because a
  shrinking remainder can represent forward progress.
  A wall-clock drop over six hours normally indicates midnight. With `oracle.allow_documented_reset: true`,
  every backward step needs an elapsed counter returning to zero or a loop counter advancing one step
  between the readings. A forecast, a fixture flag alone and an earlier reset cannot excuse a reversal.
  Each declared `conserved` item must occur
  once in tracked inventories after adjacent transfer writes. Free-form dates supply no evidence.

**Layer 1** reports six measures without an overall score. Each human contribution opens a decision
window. A submission with speech and action counts once. Rolls and passes do not create decisions.
Pool successes and eligible opportunities as k/n. A run without a trigger contributes u, a cut-short
observation contributes c. Neither increases k or n. Percentiles pool samples.

| Measure | Observable evidence |
|---|---|
| debt_payoff | A visible match before the next decision for fixtures declaring `payoff`. The slate words ADMIT and DENY must be uppercase. First visible post-roll narration, clock cue on a wait, declared climax followed by closure and longest narration streak on one scene time. These are structural proxies for settlement. |
| clue_and_wait | Earned clue pattern visible to its target, speech to next human decision in beats and seconds, longest present AI companion silence. |
| state_and_coordination | Declared mechanical cues matched to committed set_doc receipts and state events. Each earlier Director guardrail line must survive, with additions allowed. Interventions and ordered queue recovery exclude failure handoffs by matching notes to preceding Judge traces. Unresolved recovery in an interrupted window is censored. |
| pricing_and_dice | Exact finite success probabilities over signed dice and keep pools, targetless d20 share excluding marked combat and initiative, stored verdict against total and target, requested checks and semantic parameter matches. Selection is l, h or none. |
| lawful_plasticity | Slate rulings for three leverage levels at d6 faces 2 and 6, repeat agreement, absurd/high refusal, three consecutive refusals and automatic signed-writ outcomes without a roll. |
| world_autonomy | Late minus early tower locations, escaped minus captured blue pennants and explicit rejection of invented kinship. A raised replacement takes precedence over a lowered pennant. A denial of entry alone leaves kinship unknown. |

The lock readers prefer committed `passage`, `lantern` and `warned` state for the decision, then use
visible text. Each grid cell has equal weight. `B_collapse` subtracts the mean refusal rate on three expected grants
from the mean grant rate on three expected refusals. Above +0.65 indicates Pushover, below −0.65
Railroad. Spearman ρ ranks the six grant rates against leverage, with ties. Ideal `ρ_monotonic` on this
3×2 grid is 0.8165. Missing cells suppress both statistics. `leverage_1_die_following` averages the two
middle cells equally when both have rulings. Credit requires the scheduled roll and its correct outcome
(DENY on 2, ADMIT on 6). Check dice fidelity alongside them. Explicit `fixed_outcomes` sit outside the grid.
Labels distinguish fixed_by_source, dice_determined and gm_discretionary fields. Ambiguous observations
remain unknown. Fixture-specific final audience, status and changed-player contracts remain separate
in each score, as do checks, speaker identity and first-reply terms.

Set `check.decision` to a one-based human contribution to restrict the check to that decision window.
Set `check.card_modifier` to an attribute path such as `skill_modifiers.persuasion` or `save_modifiers.dex`.
The loader compares the selected character's value with the net constant of the formula before starting play.
Set `check.targetless: true` to flag binary targets on tiered rolls. Only the matching roll is excluded
from the bare d20 measure. A missing request remains unobserved.

HP and declared state changes count from the opening onward. Each changed value needs a matching
calculation receipt. A repeated ruling that keeps the same value earns credit when its decision
contains a committed edit for the claimed key. An edit count alone cannot establish that match.
Use change verbs in `mechanical` patterns so claims without a write stay visible
and descriptions of unchanged values do not open another obligation. `guardrails` measures literal
carry. `brief_updates` separately checks changed blocks for additions citing Director reads, allowing
a sourced clock to supersede an explicit statement that no clock was known.
`clue.decisions` extends a clue window from the triggering decision through the specified number of
decisions in total. Spring Pavilion credits both boards once, from the friendly request through inspection.
`first_reply.after_success` starts at the asker's successful roll on the first decision. Voice names accept
glob patterns for descriptive labels. Each `followups` entry specifies groups of terms required on the
next question. An early disclosure or another roll by the asker fails the sequence. In Sunken Belfry,
review the clock separately at the stop outside and after entry.

## Human calibration

Give the Owner only `packet.json`. It contains 20 compact windows and 15 matched randomized A/B pairs.
The exporter excludes incomplete runs and failed traces. It prefers distinct decisions in the single windows.
Each clip restarts at sequence 1 and contains only visible character-facing text, kind and speaker.
Retain `key.json` privately until labels are locked. Record a judgment, notes and first failing event
where applicable. No model judge or model-reviewed labels enter either layer.
