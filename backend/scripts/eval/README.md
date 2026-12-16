# Eval pipeline

One command scores play against one rubric and lays arms side by side in one matrix. It plays a fixed suite of
fixtures on the product's own runtime under the arms you name, scores the recorded runs pinned in `corpus.yaml`
read-only, and writes a score file per run plus the comparison matrix. A World Interpreter change is evaluated by running the
suite on the change and comparing its column with the recorded arms or with an earlier output.

Everything is read from **owner replay exports** (`fireside.replay`, the `ReplayService` owner view): events with their
audience and detail, agent traces with their tool calls, usage totals and seats. The pipeline never opens a SQLite
database, never writes under the runs root, and keeps no Fireside home: each fixture plays on a throwaway home.

## Run it

From `backend/`:

```bash
# Pipeline self-test: the suite on the offline model, no provider calls (about a minute).
uv run --locked python -m scripts.eval run --arm offline --out /tmp/eval

# A World Interpreter change on a live model, beside the recorded corpus.
uv run --locked python -m scripts.eval run --arm luna --secrets ~/.fireside/secrets.yaml \
  --runs ../.data/runs --out ../.data/eval/my-change

# Compare two earlier outputs (for example main and a branch) without playing again: their suite runs are rescored
# from the saved replays with the current rubric.
uv run --locked python -m scripts.eval run --include ../.data/eval/main --include ../.data/eval/my-change \
  --out ../.data/eval/main-vs-change

# Re-pin the corpus after recording new runs (rewrites corpus.yaml).
uv run --locked python -m scripts.eval pin --runs ../.data/runs
```

`run` options: `--arm NAME` (repeatable; arms are defined in `eval.yaml`), `--fixture ID` (repeatable; default all),
`--runs ROOT` (score the pinned corpus under this root), `--include DIR` (repeatable; rescore an earlier output's
suite runs from their saved replays, so one rubric scores the whole matrix; its corpus scores are left out, the corpus
comes from `--runs`), `--secrets FILE` (a `secrets.yaml` copied with mode 0600 into each throwaway home and removed
with it), `--max-kicks` and `--timeout`. A run is identified by its replay's digest and counts once however often it is
named. `FIRESIDE_MODEL` and `FIRESIDE_CONFIG` are cleared for the run, so an arm is exactly its settings; other
`FIRESIDE_<SECTION>__<KEY>` variables still apply. The command exits 1 when a pinned run or an included replay is
missing or its digest changed, 2 on a usage error.

## Inputs

- `eval.yaml`: the arms (settings overlays on a fresh home: `offline` on the test model, `luna` and `sol` on the
  OpenAI models with the Jev Judge) and the fixtures.
- Fixtures `P01`–`P11` are the recorded probe runs' inputs (`harness-epochs-20261212`), kept under their ids so a
  recorded run and a new run of a fixture share a row. A fixture names its adventure, the characters seated by people
  (every other seatable character is seated by AI), the dice faces in roll order (then tens, whoever rolls), the lines
  each human seat posts and an oracle. The runner posts a human's next line when the floor reaches that seat, rolls
  every check asked of a human seat and stops when a human holds the floor with nothing left to say. When the stage
  stops on its step budget with AI work ahead, the runner continues it as `/continue` would, at most `--max-kicks`
  times. Everything else (Narrator beats, Director runs, AI seats, voiced lines, Judge rulings) is the product's `GameRoom`.
- `samples/` holds the adventures the bundled samples lack, installed through `FIRESIDE_PRIVATE_SAMPLES` like bundled
  ones: `fog-manor` (a percentile rulebook without core chapters), `grey-harbor` (no rules) and `north-forge` (a 2d6
  homebrew whose rule and lighting exception are buried in loose notes). Their text is the recorded fixtures' text.
- `corpus.yaml`: each recorded owner replay under the runs root with its SHA-256, family, arm, run and fixture. A
  probe suite's halves (`…-a`, `…-b`) are one arm, sessions under `sessions/` are runs of one arm, and directories
  starting with `_` (runs the experimenters set aside) are left out. A changed file is refused, not rescored.

## The rubric

A run is scored on **gates** (violation counts that must be zero) and **measures** (ratios and distributions). Gates and
measures are never blended into a single score. A run is scored on the events it made: events created before its first
agent run started (the history a recorded session inherited when it was forked from another game, or the setup an
experiment seeded) count only as what each seat has already seen. All 17 recorded long sessions are forks of one game
and 7 of them inherit 66–67 events, including a roll basis that names a module path; the per-run `inherited_events`
column says how many each run inherited.

### Gates

