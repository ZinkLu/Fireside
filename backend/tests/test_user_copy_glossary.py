"""Application instructions, metadata and error strings are written in English."""

import ast
import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "libs"
HAN = re.compile(r"[\u3400-\u9fff]")


def test_backend_uses_english_literals_and_prompts():
    violations = []
    backend = SOURCE.parent
    paths = [
        *SOURCE.rglob("*.py"),
        *backend.joinpath("tests").rglob("*.py"),
        *backend.joinpath("scripts").rglob("*.py"),
    ]
    for path in paths:
        source = path.read_text()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and HAN.search(node.value):
                violations.append(f"{path.relative_to(backend)}:{node.lineno}")
        if HAN.search(source) and not any(item.startswith(f"{path.relative_to(backend)}:") for item in violations):
            violations.append(str(path.relative_to(backend)))
    for path in (*SOURCE.glob("*/src/**/prompts/*.md"), *SOURCE.glob("*/src/**/*.json")):
        if HAN.search(path.read_text()):
            violations.append(str(path.relative_to(SOURCE)))
    assert not violations, "\n".join(violations)
