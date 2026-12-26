# Fireside

English | [简体中文](README.zh-CN.md)

![Two players and two crystalline AI companions gather by a lakeside campfire. An open book and five polyhedral dice rest on a low wooden table.](assets/hero.webp)

Fireside is a tabletop role-playing game (TRPG) table that runs on your own machine. An author prepares rules, worlds and modules; at the table, a human GM can host the session or hand hosting to Fireside's **World Interpreter** (composed of a front-stage **Narrator**, a backstage **Director** and a floor **Judge**), while every player and standalone NPC seat can be held by a human or by an AI.

## Who it is for

- **Groups who want to play tonight.** Short a GM or a player? Let the World Interpreter host or let an AI take an empty seat and keep going.
- **Authors and GMs.** Build rules, worlds and modules in the workshop, try them with AI players, then run them for friends. [Write and playtest a short module](docs/writing-modules.md) or [use the Fireside skill to package Obsidian notes](skills/fireside-module/SKILL.md).
- **Solo players who want a real table.** Fireside is not a one-on-one chat and not a murder-mystery script with a single fixed truth. Stories grow out of play, run by a human GM or the World Interpreter, and every seat has its own knowledge boundary.

## What a session feels like

You open the lobby, pick a sample module or one of your own, and choose AI hosting (the World Interpreter) or a human GM. You invite friends to their seats and let AI fill the rest. The host — whether the Narrator or a human GM — sets the scene, calls on players, asks for rolls and reveals clues; each seat sees only what its character knows, keeps a free notebook, and can send private messages to the host. Out-of-character chat lives in its own panel, so the table can talk even while the game is paused.

Hand your seat to an AI mid-game, or take one back from it — the new controller inherits the seat's full context. Pause and resume, and when the story ends, export the replay from the public view, a single seat's view, or the host's view.

![The Story Table in Spring Pavilion. The GM sees the cast, a traveller speaking by the hearth and the scene controls.](assets/story-table.png)

## Run it locally

Install CPython 3.13, uv, Node and pnpm. Run the commands below from the repository root. Your workspace defaults to `~/.fireside`. Open the address printed by the development server, install a sample module in the lobby and choose your seats.

### Play with your Codex login

For personal play, install the [Codex CLI](https://developers.openai.com/codex/cli/) on your PATH and run `codex login` with a ChatGPT subscription that includes Codex. If you're already signed in, check with `codex login status`. You can play without a separate API key.

Create `~/.fireside/config.yaml` with the following settings, or merge them into your configuration. Remove any `model: test` override. Choose a model available to your login, replacing all three occurrences of `gpt-6.1-sol` if needed.

```yaml
agents:
  loop: codex
llm:
  providers:
    openai: {kind: openai}
  models:
    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol, tools: true}
  slots:
    default: openai:gpt-6.1-sol
```

Run `scripts/dev.sh`. The World Interpreter's Narrator and Director, AI seats, workshop assistant and rule sandbox use Codex. Codex keeps seat conversations in its own local history. If you share the machine or have a global Codex `AGENTS.md`, set `CODEX_HOME` to a clean, private directory before login and keep it set when starting Fireside.

### Try the offline demo

With the default `pydantic_ai` engine, try the interface using scripted replies.

```bash
FIRESIDE_MODEL=test scripts/dev.sh
```

### Private deployments and other providers

Use [backend/config.example.yaml](backend/config.example.yaml) to configure provider endpoints, models and the default slot. Set `agents.roles.<role>.loop` to override the engine for one role. For HTTP providers, supply credentials through provider environment variables or `secrets.yaml` (mode `0600`). Codex runs under the server user's own CLI login. Keep personal credentials off shared servers.

The World Interpreter's **Judge** (the channel judge) decides when the Narrator should interrupt a speaking queue. It always uses a separate provider. The example selects TypeSafe Jev with `TYPESAFE_API_KEY`. Without that key or configuration at startup it selects the cheap text model, then the default if no cheap model is set. With only a Codex login, the Judge lacks an API key and the Narrator takes the floor when a ruling is needed. A failing Judge never switches providers mid-game.

The Judge receives the current turn, on-scene cast, queue, scene and recent public events, adventure title, lobby card text, rules title and the Narrator's persona. A text model reports self-assessed scores.

## Credits

The bundled D&D SRD 5.2.1 content is by Wizards of the Coast LLC and licensed under CC BY 4.0; see [Credits.md](backend/packages/fireside-samples/src/fireside_samples/rules/dnd5e-srd/Credits.md) for sources and adaptations.

## License

- **Code:** Licensed under the [Apache License 2.0](LICENSE) (`Copyright 2026 Fireside Contributors`). See [NOTICE](NOTICE) for attributions and third-party notices.
- **Original bundled adventures and artwork:** The original sample modules in [backend/packages/fireside-samples/src/fireside_samples/play/](backend/packages/fireside-samples/src/fireside_samples/play/LICENSE) and artwork in [assets/](assets/LICENSE) are licensed under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
- **D&D SRD 5.2.1 rules and public world:** The bundled D&D SRD 5.2.1 material remains licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) by Wizards of the Coast LLC; see [Credits.md](backend/packages/fireside-samples/src/fireside_samples/rules/dnd5e-srd/Credits.md).

## For contributors

Technical constraints, architecture and conventions live in [AGENTS.md](AGENTS.md); the backend's structure and dependency rules are in [backend/AGENTS.md](backend/AGENTS.md).
