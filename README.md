# Fireside

English | [简体中文](README.zh-CN.md)

![Two humans and two crystalline AI companions sit around a firelit oval table with an open blank book and unmarked dice.](assets/hero.webp)

Fireside is a tabletop role-playing game (TRPG) table that runs on your own machine. An author prepares rules, worlds and modules; at the table, every seat — GM, player or standalone NPC — can be held by a human or by an AI.

## Who it is for

- **Groups who want to play tonight.** Short a GM or a player? Let an AI take the empty seat and keep going.
- **Authors and GMs.** Build rules, worlds and modules in the workshop, try them with AI players, then run them for friends.
- **Solo players who want a real table.** Fireside is not a one-on-one chat and not a murder-mystery script with a single fixed truth. Stories grow out of play, driven by a GM, and every seat has its own knowledge boundary.

## What a session feels like

You open the lobby, pick a sample module or one of your own, and choose AI GM or human GM. You invite friends to their seats and let AI fill the rest. The GM sets the scene, calls on players, asks for rolls and reveals clues; each seat sees only what its character knows, keeps a free notebook, and can send private messages to the GM. Out-of-character chat lives in its own panel, so the table can talk even while the game is paused.

Hand your seat to an AI mid-game, or take one back from it — the new controller inherits the seat's full context. Split the party into teams, pause and resume, and when the story ends, export the replay from the public view, a single seat's view, or the host's view.

## Run it locally

You need Python 3.12 or later, uv, Node and pnpm. From the repository root, start the offline service and the frontend:

```bash
FIRESIDE_MODEL=test scripts/dev.sh
```

Open the frontend address printed in the terminal, install a sample module from the lobby and arrange the seats. For real play, configure a model provider in Settings. Your workspace lives in `~/.fireside` by default.

## Credits

The bundled D&D SRD 5.2.1 content is by Wizards of the Coast LLC and licensed under CC BY 4.0; see [Credits.md](backend/src/fireside/samples/rules/dnd5e-srd/Credits.md) for sources and adaptations.

## For contributors

Technical constraints, architecture and conventions live in [AGENTS.md](AGENTS.md); the backend's structure and dependency rules are in [backend/AGENTS.md](backend/AGENTS.md).
