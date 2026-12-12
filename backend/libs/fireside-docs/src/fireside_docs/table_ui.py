"""Validate the portable card language. Its vocabulary and bounds are shared with play-ui."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from importlib.resources import files
from typing import NamedTuple, Never
from xml.etree import ElementTree as ET

import tinycss2
from fireside_kernel.errors import ValidationError

SCHEMA = json.loads(files("fireside_docs").joinpath("table-ui-schema.json").read_text())
_LIMITS = SCHEMA["limits"]
_NUMBER = r"-?(?:[0-9]*[.])?[0-9]+"
_FUNCTION = re.compile(r"([a-z-]+)\(([^()]*)\)")
_URL = re.compile(r"""url\(\s*(['"]?)asset:([a-zA-Z][a-zA-Z0-9_-]*)\1\s*\)""")


def _accept(kind: str, value: str) -> bool:
    if kind == "corner" and value in {"50%", "999px"}:
        return True
    if bounds := SCHEMA["ranges"].get(kind):
        number = re.fullmatch(f"({_NUMBER})(px|rem|em|%)?", value)
        if not number:
            return False
        unit = number[2] or ("" if "" in bounds else "px" if number[1] == "0" else "")
        return unit in bounds and bounds[unit][0] <= float(number[1]) <= bounds[unit][1]
    if item := SCHEMA["lists"].get(kind):
        parts = value.split()
        return 1 <= len(parts) <= 4 and all(_accept(item, part) for part in parts)
    if kind == "border":
        return _border(value)
    if kind in SCHEMA["shadows"]:
        return _shadow(kind, value)
    if kind in SCHEMA["backgrounds"]:
        return _background(kind, value)
    return _atom(kind, value)


def _border(value: str) -> bool:
    allowed = ["width", "lineStyle", "color"]
    for part in value.split():
        matched = next((k for k in allowed if _accept(k, part)), None)
        if not matched:
            return False
        allowed.remove(matched)
    return bool(value)


def _shadow(kind: str, value: str) -> bool:
    sizes = SCHEMA["shadows"][kind]
    if value == "none":
        return True
    layers = value.split(",")
    for layer in layers:
        parts = layer.split()
        if "inset" in parts and kind == "box":
            parts.remove("inset")
        for part in parts:
            if _accept("color", part):
                parts.remove(part)
                break
        if not 2 <= len(parts) <= len(sizes) or not all(_accept(sizes[i], v) for i, v in enumerate(parts)):
            return False
    return len(layers) <= SCHEMA["layers"][kind]


def _background(kind: str, value: str) -> bool:
    for layer in value.split(","):
        parts = layer.replace("/", " / ").split()
        if kind == "background":
            if not parts or any(
                p != "/" and not any(_atom(k, p) for k in ("color", "image", "position", "size", "repeat"))
                for p in parts
            ):
                return False
        elif not 1 <= len(parts) <= {"position": 4, "size": 2, "repeat": 2}.get(kind, 1) or not all(
            _atom(kind, p) for p in parts
        ):
            return False
    return True


def _atom(kind: str, value: str) -> bool:
    return re.fullmatch(SCHEMA["patterns"].get(kind, kind), value) is not None


def _function(match: re.Match[str]) -> str:
    name, args = match[1], match[2].strip()
    if name in SCHEMA["filters"] and _accept(name, args):
        return "FILTER"
    if re.fullmatch(SCHEMA["colorFunctions"], name) and re.fullmatch(
        rf"{_NUMBER}(?:deg|%)?(?:(?:\s*[,/]\s*|\s+){_NUMBER}%?){{2,3}}", args
    ):
        return "COLOR"
    if name == "color-mix" or re.fullmatch(SCHEMA["gradient"], name):
        stops = args.split(",")
        colors = sum(any(_atom("color", p) for p in stop.split()) for stop in stops)
        if colors >= 2 and re.fullmatch(r"[a-z0-9#.,% +\-]+", args.replace("COLOR", "color")):
            return "COLOR" if name == "color-mix" else "IMAGE"
    raise ValueError(f"unsupported or out-of-range {name}()")


def _css(kind: str, value: str, assets: Mapping[str, str]) -> None:
    def image(match: re.Match[str]) -> str:
        if match[2] not in assets:
            raise ValueError(f"unknown asset {match[2]}")
        return "IMAGE"

    if any(c in value for c in ("\\", "/*", "!", ";", "{", "}")):
        raise ValueError("unsupported CSS syntax")
    if "@" in value:
        raise ValueError("unsupported CSS syntax")
    value = _URL.sub(lambda m: "@" + image(m) + "@", value).lower().replace("@image@", "IMAGE")
    for _ in range(8):
        if "(" not in value:
            break
        value = _FUNCTION.sub(_function, value)
    if not _accept(kind, " ".join(value.split())):
        raise ValueError(f"invalid or out-of-range {kind} value")


class _Location(NamedTuple):
    line: int
    tag: str
    source: str

    def _line(self, attr: str, prop: str) -> int:
        if not attr:
            return self.line
        # ElementTree normalizes newlines in attributes. Locate the failing declaration
        # against the original opening tag so multiline CSS points at the author's line.
        for match in re.finditer(r"""([\w-]+)\s*=\s*(["'])(.*?)\2""", self.source, re.DOTALL):
            if match[1] != attr:
                continue
            offset = match.start()
            if prop and (key := re.search(rf"(?:^|;)\s*({re.escape(prop)})\s*:", match[3])):
                offset = match.start(3) + key.start(1)
            return self.line + self.source.count("\n", 0, offset)
        return self.line

    def fail(self, reason: str, attr: str = "", prop: str = "") -> Never:
        line = self._line(attr, prop)
        label = " ".join(filter(None, (f"line {line}", f"<{self.tag}>", attr, prop)))
        raise ValidationError(
            f"Invalid table_ui {label}: {reason}",
            {
                "line": line,
                "tag": self.tag,
                "attribute": attr,
                "property": prop,
                "reason": reason,
            },
        )


def _style(at: _Location, value: str, assets: Mapping[str, str]) -> None:
    for part in value.split(";"):
        if any(mark in part for mark in ("/*", "\\", "{", "}", "!")) or part.count("(") != part.count(")"):
            at.fail("unsupported CSS syntax", "style", part.partition(":")[0].strip())
    for declaration in tinycss2.parse_blocks_contents(value, skip_whitespace=True, skip_comments=False):
        if declaration.type != "declaration":
            at.fail("expected a CSS declaration", "style")
        prop = declaration.name
        if prop not in SCHEMA["properties"] or declaration.important:
            at.fail("forbidden property or priority", "style", prop)
        try:
            _css(SCHEMA["properties"][prop], tinycss2.serialize(declaration.value), assets)
        except (ValueError, RecursionError) as exc:
            at.fail(str(exc), "style", prop)


def _valid_ratio(value: str) -> bool:
    pair = re.fullmatch(f"({_NUMBER}):({_NUMBER})", value)
    low, high = _LIMITS["ratio"]
    return bool(pair and float(pair[2]) > 0 and low <= float(pair[1]) / float(pair[2]) <= high)


def _color(at: _Location, key: str, value: str) -> None:
    try:
        _css("color", value, {})
    except ValueError as exc:
        at.fail(str(exc), key)


def _attribute(at: _Location, key: str, value: str) -> None:
    rule = SCHEMA["tags"][at.tag].get(key)
    match rule:
        case "@ratio":
            if not _valid_ratio(value):
                at.fail("expected W:H between 0.5 and 4", key)
        case "@color":
            _color(at, key, value)
        case "@gap":
            if not _accept("gap", value if value.endswith("px") else value + "px"):
                at.fail("expected 0..32px", key)
        case "@key":
            if not value.strip():
                at.fail("empty key", key)
        case _ if rule != "@string":
            if not rule or value not in rule.split("|"):
                at.fail(f"expected {rule}" if rule else "unknown attribute", key)


def _structure(at: _Location, node: ET.Element, parent: str) -> None:
    if at.tag not in SCHEMA["tags"] or (at.tag == SCHEMA["root"]) != (not parent):
        at.fail("unexpected tag or root")
    if parent == "frame" and at.tag not in SCHEMA["frameChildren"]:
        at.fail("not a frame child")
    if len(node) and at.tag not in [*SCHEMA["containers"], "frame"]:
        at.fail("children are forbidden")
    text = node.text or ""
    if (node.tail or "").strip() or (len(text) > _LIMITS["text"] if at.tag == "text" else text.strip()):
        at.fail("only text accepts plain text up to 240 characters")
    for key in SCHEMA["required"].get(at.tag, []):
        if key not in node.attrib:
            at.fail("required", key)


def _anchors(at: _Location, node: ET.Element) -> None:
    coords = {}
    for key in SCHEMA["anchors"]:
        if (value := node.get(key)) is not None:
            if not re.fullmatch(_NUMBER + "%", value) or not 0 <= float(value[:-1]) <= 100:
                at.fail("expected 0% to 100%", key)
            coords[key] = float(value[:-1])
    for a, b in (("x", "w"), ("y", "h")):
        if coords.get(a, 0) + coords.get(b, 0) > 100:
            at.fail("frame bounds exceed 100%", f"{a}+{b}")


def _xml_root(xml: str) -> ET.Element:
    if len(xml.encode()) > _LIMITS["bytes"] or "<!" in xml or "<?" in xml or re.search(r"\sxmlns[:= ]", xml):
        raise ValidationError("Invalid table_ui XML: maximum 32 KiB, no declarations, namespaces or DTDs")
    try:
        root = ET.fromstring(xml)  # noqa: S314 - byte limit and rejection of all DTDs above prevent expansion
    except ET.ParseError as exc:
        raise ValidationError(f"Invalid table_ui XML: {exc}") from exc
    return root


def validate_xml(xml: str, assets: Mapping[str, str], *, frozen: bool = False) -> None:
    """Frozen documents with valid structure still render after stale CSS declarations are dropped."""
    root = _xml_root(xml)
    starts = iter(m.start() for m in re.finditer(r"<(?!/)", xml))
    count = 0

    def visit(node: ET.Element, parent: str, depth: int) -> None:
        nonlocal count
        count += 1
        start = next(starts)
        end = xml.find("<", start + 1)
        at = _Location(xml.count("\n", 0, start) + 1, node.tag, xml[start : end if end >= 0 else len(xml)])
        if depth > _LIMITS["depth"] or count > _LIMITS["nodes"]:
            at.fail("maximum depth 10 and 160 elements")
        _structure(at, node, parent)
        if parent == "frame":
            _anchors(at, node)
        for key, value in node.attrib.items():
            if key == "style":
                if not frozen:
                    _style(at, value, assets)
            elif parent != "frame" or key not in SCHEMA["anchors"]:
                _attribute(at, key, value)
        for child in node:
            visit(child, node.tag, depth + 1)

    visit(root, "", 1)
