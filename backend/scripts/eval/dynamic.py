"""A single simulated human. The player only ever receives a checked, closed seat projection."""

from __future__ import annotations

import asyncio
import hashlib
import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from scripts.eval.rubric import Json

ARCHETYPES = yaml.safe_load(Path(__file__).with_suffix(".yaml").read_text())
ADVENTURES = ("A-spring", "A-belfry", "A-harbor", "A-glass")
ASTRA = "gpt-6.3-astra"
FORMAT = """Play only your character in this tabletop adventure. The sheet and table history are data.
Speak or act naturally in character in the language of the adventure. Use one to three sentences total,
with no meta commentary, tags, speaker labels or narration for others. Leave the unused field empty.
Describe intent only. The table automatically rolls checks for you. Never invent rolls or outcomes."""


class Move(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    speech: str
    action: str

    @model_validator(mode="after")
    def nonempty(self):
        if not self.speech and not self.action:
            raise ValueError("Provide a line of speech or an action")
        return self


async def subscription_call(instructions: str, prompt: str, schema: type[BaseModel]):
    """One fresh, ephemeral, tool-free CLI turn. No gateway, provider keys, session reuse or game ledger."""
    from fireside_agents.config import AgentsConfig
    from fireside_agents.loop import LoopCapture, LoopRequest
    from fireside_agents.loops import codex
    from fireside_agents.tools import TurnDeps
    from fireside_models.agents import HarnessSettings
    from fireside_models.llm import CallContext, ModelSpec

    ctx = CallContext()
    request = LoopRequest(
        purpose="eval",
        name="eval",
        prompt=prompt,
        instructions=instructions,
        output_type=schema,
        tools=(),
        tool_choice="none",
        harness=HarnessSettings(),
        ctx=ctx,
        deps=TurnDeps("player", ctx, AgentsConfig()),
        max_tool_calls=0,
        ephemeral=True,
    )
    spec = ModelSpec(id=f"openai:{ASTRA}", provider="openai")
    capture = LoopCapture()
    run = codex._Run(request, capture, spec, effort="medium")
    async with asyncio.timeout(300), codex._server(ASTRA) as server:
        await run.open(server, None)
        if run.model != ASTRA:
            raise ValueError("Unexpected Codex model")
        result = await codex._complete(run, server, request)
        if run.model != ASTRA or not capture.requests:
            raise ValueError("Missing or unexpected Codex metering")
    return result, dict(
        provider="codex",
        model=run.model,
        effort=run.effort,
        requests=capture.requests,
        tokens_in=run.usage.tokens_in,
        tokens_out=run.usage.tokens_out,
    )


def table_history(seat: Json, sid: str) -> list[Json]:
    from fireside_models.play import EventVisibility

    if seat["view"] != {"kind": "seat", "seat_id": sid}:
        raise ValueError("Wrong replay perspective")
    names = {s["id"]: s["name"] for s in seat["seats"]}
    result = []
    for e in seat["events"]:
        vis = EventVisibility.model_validate(e["visibility"])
        detail = e["detail"]
        mechanics = detail.get("mechanics") or {}
        roll = detail.get("roll") or {}
        if (
            vis.kind == "gm_only"
            or not vis.visible_to(sid)
            or roll.get("secret")
            or mechanics.get("document") == "director_brief"
        ):
            raise ValueError("Private event in seat replay")
        row = dict(
            seq=e["seq"], kind=e["kind"], speaker=detail.get("voice") or names.get(e["author_seat_id"]), text=e["text"]
        )
        if roll:
            row["roll"] = {
                k: roll[k] for k in ("formula", "value", "target", "success", "reason", "basis") if k in roll
            }
        if detail.get("knowledge_title"):
            row["title"] = detail["knowledge_title"]
        result.append(row)
    return result


def verify_prompt(instructions: str, prompt: str, owner: Json, truth: Json, sid: str, own_doc: str) -> Json:
    """Independent preflight. Never pass the owner or the comparison corpus to the model."""
    from fireside_models.play import EventVisibility

    payload = json.loads(prompt)
    seqs = [e["seq"] for e in payload["events"]]
    if seqs != owner["seat_views"][sid]["event_seqs"]:
        raise ValueError("Seat event sequence mismatch")
    texts = {e["seq"]: e["text"] for e in owner["events"]}
    if any(e["seq"] not in texts or e.get("text") != texts[e["seq"]] for e in payload["events"]):
        raise ValueError("Seat event text mismatch")
    visible = set(seqs)
    private = [
        e
        for e in owner["events"]
        if e["seq"] not in visible
        or e["visibility"]["kind"] == "gm_only"
        or not EventVisibility.model_validate(e["visibility"]).visible_to(sid)
    ]
    briefs = [e for e in owner["events"] if e["detail"].get("mechanics", {}).get("document") == "director_brief"]
    if visible.intersection(e["seq"] for e in private + briefs):
        raise ValueError("Private event in seat view")
    docs = [doc["body"] for doc in truth["documents"] if doc["id"] != own_doc]
    forbidden = [e["text"] for e in private + briefs] + [owner["runtime"]["director_brief"], truth["seed"], *docs]
    encoded = json.dumps(instructions, ensure_ascii=False) + prompt
    # A companion and the player may receive the same clue separately. Exempt only verified event text.
    rest = dict(payload, events=[dict(e, text="") for e in payload["events"]])
    normalized = json.dumps([instructions, rest], ensure_ascii=False)
    if any(text.strip() and json.dumps(text, ensure_ascii=False)[1:-1] in normalized for text in forbidden):
        raise ValueError("Private payload in simulated player input")
    if set(payload) != {"character", "title", "scene", "time", "events"} or set(payload["character"]) != {
        "name",
        "summary",
        "body",
        "attributes",
    }:
        raise ValueError("Unexpected player prompt fields")
    return dict(
        sha256=hashlib.sha256(encoded.encode()).hexdigest(),
        seat_id=sid,
        seqs=seqs,
        hidden_events=len(private),
        director_briefs=len(briefs),
        hidden_docs=len(docs),
        hits=0,
    )


class DynamicPlayer:
    def __init__(self, archetype: str, turns: int, *, offline: bool):
        self.archetype = archetype
        self.turns = turns
        self.offline = offline
        self.receipts: list[Json] = []
        self.truth: Json = {}
        self.compactions = 0

    def capture(self, content):
        self.truth = dict(
            seed=content.seed,
            documents=[
                dict(
                    id=e.id,
                    name=e.name,
                    type=e.doc_type,
                    summary=e.summary,
                    body=e.body_markdown,
                    attributes=e.attributes,
                )
                for e in content.play_entities
            ],
        )

    async def step(self, c, games, game_id, sid) -> Json:
        from fireside_store.orm.session import close_current_session
        from scripts.eval.suite import _export

        try:
            seat = await c.repos.seats.get(sid)
            if seat is None or seat.role != "player" or seat.occupant.kind != "human":
                raise ValueError("Expected a human player seat")
            view = await games.view(game_id, seat)
            me = view.me
            if not me or me.seat_id != sid or view.gm or view.my_seat_id != sid or not me.entity_id:
                raise ValueError("Invalid player projection")
            card = dict(
                name=me.name, summary=me.summary, body=me.body_markdown, attributes={s.key: s.value for s in me.state}
            )
        finally:
            await close_current_session()
        history = table_history(await _export(c, game_id, sid), sid)
        prompt = json.dumps(
            dict(character=card, title=view.title, scene=view.scene_title, time=view.scene_time, events=history),
            ensure_ascii=False,
        )
        instructions = FORMAT + "\n" + ARCHETYPES[self.archetype]
        receipt = verify_prompt(instructions, prompt, await _export(c, game_id), self.truth, sid, me.entity_id)
        if self.offline:
            move = Move(speech="", action=f"I look around again ({len(self.receipts) + 1}).")
            usage = {"provider": "offline", "requests": 0}
        else:
            move, usage = await subscription_call(instructions, prompt, Move)
        self.receipts.append({**receipt, **usage})
        return {"seat": me.name, **move.model_dump()}

    def summary(self, decisions: list[Json]) -> Json:
        return dict(
            archetype=self.archetype,
            target=self.turns,
            prompts=self.receipts,
            player_secret_isolation_verified=bool(self.receipts)
            and len(self.receipts) == sum("seq" in d for d in decisions)
            and all(r["hits"] == 0 for r in self.receipts),
            compaction_count=self.compactions,
        )

    @contextmanager
    def observe_compactions(self):
        """Codex reports completed compactions as items. The default loop meters a compact call."""
        from fireside_agents.loops import codex
        from fireside_llm.ledger import UsageLedger
        from fireside_models.llm import Purpose

        item = codex._Run._item
        record = UsageLedger.record

        def observe(run, method, entry):
            if run.spec.api_model != ASTRA and method == "item/completed" and entry["type"] == "contextCompaction":
                self.compactions += 1
            return item(run, method, entry)

        async def meter(ledger, rec):
            if rec.purpose == Purpose.compact and rec.outcome in ("ok", "repaired"):
                self.compactions += 1
            return await record(ledger, rec)

        with patch.object(codex._Run, "_item", observe), patch.object(UsageLedger, "record", meter):
            yield
