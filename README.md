# Fireside

English | [简体中文](README.zh-CN.md)

![Two players and two crystalline AI companions gather by a lakeside campfire. An open book and five polyhedral dice rest on a low wooden table.](assets/hero.webp)

Fireside is a tabletop role-playing game (TRPG) table that runs on your own machine. An author prepares rules, worlds and modules; at the table, every seat — GM, player or standalone NPC — can be held by a human or by an AI.

## Who it is for

- **Groups who want to play tonight.** Short a GM or a player? Let an AI take the empty seat and keep going.
- **Authors and GMs.** Build rules, worlds and modules in the workshop, try them with AI players, then run them for friends.
- **Solo players who want a real table.** Fireside is not a one-on-one chat and not a murder-mystery script with a single fixed truth. Stories grow out of play, driven by a GM, and every seat has its own knowledge boundary.

## What a session feels like

You open the lobby, pick a sample module or one of your own, and choose AI GM or human GM. You invite friends to their seats and let AI fill the rest. The GM sets the scene, calls on players, asks for rolls and reveals clues; each seat sees only what its character knows, keeps a free notebook, and can send private messages to the GM. Out-of-character chat lives in its own panel, so the table can talk even while the game is paused.

Hand your seat to an AI mid-game, or take one back from it — the new controller inherits the seat's full context. Pause and resume, and when the story ends, export the replay from the public view, a single seat's view, or the host's view.

## Run it locally

Local development uses CPython 3.13, uv, Node and pnpm. From the repository root, start the offline service and the frontend:

```bash
FIRESIDE_MODEL=test scripts/dev.sh
```

Open the frontend address printed in the terminal, install a sample module from the lobby and arrange the seats. For real play, copy [backend/config.example.yaml](backend/config.example.yaml) into your workspace, explicitly declare each provider and model, and set `llm.slots.default`. Credentials come from provider environment variables or the existing `secrets.yaml` file (mode `0600`), never the committed example. The example makes TypeSafe's Jev decision model the channel judge (`channel_judge`), which decides whether the GM takes the floor before the next queued speaker. Each judged turn sends a small public projection of the table to TypeSafe: the turn's text, the on-scene character names and the queue, the current scene with its latest public events, the adventure's title, lobby card text and rules title, and the game's GM persona. It needs `TYPESAFE_API_KEY`. Without the key at startup, or without `llm.decision_models`, the server picks a text model to judge instead: the fast model (`llm.slots.cheap`), else the main model (`llm.slots.default`). That model receives the same projection through its own provider, answers the same question, and reports its own uncalibrated scores. If Jev is picked but fails while you play, the GM takes the floor; no other model judges that turn. Your workspace lives in `~/.fireside` by default; there is no frontend Settings or database configuration fallback.

## Credits

The bundled D&D SRD 5.2.1 content is by Wizards of the Coast LLC and licensed under CC BY 4.0; see [Credits.md](backend/packages/fireside-samples/src/fireside_samples/rules/dnd5e-srd/Credits.md) for sources and adaptations.

## License

- **Code:** Licensed under the [Apache License 2.0](LICENSE) (`Copyright 2026 Fireside Contributors`). See [NOTICE](NOTICE) for attributions and third-party notices.
- **Original bundled adventures and artwork:** The original sample modules in [backend/packages/fireside-samples/src/fireside_samples/play/](backend/packages/fireside-samples/src/fireside_samples/play/LICENSE) and artwork in [assets/](assets/LICENSE) are licensed under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).
- **D&D SRD 5.2.1 rules and public world:** The bundled D&D SRD 5.2.1 material remains licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) by Wizards of the Coast LLC; see [Credits.md](backend/packages/fireside-samples/src/fireside_samples/rules/dnd5e-srd/Credits.md).

## For contributors

Technical constraints, architecture and conventions live in [AGENTS.md](AGENTS.md); the backend's structure and dependency rules are in [backend/AGENTS.md](backend/AGENTS.md).
