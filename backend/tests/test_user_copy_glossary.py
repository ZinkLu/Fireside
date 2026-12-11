"""Application instructions, metadata and error strings are written in English."""

import ast
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SOURCE_ROOTS = (BACKEND / "packages", BACKEND / "libs")
HAN = re.compile(r"[\u3400-\u9fff]")


def test_backend_uses_english_literals_and_prompts():
    violations = []
    backend = BACKEND
    paths = [
        *(path for root in SOURCE_ROOTS for path in root.rglob("*.py")),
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
    resources = (
        path for root in SOURCE_ROOTS for pattern in ("**/prompts/*.md", "**/*.json") for path in root.glob(pattern)
    )
    for path in resources:
        if HAN.search(path.read_text()):
            violations.append(str(path.relative_to(backend)))
    assert not violations, "\n".join(violations)
