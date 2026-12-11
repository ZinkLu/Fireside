"""Command names, options, defaults, help text and exit codes form the CLI contract."""

from __future__ import annotations

import json
from pathlib import Path

import typer.main
from fireside_cli import main

SNAPSHOT = Path(__file__).with_name("cli_contract.json")


def _value(value: object) -> object:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_value(item) for item in value]
    return str(value)


def _param(param) -> dict[str, object]:
    return {
        "name": param.name,
        "kind": type(param).__name__,
        "opts": list(param.opts),
        "secondary_opts": list(param.secondary_opts),
        "type": param.type.name,
        "required": param.required,
        "default": _value(param.default),
        "multiple": param.multiple,
        "nargs": param.nargs,
        "envvar": _value(param.envvar),
        "help": getattr(param, "help", None),
        "is_flag": getattr(param, "is_flag", False),
        "hidden": getattr(param, "hidden", False),
    }


def _command(command) -> dict[str, object]:
    described: dict[str, object] = {
        "help": command.help,
        "short_help": command.short_help,
        "hidden": command.hidden,
        "no_args_is_help": command.no_args_is_help,
        "params": [_param(param) for param in command.params],
    }
    # Typer vendors Click, so groups are recognized by their command table.
    commands = getattr(command, "commands", None)
    if isinstance(commands, dict):
        described["commands"] = {name: _command(sub) for name, sub in sorted(commands.items())}
    return described


def current_contract() -> dict[str, object]:
    exit_codes = {name: getattr(main, name) for name in sorted(vars(main)) if name.startswith("EXIT_")}
    return {"exit_codes": exit_codes, "app": _command(typer.main.get_command(main.app))}


def test_cli_contract_matches_snapshot():
    assert current_contract() == json.loads(SNAPSHOT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    SNAPSHOT.write_text(json.dumps(current_contract(), indent=2) + "\n", encoding="utf-8")
