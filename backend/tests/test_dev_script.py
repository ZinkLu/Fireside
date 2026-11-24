"""The dev script preserves explicit model configuration."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize("model", [None, "", "test", "deepseek:deepseek-flash"])
def test_dev_preserves_explicit_model_without_defaulting_to_test(tmp_path: Path, model: str | None) -> None:
    script = tmp_path / "scripts" / "dev.sh"
    script.parent.mkdir()
    shutil.copyfile(Path(__file__).resolve().parents[2] / "scripts" / "dev.sh", script)
    python = tmp_path / "backend" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.touch(mode=0o700)
    (tmp_path / "frontend" / "node_modules").mkdir(parents=True)
    bins = tmp_path / "bin"
    bins.mkdir()
    capture = tmp_path / "model.txt"
    for name, body in (
        ("uv", 'printf %s "${FIRESIDE_MODEL-unset}" > "$DEV_MODEL_CAPTURE"\nsleep 2\n'),
        ("pnpm", "sleep 2\n"),
    ):
        executable = bins / name
        executable.write_text("#!/usr/bin/env bash\n" + body)
        executable.chmod(0o700)
    env = {**os.environ, "PATH": f"{bins}{os.pathsep}{os.environ['PATH']}", "FIRESIDE_HOME": ""}
    env["DEV_MODEL_CAPTURE"] = str(capture)
    env.pop("FIRESIDE_MODEL", None)
    if model is not None:
        env["FIRESIDE_MODEL"] = model
    result = subprocess.run(["bash", str(script)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert capture.read_text() == (model or "unset")
    if model == "test":
        assert "deterministic offline model" in result.stdout
