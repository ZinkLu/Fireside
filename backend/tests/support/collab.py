"""Document collaboration over the global realtime socket (`doc.*` messages), for tests."""

from __future__ import annotations

import base64
import itertools
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import loro
from fireside_docs.collaboration import apply_update, export_updates, open_body, project, replace_markdown

WS_PATH = "/api/v1/ws"
WS_HEADERS = {"host": "localhost", "origin": "http://localhost"}


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def same_version(left: bytes, right: bytes) -> bool:
    """Whether two encoded Loro version vectors are equal; their encodings need not be byte-identical."""
    a, b = loro.VersionVector.decode(left), loro.VersionVector.decode(right)
    return a.includes_vv(b) and b.includes_vv(a)


def unb64(text: str) -> bytes:
    return base64.b64decode(text)


class DocSocket:
    """One authenticated realtime connection that edits documents through `doc.*` messages.

    Every frame received is kept in `seen`; `docs` holds the client-side Loro document of each subscription.
    """

    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.seen: list[dict[str, Any]] = []
        self.docs: dict[str, loro.LoroDoc] = {}
        self.versions: dict[str, bytes] = {}
        self._seq: dict[str, itertools.count[int]] = {}

    def send(self, **message: Any) -> None:
        self.ws.send_json(message)

    def until(self, predicate: Callable[[dict[str, Any]], bool], timeout: float = 15.0) -> dict[str, Any]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            message = self.ws.receive_json()
            self.seen.append(message)
            if predicate(message):
                return message
        raise AssertionError(f"no matching message within {timeout}s; last: {self.seen[-5:]}")

    def subscribe_raw(self, entity_id: str, sub: str = "doc", *, version: bytes | None = None) -> dict[str, Any]:
        """Send `doc.subscribe` and return the `doc.sync` or `error` answer without applying it."""
        message: dict[str, Any] = {"type": "doc.subscribe", "sub": sub, "entity_id": entity_id}
        if version is not None:
            message["version"] = b64(version)
        self.send(**message)
        return self.until(lambda m: m["type"] in ("doc.sync", "error") and m.get("sub") == sub)

    def subscribe(self, entity_id: str, sub: str = "doc", *, doc: loro.LoroDoc | None = None) -> loro.LoroDoc:
        """Join a document, resuming `doc` from its version if given, and return the synchronised document."""
        answer = self.subscribe_raw(entity_id, sub, version=doc.oplog_vv.encode() if doc is not None else None)
        assert answer["type"] == "doc.sync", answer
        update = unb64(answer["update"])
        if doc is None:
            doc = open_body(update)
        elif update:
            apply_update(doc, update)
        self.docs[sub] = doc
        self.versions[sub] = unb64(answer["version"])
        self._seq.setdefault(sub, itertools.count())
        return doc

    def push(self, sub: str, update: bytes) -> int:
        """Send `doc.update` and return its sequence number."""
        seq = next(self._seq.setdefault(sub, itertools.count()))
        self.send(type="doc.update", sub=sub, seq=seq, update=b64(update))
        return seq

    def answer(self, sub: str, seq: int) -> dict[str, Any]:
        """Wait for the `doc.ack` or `error` that answers one `doc.update`."""
        return self.until(lambda m: m["type"] in ("doc.ack", "error") and m.get("sub") == sub and m.get("seq") == seq)

    def edit(self, sub: str, markdown: str) -> dict[str, Any]:
        """Rewrite the subscription's document to `markdown`, push the delta and return the server's answer."""
        doc = self.docs[sub]
        before = doc.oplog_vv
        replace_markdown(doc, markdown)
        return self.answer(sub, self.push(sub, export_updates(doc, before)))

    def change(self, sub: str) -> bytes:
        """Wait for the next `doc.change`, apply it to the subscription's document and return its bytes."""
        frame = self.until(lambda m: m["type"] == "doc.change" and m.get("sub") == sub)
        update = unb64(frame["update"])
        apply_update(self.docs[sub], update)
        return update

    def markdown(self, sub: str = "doc") -> str:
        return project(self.docs[sub])

    def unsubscribe(self, sub: str = "doc") -> None:
        self.send(type="unsubscribe", sub=sub)


@contextmanager
def doc_socket(client: Any, token: str | None = None, headers: dict[str, str] | None = None) -> Iterator[DocSocket]:
    """Open the global realtime socket, authenticate and yield a `DocSocket`."""
    with client.websocket_connect(WS_PATH, headers={**WS_HEADERS, **(headers or {})}) as ws:
        ws.send_json({"type": "auth", "token": token})
        socket = DocSocket(ws)
        ready = socket.until(lambda m: m["type"] in ("ready", "error"))
        assert ready["type"] == "ready", ready
        yield socket


def read_body(client: Any, entity_id: str) -> loro.LoroDoc:
    """The document body as a subscriber sees it."""
    with doc_socket(client) as socket:
        return socket.subscribe(entity_id)


def edit_body(client: Any, entity_id: str, markdown: str) -> None:
    """Edit a body as an editor would, then read the document back, which waits for the stored projection."""
    with doc_socket(client) as socket:
        socket.subscribe(entity_id)
        ack = socket.edit("doc", markdown)
        assert ack["type"] == "doc.ack", ack
    response = client.get(f"/api/v1/entities/{entity_id}")
    assert response.status_code == 200, response.text


__all__ = [
    "WS_HEADERS",
    "WS_PATH",
    "DocSocket",
    "b64",
    "doc_socket",
    "edit_body",
    "read_body",
    "same_version",
    "unb64",
]
