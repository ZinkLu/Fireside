"""Read Markdown YAML front matter."""

from __future__ import annotations

from typing import Any, cast

import yaml

from fireside_kernel.errors import ValidationError


def normalize_newlines(text: str) -> str:
    """Normalize input line endings."""
    return text.removeprefix("﻿").replace("\r\n", "\n").replace("\r", "\n")


def split_front_matter(filename: str, text: str) -> tuple[dict[str, Any], str]:
    """Return the metadata and body of a Markdown document."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0 or text[end + 4 : end + 5] not in ("", "\n"):
        raise _problem(filename, "Close the front matter with ---")
    try:
        loaded = yaml.safe_load(text[4:end])
    except yaml.YAMLError as exc:
        raise _problem(filename, "Invalid front matter") from exc
    if loaded is None:
        return {}, text[end + 4 :].lstrip("\n")
    if not isinstance(loaded, dict):
        raise _problem(filename, "Front matter must be a key-value mapping")
    return cast("dict[str, Any]", loaded), text[end + 4 :].lstrip("\n")


def _problem(filename: str, message: str) -> ValidationError:
    return ValidationError(f"{filename}: {message}", {"file": filename})


__all__ = ["normalize_newlines", "split_front_matter"]
