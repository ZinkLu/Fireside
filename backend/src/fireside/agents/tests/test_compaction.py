"""The fingerprint a background summary is written back against."""

from __future__ import annotations

import json

from fireside.agents.compaction import SessionSnapshot, session_messages


def _session(*texts: str) -> str:
    return json.dumps([{"kind": "request", "parts": [{"content": text}]} for text in texts])


def test_a_summary_replaces_its_snapshot_and_keeps_later_turns_verbatim_and_in_order():
    snapshot = SessionSnapshot.of("test:model", _session("one", "two", "three"))
    assert (snapshot.model_id, snapshot.length) == ("test:model", 3)
    current = _session("one", "two", "three", "four", "five")
    spliced = snapshot.splice(_session("summary", "three"), current)
    assert spliced is not None
    assert [m["parts"][0]["content"] for m in session_messages(spliced)] == ["summary", "three", "four", "five"]


def test_the_fingerprint_ignores_how_the_json_was_written():
    messages = [{"kind": "request", "parts": [{"content": "one", "part_kind": "user-prompt"}]}]
    compact = json.dumps(messages, separators=(",", ":"))
    spaced = json.dumps([{"parts": [{"part_kind": "user-prompt", "content": "one"}], "kind": "request"}], indent=2)
    assert SessionSnapshot.of("m", compact) == SessionSnapshot.of("m", spaced)
    assert SessionSnapshot.of("m", compact).splice(_session("summary"), spaced) is not None


def test_a_rewritten_or_shorter_history_discards_the_summary():
    snapshot = SessionSnapshot.of("test:model", _session("one", "two"))
    # A message of the snapshot changed, as when a model switch rewrote the history.
    assert snapshot.splice(_session("summary"), _session("one", "TWO", "three")) is None
    # The stored session no longer holds the whole snapshot.
    assert snapshot.splice(_session("summary"), _session("one")) is None
    assert snapshot.splice(_session("summary"), "[]") is None


def test_a_summary_shrinks_only_when_it_has_fewer_messages():
    snapshot = SessionSnapshot.of("test:model", _session("a" * 500, "b"))
    assert snapshot.shrinks(_session("summary"))
    assert not snapshot.shrinks(_session("x", "y"))
