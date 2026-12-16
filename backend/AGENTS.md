# Backend — structure and dependency rules

Read the [root AGENTS.md](../AGENTS.md) first. This file describes how `backend/` is organized and the rules that `tests/test_architecture.py` enforces.

## Layout

The workspace root holds the lockfile, shared tool settings and the dev dependency group. The workspace defaults to CPython 3.13, the interpreter used for release smoke tests. The locked Loro library needs a standard CPython wheel. `uv run --locked` in `backend/` installs the product and test tools. Each member builds one wheel and declares its own runtime dependencies. Its Python package is in `src/fireside_<name>/` and its unit tests are in the sibling `tests/` directory.

| Member or path | Contents |
|---|---|
| `packages/fireside/` | Installable product and CLI host. The `fireside` command runs `fireside_cli.main:app` |
| `packages/fireside-server/` | FastAPI and WebSocket host, HTTP DTOs, game rooms, realtime protocol and bundled web frontend |
| `packages/fireside-bootstrap/` | YAML configuration, container, repository and service bindings, infrastructure adapters and workspace health checks |
| `packages/fireside-access/` | Principals, sessions, invites, access checks and visibility |
| `packages/fireside-samples/` | Bundled adventures, artwork, worlds, SRD rules and their installation and upgrades |
| `packages/fireside-authoring/` | Workshop worlds, documents, references, rules, module packages and versions, plus the AI assistant, staging and proposal merge |
| `packages/fireside-play/` | Games, floor queue, World Interpreter (Narrator, Director, Judge) and seat turns, recaps and replays |
| `packages/fireside-editor/` | Document collaboration protocol, in-process rooms, body storage services and projection hook |
| `packages/fireside-media/` | Media assets, upload policy, avatars, variants, references and garbage collection |
| `packages/fireside-agents/` | Agent orchestration, tool host, conversation storage and loop adapters |
| `packages/fireside-llm/` | Model gateway, providers, metering, routing, secrets and bundled catalog |
| `packages/fireside-store/` | ORM entities, concrete repositories, SQLite migrations, snapshot document index, backups and process lock |
| `packages/fireside-models/` | Shared Pydantic models, typed IDs, business events and pure derivations |
| `libs/fireside-ioc/` | Dependency injection (`BaseService`, the application container) |
| `libs/fireside-kernel/` | Business-free mechanisms: errors, prefixed IDs, domain events, clock, configuration, request context, transaction and blob protocols, paging, and front-matter, money, network, redaction and text helpers |
| `libs/fireside-docs/` | The document engine: Loro collaboration, the ProseMirror AST and the wiki link grammar |
| `libs/fireside-files/` | Files: the content-addressed blob stores (`LocalFsBlobStore`, `S3BlobStore`), the Pillow image probe (`PillowImageProbe`) and the audio probe (`SimpleAudioProbe`) |
| `libs/fireside-llmkit/` | Model provider plumbing: provider failures and the classification of HTTP and SDK errors, retry backoff, per-provider concurrency limits, pydantic-ai models over the Anthropic and OpenAI SDKs (including DeepSeek's OpenAI-compatible API), and the models.dev catalog with its snapshot document |
| `libs/fireside-websearch/` | Web search API clients for Brave Search and Wikipedia: bounded JSON requests, `SearchError` failures and plain-text results with safe links |
| `libs/fireside-dice/` | Dice notation: formulas with keep-highest and keep-lowest pools and constants, target checks, and the `Dice` random source with its `SystemDice` default |
| `libs/fireside-calc/` | The calculation sandbox: resource-bounded Python over JSON inputs, run in Monty, which isolates it from the host except for the functions its caller passes; it returns the value |
| `tests/` | Integration tests, the architecture and contract gates, and shared test helpers in `tests/support/` |

The release build embeds the web assets in the server wheel. The isolated smoke test installs `fireside`, verifies every member's wheel and packaged resources, then serves a sample game from that installation.

## Dependency direction

Every production import, including a type-only import, needs a direct dependency in its member's `pyproject.toml`, and every declared dependency must be imported in production code (aside from explicit runtime plugins in `RUNTIME_ONLY_DEPENDENCIES`). `tests/test_architecture.py` checks both the imports and the declared distribution graph. A member may depend on members in the layers below it.

1. `fireside_cli`
2. `fireside_server`
3. `fireside_bootstrap`
4. `fireside_access`, `fireside_samples`
5. `fireside_authoring`, `fireside_play`
6. `fireside_media`, `fireside_editor`, `fireside_agents`
7. `fireside_llm`
8. `fireside_store`
9. `fireside_models`
10. `fireside_docs`, `fireside_files`, `fireside_llmkit`, `fireside_websearch`
11. `fireside_kernel`
12. `fireside_ioc`, `fireside_dice`, `fireside_calc`

- The CLI uses `fireside_server.app` to launch the server, export its schema and locate the bundled frontend for `doctor`. Both hosts obtain configuration, repositories and services from `fireside_bootstrap`.
- Play reads frozen module versions through `ModuleVersionRepository`. Its dependency graph excludes authoring and the editor. The editor installs independently of authoring, agents, the model gateway and play.
- The workshop and the server use `fireside_editor.collab.DocumentCollab`. Bootstrap selects the managed adapter for both its callers and its lifecycle. The default `DocumentRooms` calls `DocumentProjectionHook.catalog_for` to project a body and `after_projection` inside the write transaction. Bootstrap binds that hook to `fireside_authoring.service.bodies.WorldBodyService`, which resolves new links and refreshes the rule snapshot.
- Business code reaches storage only through the concrete repositories. Services depend on the `<Name>Repository` classes from `fireside_store.repos.<area>` and on `fireside_store.repositories.Repositories`; nothing else in `store` is public to business modules. Repository classes are named after what they store, with no implementation prefix such as `Sql`.
- The store owns the SQLAlchemy, Alembic, aiosqlite and greenlet dependencies. Its only product dependency is `fireside_models`.
- The domain packages `authoring`, `editor`, `play`, `media`, `access` and `agents` (together with `fireside_models` and `fireside_docs`) import no IO library and not `fireside_server`. Only `llm` and `fireside_llmkit` reach model providers: no other unit imports a model provider SDK or `fireside_llmkit`, and only `fireside_llmkit` imports the Anthropic and OpenAI SDKs and their `httpx2` client. Agent loop SDKs stay inside `agents/loops/`. Only `llm`, `fireside_llmkit` (model providers) and `fireside_websearch` (search providers) import `httpx`.
- The agents package owns pydantic-ai-harness. The server owns FastAPI, Starlette and python-multipart. The CLI owns Typer and Uvicorn.
- Model calls happen outside write transactions.
- To break an import cycle, extract the shared part into a module of the business that owns it, or into `libs/` when it carries no Fireside business. Never import upwards, and never add a catch-all `common` or `utils` layer.
- There are no layer-named directories: no `application/`, `domain/` or `protocol(s)/`.

## Modules and services

- `BaseService` subclasses live only in the owning product package's `service/` directory. `SERVICE_PACKAGES` in `fireside_bootstrap.bindings` lists every one of these packages and imports them so that the container registers the services.
- Code in a module outside `service/` does not import that module's `service/` package.
- A seam protocol (a `Protocol` that another part implements, such as `TemplateSource`, `Dice`, `WebSearch` or `DocumentIndex`) lives in the module that consumes it, not in `fireside_models`.
- `fireside_bootstrap.bindings` binds every repository that `Repositories` exposes, plus the clock, transaction scope, event collector, dice and play defaults. A new repository only needs a typed `Repositories` member. The `DocumentIndex` seam of `fireside_play` is bound to `DocumentIndexRepository`; the snapshot repositories write to it themselves, in the write that stores a snapshot, so no business module indexes anything. `Repositories` and `BlobReferenceRepository` also implement the kernel protocols of the same names, `fireside_kernel.repositories.Repositories` and `fireside_kernel.blobs.BlobReferenceRepository` (used by media garbage collection); the bindings bind each protocol to the same object and name it by module.
- `fireside_bootstrap.container.Container` is the application every host builds on: the database and its writer lock, the repositories, the model gateway, blob storage, media probes and the infrastructure adapters that services need, such as the `WebSearch` client.
- Components that exist only while the HTTP server runs belong to `fireside_server.container.ServerContainer`: the task runner, the broadcaster and its frame mapper, the game rooms, the authoring reply registry and the request limiters. They depend on the application container, never the reverse.
- The hosts and `fireside_bootstrap` define no services and do not write to repositories. Business orchestration that writes, such as installing and upgrading bundled samples (`SampleService`), is a service of its module.

## Shared models: `fireside_models`

The `fireside-models` distribution ships `fireside_models` from `packages/fireside-models/src/`.

A type belongs in `fireside_models` when at least one of these holds:

- `store` reads or writes it.
- It is the input, output or view of a public service method.
- Another module, `store`, `bootstrap`, `server` or `cli` refers to it by name.
- It is the payload of a business event.

It stays in its module when it is a `*Config` class, a working type used only inside the module, or a type that holds callables or runtime resources.

`test_models_are_pure_data` enforces these rules:

- Models are Pydantic models; `dataclasses` are not used.
  - Immutable values derive from `fireside_models.base.FrozenModel`: frozen, constructed by keyword, compared and hashed by field, and type-checked against the exact field types, while runtime validation stays in Pydantic's lax mode.
  - Request and output payloads that need their own configuration derive from `BaseModel`.
- Copy with `model.model_copy(update={...})` (unknown fields raise `TypeError`) and convert with `model.model_dump()`.
- Imports are limited to the standard library, `pydantic`, `pydantic_core`, `fireside_kernel`, `fireside_docs` and `fireside_models` itself; models import no other `fireside` package. Models define no `Protocol`, no `BaseService` and do no IO.
- The only top-level functions are the typed ID constructors `new_<kind>_id` and the pure derivations that define persisted identifiers, fingerprints and schemas (`MODEL_FUNCTIONS` in the gate).
- `fireside_models.ids` holds the ID types and the prefix table, which it registers with the kernel on import. Prefixes are persisted: never change an existing one.
- `fireside_models.events` holds the business events. Their names are part of the realtime contract.

## Libraries

Libraries under `libs/` carry no Fireside business:

- Their dependencies stay within the library layers and the third-party packages they declare.
- They define no business ID types and no business events.
- Loro stays inside `fireside_docs`, Monty (`pydantic_monty`) inside `fireside_calc`, and Pillow inside `fireside_files`.
- `fireside_files` imports only the standard library and the two dependencies its `pyproject.toml` declares, `fireside_kernel` and Pillow.
- `fireside_llmkit` imports only the standard library and the dependencies its `pyproject.toml` declares (`LLMKIT_DEPENDENCIES` in the gate): `fireside_kernel`, httpx, httpx2, Pydantic, and pydantic-ai with its Anthropic and OpenAI extras.
- `fireside_websearch` imports only the standard library and the third-party packages it declares, and declares no Fireside distribution, so it installs and runs on its own. The authoring search semantics (provider choice, credentials, availability, query rules, citations and error codes) stay in the adapter `fireside_bootstrap.web_search`.
- The libraries in the lowest layer are standalone: each imports only the standard library and the third-party packages its `pyproject.toml` declares (`STANDALONE_LIBRARIES` in the gate), so its wheel installs and works on its own.
- A standalone library raises its own exceptions. The business module that uses it turns them into Fireside errors and records, as `fireside_play.dice` turns `DiceError` into `ValidationError` and a `RollOutcome`, and `fireside_play.calculator` turns `CalculationError` into a `CalcResult` with the table's wording.

`fireside_files` holds the file mechanisms behind media: the blob directory layout (`sha256/<aa>/<bb>/<digest>`, `derived/<digest>/<variant>` and `tmp/`), content addressing, and image and audio probing. The layout is persisted workspace data: never change it. `S3BlobStore` mirrors the same layout as object keys under an optional prefix, so a workspace moves between disk and bucket without renaming a ref; its backfill (`backfill_local_to_s3`, exposed as `fireside media migrate-s3` through `fireside_bootstrap.blob_migration`) copies and verifies every object, and `storage.s3.fallback_local` keeps local reads working until the operator retires them. The library is not standalone: like `fireside_docs`, it builds on `fireside_kernel`, and its S3 backend adds boto3/botocore beside Pillow. It implements `BlobStore` from `fireside_kernel.blobs` and raises the kernel errors that the API reports unchanged, such as `E_MEDIA_CONTENT_MISSING` and `E_MEDIA_UNSUPPORTED`. It also implements the `ImageProbe` and `AudioProbe` seams in `fireside_media.probes`; business modules use those protocols, and the composition root binds the implementations. Media asset records, the upload policy, references, garbage collection and integrity checks stay in `fireside_media`, and the workspace backup in `store` keeps its own archive checks.

`fireside_llmkit` holds the provider mechanisms under the model gateway. Its failures (`ProviderFailure` and the subclasses `ProviderTransient`, `ProviderRejected` and `ProviderUnavailable`) are redacted with the kernel's `Redactor`; `http` and `sdk.classify` turn error responses and SDK exceptions into them, and the SDK clients it builds never retry on their own. `pool.HttpClientPool` keeps one HTTP client per provider endpoint, keyed by provider, base URL, a digest of the API key and the transport, on the running event loop: a changed key, URL or transport gets a new client at once, the old one closes after the provider's timeout, and closing the pool closes them all. Everything that carries Fireside's model semantics stays in `fireside_llm`: the gateway, metering, the retry loop and the usage ledger, the translation into Fireside errors (`fireside_llm.errors`), request settings such as cache keys and DeepSeek's thinking switch, routing, model purposes, settings and secrets, the model catalog, endpoint matching, the bundled models.dev snapshot, the provider adapters and the provider plugin contract.

`gateway.metered(purpose, ctx)` makes its `Metering` the current one for its scope (`get_current_metering()` in `fireside_llm._pai`), as `transaction_scope()` does the session; a task started inside the scope inherits it. `Gateway.model(spec)` hands out one `MeteredModel` per model, built once over the pooled client and shared by every call: it, the metering observer and the offline test model hold no state of a call and read the request's purpose, context, timeout and accounting from the current metering, so a request outside a metered scope fails. TypeSafe's decision rulings use the same HTTP pool through `PooledClient.post_json`, retaining connections across rulings and retries. `Gateway.aclose()` closes the pooled clients on shutdown.

Provider plugins are distributions that register in the `fireside.providers` entry point group. They build on `fireside_llm.providers` (`ProviderPlugin`, `ProviderContext`) and `fireside_llm._providers.base.ProviderAdapter`, and raise the failures from `fireside_llmkit.errors`, which the gateway retries and reports. A plugin supplies an adapter only: its provider and every callable model must still be declared in YAML. Its `model_factory(context, spec)` builds each model once; the model is shared, and reads the call it serves from `get_current_metering()` during a request. `packages/fireside-llm/tests/test_provider_plugins.py` installs such a plugin and routes a metered, retried call through an explicitly declared model.

## Operational model configuration

- YAML is the only operational configuration source. The retired `settings` table, provider-settings file, Settings APIs and frontend Settings page have no fallback or compatibility shim.
- `llm.providers.<name>` declares endpoint scalars (`kind`, optional `base_url`, timeout, concurrency and locality). `llm.models.<provider:model>` requires `provider` and the exact provider-side `model`; optional metadata, tool/JSON-schema, reasoning and cache fields sit at the same level. `llm.slots` names `default` and `cheap`, `llm.purposes` names optional purpose overrides, and `agents.roles.<role>` holds model/prompt/loop plus flat Harness scalars.
- Official `openai` uses Responses and `openai_compatible` uses Chat Completions. Models.dev and provider endpoint probes only enrich or check declared providers; they never create selectable model IDs. There is no automatic default, discovery or ad-hoc model synthesis.
- Credentials use the existing provider environment variables or `secrets.yaml` (0600). `config.example.yaml` is the configuration's documentation: it writes every declared setting at its default, the modules' entries and the startup error paths. `tests/test_yaml_config.py` holds it to that: a setting the example omits, or one it still writes after the code retired it, fails the suite. Add a new setting to the example in the same change.
- `llm.decision_models.channel_judge` names the World Interpreter Judge's (`channel_judge`) decision model: `provider` (a declared provider of a decision kind, only `typesafe`), the exact `model`, `intervention_threshold` (`0 <= t < 1`) and optional `price_in`; none has a default. A decision-kind provider serves no `llm.models` entry, and a text provider serves no decision model. `channel_judge` is a decision purpose (`DECISION_PURPOSES`): `llm.purposes.channel_judge` is refused at load and the router resolves no text purpose for it, a forced or overriding model included. The gateway chooses its route once, when it is built (`select_decision_route`, `Gateway.decision_route`): the decision model when the block is configured and its credential is set (offline under `model: test`), otherwise the language model the cheap slot resolves to (the model `llm.model` forces, else `llm.slots.cheap`, else `llm.slots.default`), answering through `LlmDecisionProvider` with self-assessed scores and the block's threshold when the block is present; with neither, every judged turn hands the floor to the Narrator. A route is never switched at runtime, so a failing decision model reaches the Narrator rather than the language model. The primary `config.example.yaml` enables the block with `jev-1.14.0`, threshold `0.1` and `price_in: 42000`. The decision model goes through `Gateway.decide` (`fireside_llm.decision`), which shares the gateway's retry policy, concurrency limits, secrets (`TYPESAFE_API_KEY`), usage ledger and transport, bounds the whole call by the provider's `timeout_s`, and validates every answer against the questions asked; the language model goes through the gateway's metered PydanticAI session on its own provider, and its usage row names that provider and model.
- Game/seat `model_id` values are historical/runtime state. Loading them does not require registry entries; executing a current AI selection does.

## Tests

- Unit tests live in `packages/<distribution>/tests/` and `libs/<library>/tests/`.
- Integration tests stay in `tests/`. This covers HTTP, WebSocket and cross-module flows, the architecture gate, and the persisted-format and contract snapshots.
- Shared helpers live in `tests/support/`. Any test imports them as `tests.support.<name>`, because pytest puts `backend/` on the path.
- pytest runs with `--import-mode=importlib`, so test file names may repeat across directories.
- When moving tests, compare the `pytest --collect-only -q` counts before and after; the count must not shrink.

## Checklists

### Adding a workspace member

1. Create the member under `packages/` for product code or `libs/` for a business-free library. Add its manifest, `src/fireside_<name>/` with `__init__.py` and `py.typed`, and a sibling `tests/` directory.
2. Declare the distributions it uses in its manifest. Add the new member to `[tool.uv.sources]` in the root `pyproject.toml` and to the manifests of its consumers. Run `uv lock` in `backend/`.
3. Place its import name in `LAYERS` or `LIBRARY_LAYERS` in the architecture gate. Add a domain package to `DOMAIN`, and a lowest-layer library to `STANDALONE_LIBRARIES`.
4. If the member defines services, import them from its `service/__init__.py` and register the package in `fireside_bootstrap.bindings.SERVICE_PACKAGES`.
5. Add the member's path and relevant integration tests to `RULES` in `scripts/test.sh`.

### Changing persisted data

- Implement repositories in `packages/fireside-store/src/fireside_store/repos/` and expose them as typed `Repositories` members. Classify new tables in `test_tables_are_classified`.
- Add a new typed ID, its prefix and its constructor to `packages/fireside-models/src/fireside_models/ids.py`.
- Add schema changes as Alembic revisions under `packages/fireside-store/src/fireside_store/schema/versions/`.

## Checks

| Scope | Command |
|---|---|
| Static checks | `scripts/check_backend.sh` from the repository root (Ruff format and lint; Pyrefly over every production file in `packages/*/src/` and `libs/*/src/`) |
| Tests | `uv run --locked pytest -q` in `backend/` |
| Architecture gate | `uv run --locked pytest -q tests/test_architecture.py` in `backend/` |
| Toolchain gate | `uv run --locked pytest -q tests/test_toolchain.py` in `backend/` |
| API contract | `backend/scripts/export_contract.sh --check` |
| Packaging | `scripts/build_release.sh --out DIRECTORY`, then `scripts/smoke_release.sh --wheels DIRECTORY` |

## Toolchain

Ruff and Pyrefly have one version source: the exact pins `ruff==…` and `pyrefly==…` in the `dev` dependency group of `pyproject.toml`, resolved in `uv.lock`. `required-version` in `[tool.ruff]` and `[tool.pyrefly]` repeats each pin, so a binary of any other version (bundled with an editor, installed globally or run through `uvx`) stops with an error instead of reporting different results. `tests/test_toolchain.py` keeps the pins, the lock, `required-version` and the running environment identical, and keeps the hooks and scripts on the locked tools.

| Entry point | How it gets Ruff and Pyrefly |
|---|---|
| `scripts/check_backend.sh` | `uv run --locked ruff …` and `uv run --locked pyrefly …` in `backend/` |
| pre-commit hooks `ruff-format-backend`, `ruff-backend`, `pyrefly-backend` | Local hooks running `uv run --project backend --locked …` from the repository root; there is no separately pinned hook repository. Ruff finds `backend/pyproject.toml` by itself, because `--config` would resolve its relative paths against the repository root and sort first-party imports differently from the script; Pyrefly gets `--config backend/pyproject.toml` |
| `scripts/test.sh`, including the `backend-unit` and `integration-changed` hooks | `uv run --locked pytest …` in `backend/`; the type gate `tests/test_id_type_safety.py` then runs `python -m pyrefly` with `--python-interpreter-path` set to the interpreter running pytest |
| Editors | The binaries of the selected project environment; `required-version` rejects a bundled binary of another version |

`uv run --locked` refuses a `uv.lock` that no longer matches `pyproject.toml`, syncs the project environment to the lock, and exports it as `VIRTUAL_ENV`. The project environment is `backend/.venv` unless `UV_PROJECT_ENVIRONMENT` names another directory, and nothing depends on where it lives: `[tool.pyrefly]` selects no interpreter and sets no site packages path (`tests/test_toolchain.py` rejects every such setting, since one would take precedence over the active environment), so Pyrefly takes the environment from `--python-interpreter-path`, else the active `VIRTUAL_ENV`, else a `.venv` next to `pyproject.toml`. The hooks and scripts therefore need `uv` on `PATH`.

Since Ruff 0.16, `ruff format` also formats Python code blocks in Markdown files; the `ruff-format-backend` hook covers Markdown under `backend/` so that it agrees with `scripts/check_backend.sh`.

To upgrade Ruff or Pyrefly:

1. Change the pin in the `dev` group and the matching `required-version`, then run `uv lock` in `backend/`. A general `uv lock --upgrade` leaves both tools where they are.
2. Run `scripts/check_backend.sh`, `prek run --all-files ruff-format-backend ruff-backend pyrefly-backend` and `uv run --locked pytest -q` in `backend/`; each syncs the environment to the new lock first.
3. Fix each new diagnostic in the code. Do not widen `ignore`, `per-file-ignores`, `exclude` or `project-excludes`, narrow the hooks or skip tests to make the upgrade pass. Disable or reconfigure a rule only as a deliberate decision, with its reason in the PR; an inline suppression names the specific false positive, as the existing ones do.
4. Commit the pins, `uv.lock` and the fixes in one PR that lists the new diagnostics and how each was handled.
