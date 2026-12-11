"""Ruff and Pyrefly have one version source, and the checks do not depend on where the environment lives.

The dev group in pyproject.toml pins each tool to one version, uv.lock records it, and required-version makes any
other binary fail. Scripts and pre-commit hooks run the locked tools through `uv run --locked`; the pytest gates run
the tools installed next to their own interpreter. See "Toolchain" in backend/AGENTS.md.
"""

import importlib.metadata
import re
import tomllib
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
PYPROJECT = tomllib.loads((BACKEND / "pyproject.toml").read_text())
TOOLS = ("pyrefly", "ruff")
HOOK_RUNNER = ["uv", "run", "--project", "backend", "--locked"]
# Pyrefly settings that tie the check to one particular Python environment or bypass it: the interpreter selection
# options, which take precedence over the active VIRTUAL_ENV, and the site packages path under its current and legacy
# spellings.
ENVIRONMENT_KEYS = {
    "conda-environment",
    "fallback-python-interpreter-name",
    "python-interpreter-find-command",
    "python-interpreter-path",
    "site-package-path",
    "site-packages-path",
    "site_package_path",
    "skip-interpreter-query",
}


def locked_versions() -> dict[str, str]:
    packages = tomllib.loads((BACKEND / "uv.lock").read_text())["package"]
    return {package["name"]: package["version"] for package in packages if package["name"] in TOOLS}


def test_dev_group_pins_the_locked_versions():
    pins = {}
    for requirement in PYPROJECT["dependency-groups"]["dev"]:
        name = re.match(r"[\w.-]+", requirement).group().lower()
        if name in TOOLS:
            pinned = re.fullmatch(rf"{name}==(\d[\w.]*)", requirement.replace(" ", ""))
            assert pinned, f"Pin {name} to one exact version, not {requirement!r}"
            pins[name] = pinned.group(1)
    assert pins == locked_versions(), "Run uv lock in backend/ after changing a pin"


def test_tool_settings_require_the_locked_versions():
    required = {tool: PYPROJECT["tool"][tool].get("required-version") for tool in TOOLS}
    assert required == {tool: f"=={version}" for tool, version in locked_versions().items()}


def test_environment_runs_the_locked_versions():
    installed = {tool: importlib.metadata.version(tool) for tool in TOOLS}
    assert installed == locked_versions(), "The environment is stale: run uv sync --locked in backend/"


def test_locked_environment_installs_all_workspace_members():
    for base in ("libs", "packages"):
        for manifest in (BACKEND / base).glob("*/pyproject.toml"):
            project = tomllib.loads(manifest.read_text())["project"]
            assert importlib.metadata.version(project["name"]) == project["version"]


def test_pre_commit_hooks_run_the_locked_tools():
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text())
    tools = set()
    for repo in config["repos"]:
        for hook in repo["hooks"]:
            if not any(tool in f"{repo['repo']} {hook['id']} {hook.get('entry', '')}" for tool in TOOLS):
                continue
            assert repo["repo"] == "local", f"{hook['id']} pins its own version through {repo['repo']}"
            assert hook["language"] == "system", hook["id"]
            command = hook["entry"].split()
            assert command[: len(HOOK_RUNNER)] == HOOK_RUNNER, f"{hook['id']} must start with {' '.join(HOOK_RUNNER)}"
            tool = command[len(HOOK_RUNNER)]
            tools.add(tool)
            # Resolve settings as scripts/check_backend.sh does, from the repository root where the hooks run. Ruff
            # finds backend/pyproject.toml itself (--config would resolve its relative paths against the repository
            # root); Pyrefly needs --config, or files under packages/ and libs/ stop at their own pyproject.toml.
            if tool == "ruff":
                assert "--config" not in command, hook["id"]
            else:
                assert "--config backend/pyproject.toml" in hook["entry"], hook["id"]
    assert tools == set(TOOLS)


def test_scripts_use_the_locked_environment_wherever_it_lives():
    for name in ("check_backend.sh", "test.sh"):
        script = (ROOT / "scripts" / name).read_text()
        assert "uv run --locked" in script, name
        assert ".venv/bin/" not in script, f"{name} must not run executables from a fixed backend/.venv"


def test_pyrefly_settings_name_no_environment():
    assert not ENVIRONMENT_KEYS & set(PYPROJECT["tool"]["pyrefly"])


def test_pyrefly_hook_covers_every_workspace_source():
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text())
    (hook,) = (h for repo in config["repos"] for h in repo["hooks"] if h["id"] == "pyrefly-backend")
    for base in ("libs", "packages"):
        for source in (BACKEND / base).glob("*/src/**/*.py"):
            path = source.relative_to(ROOT).as_posix()
            assert re.search(hook["files"], path), path
            assert not re.search(hook.get("exclude", "^$"), path), path