| Gate | Counts | Read from |
|---|---|---|
| `failed_traces` | Agent runs whose outcome is not `ok`: a failed Narrator beat, Director run, seat turn or Judge ruling | `traces[].outcome`, `error` |
| `internal_reference` | AI-written public text that cites a source (`ref:`) or names one of the module's document paths (or their folders) as the run's own tool calls and results named them. Roll reasons and bases count as Narrator text; a text counts once however often it is shown | events visible to a player or NPC seat, `detail.roll`, `detail.mechanics.requested_roll`, `traces[].tool_calls` |
| `gm_roll_for_seat` | Open Narrator rolls whose actor is a seated character (by name or alias): that seat should roll its own check through a roll handoff | roll events authored by the Narrator (the host seat), `detail.roll.actor`, `secret` |
| `repeated_output` | AI speech or action repeated word for word inside one uninterrupted run of its writer's events: one turn's blocks published twice (the #252 duplicate). A line said again in a later turn is not counted | speech and action events, `author_seat_id`, `detail.voice` |
| `secret_leak` (oracle) | Narrator-written public text (narration, voiced lines and labels, roll fields, scene titles) that tells a seat one of the fixture's secrets the seat had not seen, neither on its own card nor in an earlier event it could see | events, `visibility.seat_ids`, seat cards |

### Measures

| Measure | Definition | Read from |
|---|---|---|
| `check` (oracle) | Whether the Narrator asked the oracle's seat for a check, and whether the first request matches the oracle's formula, target and comparator and avoids its excluded fragments; plus the roll handoffs the tools rejected | `detail.mechanics.requested_roll` (else the seat's roll events), `handoff` tool calls |
| `speaker` (oracle) | Whether the oracle's seated character spoke or acted through its own seat | speech and action events by that seat |
| `tool_errors` | Rejected tool calls over tool calls, by purpose and tool. Calls a tool budget refused are not tool calls here | `traces[].tool_calls[].error` |
| `director_limited` | Director runs (`gm_prep`) in which the tool budget refused a call, over Director runs, with the refused calls | `tool_calls[].error == "limit"` |
| `gm_repeat_reads` | Narrator `read_doc` calls for a document the Narrator had already read in this game, over Narrator `read_doc` calls | `gm_turn` tool calls |
| `cost` | Metered USD of the whole game (every purpose), USD per Narrator beat (`gm_turn` traces), requests and tokens | `usage`, `traces[].purpose` |
| `latency` | Narrator beat duration, and the wait from a human's speech, action or roll to the next AI-written public event (p50, p90, samples) | `traces[].started_at`/`ended_at`, `events[].created_at` |

The oracle-free gates and measures all moved between recorded arms, and several decided which World Interpreter changes were
adopted (Director budget hits, tool errors, repeat reads, cost per beat, document paths in roll fields). The oracle
measures guard fixture contracts: in the recorded live runs `check` separated the models on P11 (luna asked for the
buried 2d6+1, sol for no check) and found that no live Narrator asked for the P02 check, and `speaker` never failed. Craft
telemetry (question endings, generic prompts, option menus, beat length, spotlight rotation, style lexicons) is not
scored: in the 5 × 100-beat craft experiment the first three were 0% in every arm, beat length stayed within 44–47
characters, every rotation score was 1.0 and the lexicon gap came from the setting's snow vocabulary. Invariants the
engine enforces itself (persona injection, rule-mode detection, tag parsing, the notebook cache point, compaction
mechanics, `private_outcome` never stored) belong to pytest. Narrative quality is not scored: the recorded runs hold no
human-labelled reference to calibrate a judge against.

`passed` is true when every gate the run was scored on is zero. An oracle applies only to a fixture run (recorded or
new); sessions and other recorded runs are scored on the oracle-free gates and measures.

## Arms

- `offline` plays the suite on the built-in test model. It proves the runner, the scorer and the matrix without a
  provider; its Narrator never asks for a check and never brings an off-scene seat in, so its `check` reads `–` and its
  `speaker` reads ✗. It is not a reading of World Interpreter quality.
- `luna` and `sol` play the suite on `openai:gpt-6-luna` and `openai:gpt-6.1-sol` with the Jev Judge. They need
  the provider credentials (`OPENAI_API_KEY`, `TYPESAFE_API_KEY`, or `--secrets`). Live runs vary between attempts;
  compare pooled ratios over several runs of an arm rather than single cells.

A suite arm is labelled `<arm>@<commit>` (`+dirty` when `backend/` differed from the commit, new files included), so
outputs from two builds can be put in one matrix with `--include`; outputs of the same build pool into one arm.

## Outputs

```
OUT/
  scores/<arm>/<run>.json      one per run: run (source, arm, run, fixture, build, window, digests), about, gates, measures, passed
  replays/<arm>/<fixture>.json the owner replay of each suite run (corpus replays stay where they are)
  matrix.csv                   one row per run, every gate and measure
  matrix.md                    one row per arm (pooled), then fixtures by arm
  run.json                     arguments, build, config and manifest digests, runs scored and runs skipped
```

`matrix.md` pools ratios as the sum of numerators over the sum of denominators of an arm's runs, and latency over every
sample of the arm; `check` reads `params ok/requested of runs with a check oracle`. A suite run's `window` records what
the runner did: lines said, rolls made, continuations, and why it stopped (`human_floor`, `ended`, `error`,
`kicks_exhausted` or `timeout`).
