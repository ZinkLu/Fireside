# Fireside — agent and contributor guide

This is the main technical document for Fireside; [backend/AGENTS.md](backend/AGENTS.md) adds the backend's structure and dependency rules. [README.md](README.md) is the product introduction; read it for what the product is, then read these files and the source, bundled samples and tests the change touches.

## Language rule

- Commit messages are in English with an imperative subject line. This applies to every commit from now on; existing Chinese history is not rewritten.
- Documents (READMEs, this file, anything new) are in English. A Simplified Chinese translation is allowed only as an explicit `*.zh-CN.md` companion of an English original; `README.zh-CN.md` mirrors `README.md` section for section and is updated in the same commit.
- Development identifiers, prompts, error strings and constants are in English.
- Carve-outs that stay Chinese and must not be translated: bundled sample content under `backend/src/fireside/samples/` (the author's work) and user-facing UI copy (Chinese by product design, guarded by the glossary tests below).

## Architecture

### Backend

- `backend/` is a uv workspace.
  - The root `fireside` distribution ships one package, `fireside` (`src/fireside/`): one subpackage per business module, and the shared Pydantic models as `fireside.models` (`src/fireside/models/`).
  - `libs/` holds the business-free libraries `fireside-ioc`, `fireside-kernel`, `fireside-docs`, `fireside-files`, `fireside-llmkit`, `fireside-websearch`, `fireside-dice` and `fireside-calc`.
- Business services reach storage only through the concrete repositories of `store`: the `<Name>Repository` classes and the `Repositories` set that holds them.
- `store` owns the repositories and the SQLite schema migrations (`backend/src/fireside/store/schema/versions/`).
- `bootstrap` is the composition root: it loads the configuration and assembles the repositories, services and infrastructure adapters.
- `server` (FastAPI and WebSocket) and `cli` are peer hosts on top of `bootstrap`; the CLI imports the server only to launch it.
- Model calls happen outside write transactions.
- Unit tests sit next to the code in each package's `tests/`; integration tests live in `backend/tests/`.
- The architecture gate is `backend/tests/test_architecture.py`. [backend/AGENTS.md](backend/AGENTS.md) describes the layers, the shared-model rules and the test layout.

### Frontend

- `frontend/` is a pnpm workspace layered `app → pages → widgets → features → entities → shared`.
- Packages: `web` (the product), `design` (the component gallery), `ui` (base components), `editor` (the document editing kit).

## UI terminology

The frontend presentation layer uses these terms only; do not mix in retired words or internal engineering names. Backend key names and the API contract keep their existing identifiers (for example `Sample`).

| Concept | Frontend term | Retired terms |
|---|---|---|
| Brand name | 炉边 (top-bar wordmark: Fireside) | — |
| Main entry and game home | 大厅, 返回大厅, 最近对局 | 炉边 (as a home entry or back action), 我的牌桌, 我的局, 书房 |
| Authoring workspace | 工坊 (modules, worlds, rules) | 剧本, Wiki |
| Hosting mode | AI 主持 / 真人主持 | AI 当 GM / 人当 GM, 主持人 |
| Bundled modules | 示例模组 | 随包样例, 随包示例, 内置样例 |
| Table and seats | 牌桌, 一局, 座位, GM, 玩家, NPC | 舞台, 牌局, 席位, 演员 |
| Player panel | 我所知, 自由笔记本, 场外讨论, 私信 | 主持笔记 (on the player side) |
| Empty states | Narrative prompt plus a single primary action | 暂无 X, 还没有 + data noun |

The image editor uses 舞台取景 for the stage framing control.

Enforcement: `frontend/packages/web/src/shared/i18n/glossary.json` (the glossary) and `frontend/packages/web/src/glossaryScan.test.mjs` (the regression scan).

## Checks

| Scope | Command |
|---|---|
| Backend | `scripts/check_backend.sh` from the repository root; `uv run --locked pytest -q` in `backend/`. Ruff and Pyrefly versions come only from `backend/uv.lock`; see Toolchain in [backend/AGENTS.md](backend/AGENTS.md#toolchain) |
| Frontend | In `frontend/`: `pnpm typecheck`, `pnpm lint`, `pnpm lint:ox`, `pnpm test`, `pnpm build` |
| API contract | In `frontend/`: `pnpm gen:api`, commit the generated contract, then `pnpm check:api` |
| Browser | In `frontend/`: `pnpm test:e2e` |
| Release | `scripts/build_release.sh --out DIRECTORY`, then `scripts/smoke_release.sh --wheels DIRECTORY` |
| SRD catalog | `backend/.venv/bin/python backend/scripts/prepare_srd_catalog.py` validates SRD attributes and module references; add `--write` to regenerate after editing SRD material |

### Test tiers

- `scripts/test.sh fast` — unit tests plus `@smoke` browser regressions; runs as the pre-commit hook (about 1–1.5 minutes).
- `scripts/test.sh integration [BASE]` — backend HTTP/WebSocket and browser specs selected by changed paths; runs as the pre-push hook; the selection rules are in the script's `RULES`.
- `scripts/test.sh full` — everything; CI or on demand.
- `prek install` installs both the pre-commit and the pre-push hooks. The backend hooks and test tiers run through `uv run --locked`, so they need `uv` on `PATH` but not an existing `backend/.venv`.

### Anti-slop lint rules

`pnpm lint:ox` runs the vendored anti-slop rule set (an Oxlint JS plugin; provenance and configuration deviations in `frontend/scripts/oxlint/anti-slop/UPSTREAM.md`):

- Open JSON contracts use `JsonValue` / `JsonObject` from `@fireside/domain` together with boundary guards.
- Every type assertion needs a `SAFETY:` comment.

Event permissions, in-game state, version immutability, gateway accounting, idempotent submission, the UI glossary and package privacy are each guarded by their own tests.

## Authoring assistant configuration

- The assistant works through tools: it receives a fixed-size workspace overview, reads material on demand in pages, and in `edit` mode edits step by step through interactive write tools on a staging area (a Loro fork from the documents' base version), compiled at the end into a reviewable proposal. `ask` mode exposes read-only tools only; session-less `generate` reads recent proposal summaries within the current workspace scope.
- There is no context without tools: a model without the `tools` capability is refused before the workspace is read, a source is searched or any request is made (see Tool contracts). The retired `authoring.context_strategy` and `authoring.max_context_chars` settings are ignored.
- `authoring.apply_strategy` defaults to `strict` (strict check against the whole workspace revision). `merge` is opt-in (`authoring.apply_strategy: merge` or `FIRESIDE_AUTHORING__APPLY_STRATEGY=merge`): applying merges Loro deltas and directory intent operations per document and container; when both sides changed the same container, field or directory node, the item is marked `needs_review` and shown as a three-way comparison for item-by-item resolution.

## Tool contracts

- AI hosting (GM, Director and AI seats), the authoring assistant and the rule sandbox run only on models with native tool calling, the catalog's `tools` capability. It comes from the models.dev `tool_call` flag; an OpenAI-compatible endpoint in `llm.providers.compatible` can declare `tools: true` or `tools: false` itself, which takes precedence. A model without it is refused with `E_VALIDATION` and reason `tools_unsupported`, and no model request is made: when it is chosen for a role template, the `default` model slot or a seat, and when a run with tools starts. The `cheap` slot (channel judgments and summaries) calls no tools.
- A tool's keyword parameters form its one argument model. Its JSON Schema, closed and with every `$ref` resolving in the root `$defs`, is what the model is offered; the tool host validates the arguments once against it and the tool body receives the typed values. The schemas stay inside the strict subsets of OpenAI, Anthropic and DeepSeek's beta endpoint (which makes every tool strict), so an open-ended map travels as JSON text, like the `attributes` of the authoring tools. A catalogue can fix the values of a string parameter (`define_tool(..., choices=...)`, such as a game's document types for the `doc_type` of `search_docs` and `list_docs`): they become that parameter's `enum` in the same argument model, a single value included, so the values offered and the values accepted are one list. `backend/tests/test_tool_contracts.py` checks every catalogue.
- A failed tool call returns to the model as a failed tool result with the original error: its type, code, message, details and causes, or each argument validation error in pydantic's words, with secrets masked. The complete exception and the call's context (tool, call ID, run, role, world, game, seat) are logged. A failed call is neither retried nor replaced by a fallback; the model decides what to do next. Cancellation, process signals and the run's own timeout propagate.
- `play.max_tool_calls` (default 64) bounds the tool calls of one GM beat or AI seat turn. It is deliberately generous, so a beat that reads, rolls and calculates still reaches its `handoff`, which counts like any other call. A run's model requests are capped at that budget plus three, and its duration, tool calls included, at the unified `llm.timeout_s` (default 300 s), which a provider endpoint's own `timeout_s` overrides.

## Play harness

- An AI table has a front-stage GM (`gm_turn`, with a frozen system prefix for prompt caching) and a backstage Director (`gm_prep`) that share the game's `gm_persona`. `PromptAssembler` (`play/prompts/assembler.py`) builds both system prefixes in tagged blocks, in this order: `engine_kernel`, an optional `game_profile` (always empty for now), `frozen_reference`, `gm_persona` and the optional `user_preferences`. When they conflict, `engine_kernel` prevails over `game_profile`, `game_profile` over `gm_persona` and `gm_persona` over `user_preferences`; the frozen reference is material and changes no rule. A closing block tag inside a block's text is escaped. The engine kernel is the shared `gm_shared.md` followed by `gm_front.md` for the GM or `director.md` for the Director; AI seats keep their own `seat.md`. The GM role template's prompt is the front stage's `user_preferences`; the Director runs on the GM role's model and harness but never receives that prompt. The frozen reference holds `adventure`, `premise`, `seated_cast` (each seated character's name, role and card ref, in seat order), `library_counts` (each bound scope's document counts by `doc_type`, with the worlds' names and the rules' title; an unbound scope is left out) and, for the front stage only, the bound rules' `core_rules`; it lists no documents. Only the Director writes `director_brief`. It runs at the opening, after scene changes, every `play.director_period_events` main-stage events and on `notify_director` or a human GM's request. A request made before the opening run is part of it, and one that arrives while the Director runs starts a follow-up run as soon as that run ends. It reads the story, the clues given privately with their recipients and the live state (shared state and the document attributes changed in play), within `play.director_max_tool_calls` tool calls. With a human GM the brief is advice only and the Director never changes table state. A brief reaches the AI GM's next beat through its session's own brief watermark, so a brief written during a beat never holds the GM's event horizon back.
- Pace is `active` or `paused`. Pausing cancels the turn in flight, the Director and compaction, and nothing resumes until play does.
- The main stage has one floor, `Game.floor_queue`: typed `speak`, `roll` and `voice` actions consumed strictly from the head and closed by a `gm` sentinel. While a game is active the queue is never empty and ends with its only `gm` action; only ending the game empties it, and a table check enforces this. A seat speaks, passes or rolls only at the head: a human on their own input, an AI seat through the worker. A `voice` action names an unseated figure (`name`, and `doc` when it is a module character): at the head an AI GM voices it in a `voice` step, while a human GM's table runs nothing until the GM calls on someone, which replaces the queued voices. At the sentinel an AI GM takes its beat and a human GM simply holds the floor. Leaving the scene cancels the actions a seat still owed; a voice has no seat and stays queued. The Director, compaction and `channel_judge` are not queue entries.
- With an AI GM, after a seat speaks while others still wait, `channel_judge` (cheap slot) rules before the next action, whoever owes it, a queued voice included. It reads the seated cast on scene (names, roles, aliases) and the typed actions still queued, a voice by its name, so it can tell a turn addressed to a seated character or a queued figure from one addressed to an extra nobody queued. An intervention suspends the remaining typed actions in `channel.paused_queue` until the GM answers. Until the ruling the next seat cannot act and the table shows no queued speaker; nor does it while a voice holds the head. A voiced line is the GM's own and is never judged: the floor moves straight on.
- An AI GM hands the floor over once per beat with `handoff`, whose kinds exclude each other: `speak` (`speakers` in order), `roll` (one or more checks for on-scene seats, whoever controls them) or `end`. A speaker whose name or alias matches a seated character becomes its `speak` action and must be on scene; any other name becomes a `voice` action, linked to the unseated module character it names exactly and uniquely (by name, alias or a path containing `/`). An empty name, the GM itself and a name shared by several seats are refused. A second `handoff` in a beat is rejected, and the handoff takes effect when the beat's narration is published. Rolls requested together are fulfilled one after another without waking the GM, which adjudicates every result in its next beat. A human GM's `/call`, `/roll-requests` and `/end` act on the same queue; roll requests join the rolls already owed, ahead of queued speakers.
- The cast has two tiers. Seated cast (`meta.seat: player | npc`) has its own controller, human or an AI agent session of its own: seated NPCs share the players' mechanics (scene presence, floor-queue turns, private clues, live attributes) and start off scene until the GM brings them in with `update_scene`. Every other figure is an extra: it has no seat, no agent session and no place in the scene's members. An AI GM gives an extra its lines by naming it among a `speak` handoff's speakers, and has no `act_as` tool; a human GM speaks for it directly with `/npc-lines` (`TableService.speak_as`). `CharacterMeta` carries only `seat`.
- When a `voice` action reaches the head, the worker runs `TurnService.voice`: one discarded turn of the GM's own agent session, metered as `gm_voice` on the GM's model. It sends the beat's instructions, tool schemas and stored history byte for byte, then a short tail: the voice task, the stage events after the session's horizon, a Director brief the session has not read yet and the matched character card with its live attributes. The tools stay advertised but the request sets `tool_choice: none` and allows no tool call, and `gm_voice` uses the `gm_turn` OpenAI prompt-cache key, so the fork reads the beat's cache. The reply streams through the seat output parser and the live draft like an AI seat's, and each block is committed as a GM-authored `speech` or `action` with `detail.voice` and `detail.doc`. Nothing of the fork is written back: the GM's history, reasoning, event horizon and brief watermark stay as they were, so its next beat reads the voiced lines as ordinary stage events.
- The GM's narration covers scenery, objects and how characters look; it never writes a seated character's dialogue, decisions or actions, and never addresses seated NPCs and player characters as one audience.
- Grounding is a prompt and tool-schema contract, not a backend validator. The GM may improvise local sensory, atmospheric and mundane detail; named factions and employers, character secrets, key items and thread revelations come only from module documents once their discovery conditions are met, and a check on something the module gives no clue for yields an honest local or ruling-out finding. `give_clue` links a module clue through `doc` but never requires one, so flavor handouts stay unblocked. The Director brief is an index, not a substitute for the sources: each situational modifier or module check it surfaces is a `[trigger] → effect (ref)` line that keeps the source's exact qualifier and cites the document that states it. The GM applies a line only when its trigger holds in the current scene, reads the ref when the qualifier or wording is incomplete, and uses the module's own checks and targets where the fiction matches them. A roll handoff records each check's `target` and `basis` from the request to the result and the replay.
- A kick is bounded by composable step guards (`StepGuard` in `server/game_worker.py`). `MaxAiSteps(play.max_ai_steps)` caps the AI turns (GM beats, seat turns and voiced lines) of every kick; rolls and judgments are not turns. `MaxGmBeats(1)` is added only at an all-AI table (no human-controlled character seat): one GM beat per kick, plus the beat that adjudicates rolls the worker resolved for AI seats. A voiced line belongs to the beat that named it and spends no GM beat. A table with a human-controlled character seat runs on through GM beats and AI seats until a human holds the floor or the step cap ends the kick. `/continue` grants a new budget.
- Reading beats are presentation only: the table splits prose at blank lines into Markdown blocks (a quotation or a list stays one beat, a heading leads into the block after it) and reveals them one at a time. Beat segmentation never touches the floor queue, `handoff` or any table state. New events store clean Markdown without `detail.beats`; events stored with several `///` beats still replay them, and a stored single beat falls back to the blank-line split.
- An AI turn's primary output is streamed text. The GM writes its narration as prose; an AI seat replies inside `<speech>…</speech>` and `<action>…</action>` tags, interleaved in the order things happen. The incremental parser in `play/seat_output.py` commits one event per block in reply order under idempotent client keys: untagged text counts as speech, malformed or stray tags are recovered or dropped, no tag syntax reaches a draft, event or replay, and an empty reply passes. AI seats have only `read_note` (their own notebook and the clues they can see), `write_note` and `pass_turn`.
- An AI seat's frozen system prefix is the seat base, the adventure's public introduction and the seat's own card. The introduction is the module version's title and its front page as the lobby shows it (a version that predates front pages shows its old lobby text), pictures reduced to their captions and an empty part left out. The prefix is built only from the immutable module version and the card frozen on the seat at opening, never from the GM's frozen reference, so the GM premise, the module's other documents, the Director's brief, the GM's notes and the bound rules never reach a seat, and it stays byte-identical across the seat's turns.
- While a turn streams, `game.draft` (`field`: `narration`, `speech` or `action`) shows only the first reading beat, to the audience its events will reach. A voiced line's draft also carries the figure's `voice` and `doc`, which the table shows as its speaker label and portrait. Later beats wait for the committed event, which the reader picks up at the character the draft had reached.
- Runtime state is keyed by document: `game_state` rows are `(game_id, doc_key, key)` with `doc_key=""` for shared state, and writes are checked against the rule's `PropertySchema.accepts`. Only module documents (module rewrites of world documents included) hold runtime attributes; bound rule and world documents stay read-only, so `set_state`, `calculate`'s `docs`, `read_doc` and the GM desk cover the same documents. `calculate` code is plain Python that changes `docs` (one dict per module document, shared by its path, name and aliases) and `state` in place; the table diffs them after the run, outside the write transaction, and commits every changed attribute through the same validation, or none. Its value is its final expression (or `result`, else none), and its response lists each committed edit with its document, key, previous and new value. Frozen module bodies never change during play.
- The table reads a game's frozen material as one library (`play/overlay.py`): its module version over its bound world snapshots over its rule snapshot. `search_docs(query, doc_type)` searches all of it through the document index and returns each hit's canonical `ref` (its unique path when unambiguous, otherwise its `document_id`), `name`, `doc_type` and `excerpt`; a world document the module refers to or rewrites is found and read once, as the module document. `list_docs(doc_type, scope, offset, limit)` pages through the same library in one fixed order: the module in its file tree's order, then each bound world's remaining documents by name, then the rule chapters in their file tree's order, so a rule package without a `core: true` overview is still browsed chapter by chapter. A page holds 30 documents by default and at most 50; each item carries the canonical `ref`, `name`, `doc_type` and, for a seated character, `seat`, beside the filtered `total` and `has_more`. A game's document types are the types its module and world documents have, and `rule` for its rule documents. Every GM beat, voice fork and Director run advertises the same keys, in the same order, as the enum of the `doc_type` of `search_docs` and `list_docs` (an open string for a game with no document types), so the tool schemas stay byte-identical for the whole game; the tools' argument models refuse any other value, and the rule tools still check the filter against the game's types. `read_doc` accepts canonical refs, paths, document IDs, or unique names/aliases without prefixes (`rule:`/`world:` qualifiers are not supported), and a path of the module directory always reads the module document. A refusal names either the matching candidates (with each candidate's canonical `ref` and `doc_type`) or that no such document exists, and changes no table state.
- An AI GM ends play with a `handoff` of kind `end`: the beat's narration is published first, then the outcome as the closing narration, and the game ends in the same write. The story feed and the Markdown transcript therefore show the epilogue, and the completion check asks for no further handoff.
- Agent sessions compact in the background once the history reaches `harness.compact_target_fraction` of the context window or `harness.compact_trigger_tokens`, whichever is lower. The summary is spliced in atomically and discarded if the history was rewritten meanwhile. Compaction is metered and traced as its own purpose, `compact`, on the seat's turn model.
- A summary follows its caller's compaction focus, in the background and in a turn's overflow guard alike; the generic agent loop holds no table wording and falls back to a short generic focus, which Director runs and voice forks keep because they restore no private records. `play/prompts` owns the GM and seat foci: `compact_gm.md` keeps the GM's record of the game (irreversible changes, who knows what, NPCs, open rulings, clocks and threads) and `compact_seat.md` a seated character's first-person memory (what it witnessed apart from speculation, plans and promises, trust and goals, open threats). The seat's notebook, its clues and, for the GM, the Director brief follow the summary verbatim, so the summary leaves them out.

## Content and packaging invariants

- Installing any bundled adventure also installs the D&D SRD 5.2.1 resolution rules and an independently editable public-reference world. Bundled content lives in `backend/src/fireside/samples/`; its CC BY 4.0 attribution is `rules/dnd5e-srd/Credits.md` and must stay visible from the README.
- Bundled adventures upgrade on service start: factory modules keep their ID and gain a new version; adapted drafts are kept separately.
- Public-domain worlds upgrade factory entries attribute by attribute; author-edited entries are preserved.
- Existing tables keep the version they opened with.
- A game binds a frozen module version and a rule snapshot.
- A game's `gm_persona` is chosen when it opens and never changes afterwards: no route or service writes it again, so the GM's and the Director's system prefixes stay cached. The GM desk, the game archive and, for an owner seated as a character, the seat list show it read-only.
- A module designates one local text document as its public title page. In a module folder or ZIP, set `front_page` in `module.md` to its exact relative Markdown path. The first prose paragraph supplies the card excerpt (up to 140 characters). The body of `module.md` remains the GM premise.
- Set the title document's `avatar_ref` to a declared asset such as `assets/cover.webp`. Its asset manifest entry accepts `stage_frame: {x, y, width, height}` in original pixels. The independent square avatar uses `focus: {x, y, s}`. A standalone `![Caption](assets/pier.webp)` paragraph embeds an illustration. Import maps it to a workspace `asset:med_…` link. Publishing pins the text, image references and cover composition.
- Older drafts and packages receive a separate document containing the previously public introduction and cover. Older frozen versions retain their original opening. When shipping new bundled material, bump `SAMPLE_VERSION` and include the previous version in `_UPGRADE_FROM` in `samples/service/installs.py` so factory installs upgrade and adapted drafts remain available.
- Documents are unique by name within a container. Links are `[[Name]]` or `[[Name|display text]]`.
- Body editing runs through in-process collaboration rooms behind the serializable `DocumentCollab` seam (`world/collab.py`, implemented by `DocumentRooms`), on the shared `/api/v1/ws` socket. `doc.subscribe` with the client's Loro version is answered by `doc.sync` (the operations the client lacks and the stored version). A `doc.update` is applied to the room and relayed to the other editors at once; its `doc.ack` follows only once its update row is committed, and edits within `collab.coalesce_s` share one row. The Markdown projection, link resolution and rule refresh run `collab.debounce_s` after the last edit and at most `collab.max_wait_s` later. A periodic sweep and count, byte, age and idle triggers compact the update log under the document's lock, deleting only the rows up to the compacted watermark. Reads, exports, snapshots, forks, module versions, assistant reads, staging and applies, and shutdown pass a flush barrier first. Assistant applies, Markdown import and rename-relinking write bodies in their own transactions, and open rooms take those writes after the commit. A document error with `fatal: true` ends the subscription without retries.
- The editor keeps every edit the server has not acknowledged in IndexedDB as raw Loro bytes, one record per page load, so reconnects, reloads and crashes lose nothing. Opening the document again merges every stored record; an unreadable record, or one built on a replaced body, is set aside with a notice the author can dismiss.
- Module references record the source version and document ID; rewrites live inside the module and can be compared with and restored to the original.
- An exported module ZIP carries the module Markdown, references, rewrites, avatars and the pinned rule and world material, and can be imported into an empty workspace.
- Every event carries a sequence number and an audience. A game has one shared scene: scene events reach the GM and the seats on scene when they happened, and a seat brought on scene later does not see earlier ones. Private messages are visible only to the recipient seat and the GM.
- A seat has exactly one controller at a time.
- Immutable snapshots are indexed for search in the write that stores them (`snapshot_document_fts`, SQLite FTS5): a module version, a world snapshot, and a rule snapshot when a module version first pins it. Editing a workspace never writes to the index. Text is tokenized before it is stored and before it is matched, CJK runs as overlapping 2-grams and other words as written. The index is derived data: `fireside doctor` compares it with the stored snapshots, and `fireside index rebuild` indexes what is missing and removes what is stale (`--full` writes every row again).
- The model gateway records requests, input, output, cache-read tokens and estimated cost; cache accounting treats cache-read input over total input. OpenAI prompt-cache keys are a fixed-length digest of game, seat and purpose (`gm_voice` shares `gm_turn`'s), because OpenAI rejects keys over 64 characters.

Replay and maintenance CLI, run against a workspace:

```bash
fireside --home /path/to/workspace game export GAME_ID --view public --out public.json
fireside --home /path/to/workspace module export VERSION_ID --out module.zip
fireside --home /path/to/workspace media check
fireside --home /path/to/workspace index rebuild
fireside --home /path/to/workspace doctor
```

## Runtime, workspace and secrets

- The default workspace is `~/.fireside`; during development point `FIRESIDE_HOME` at a separate, already-created directory.
- `FIRESIDE_MODEL=provider:model` forces one model for the whole table (`FIRESIDE_MODEL=test` runs offline). Without an override, each AI seat chooses its own model.
- Secrets go in environment variables or a local `secrets.yaml` with mode `0600`. Never commit them.

## Local material: `.data/`

`.data/` is git-ignored local material (screenshots, replays, experiment logs, archives). It is **not** a design input; read it only when a task names that material, a verification record or a historical review.
