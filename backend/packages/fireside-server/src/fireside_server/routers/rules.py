"""A rule workspace, its immutable reference text and sample-backed calculator."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, File, UploadFile
from fireside_kernel.errors import NotFound
from pydantic import BaseModel, Field, JsonValue

from fireside_agents.tools import TurnDeps, define_tool
from fireside_authoring.service.rules import RuleService, parse_rule_zip
from fireside_editor.collab import DocumentCollab
from fireside_models.ids import EntityId
from fireside_models.limits import RULE_PACKAGE_BYTES
from fireside_models.llm import CallContext, Purpose
from fireside_models.play import CalcResult
from fireside_models.rule import DocumentTypeSchema, Rule
from fireside_models.world import Entity
from fireside_play.calculator import run_calculation
from fireside_server.container import ServerContainer
from fireside_server.deps import document_collab, get_container, owner_only, write

router = APIRouter(tags=["rules"], dependencies=[Depends(owner_only)])


class RuleSaveIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    doc_types: tuple[DocumentTypeSchema, ...] = ()


class RuleCalcIn(BaseModel):
    entity_id: EntityId
    code: str = Field(min_length=1, max_length=16384)
    reason: str = ""


class RuleCalcOut(BaseModel):
    code: str
    reason: str
    result: JsonValue
    summary: str
    error: str

    @classmethod
    def of(cls, res: CalcResult) -> RuleCalcOut:
        # The sandbox keeps nothing, so the edits a calculation makes to its sample are not part of the answer.
        summary = "" if res.error else json.dumps(res.result, ensure_ascii=False)
        return cls(**res.model_dump(exclude={"edits"}), summary=summary)


class RuleAiTestIn(BaseModel):
    entity_id: EntityId
    prompt: str = Field(min_length=1, max_length=8000)


class RuleAiTestOut(BaseModel):
    reply: str
    calculations: list[RuleCalcOut]


@router.get("/rules", operation_id="rules_list")
async def list_rules(c: ServerContainer = Depends(get_container)) -> list[Rule]:
    return list(await c.repos.rule_snapshots.list_rules())


@router.get("/rules/{system}", operation_id="rules_get")
async def get_rule(system: str, c: ServerContainer = Depends(get_container)) -> Rule:
    return await (await c.load(RuleService)).get(system)


@router.put("/rules/{system}", operation_id="rules_update")
async def save_rule(system: str, body: RuleSaveIn, c: ServerContainer = Depends(get_container)) -> Rule:
    async with write(c):
        return await (await c.load(RuleService)).save(system, body.title, body.doc_types)


@router.post("/rules/import", status_code=201, operation_id="rules_import")
async def import_rule_folder(file: UploadFile = File(...), c: ServerContainer = Depends(get_container)) -> Rule:
    raw = await file.read(RULE_PACKAGE_BYTES + 1)
    folder = await asyncio.to_thread(parse_rule_zip, raw)
    async with write(c):
        return await (await c.load(RuleService)).install(folder)


async def _sample(c: ServerContainer, system: str, entity_id: EntityId) -> Entity:
    await (await c.load(RuleService)).get(system)
    entity = await c.repos.entities.get(entity_id)
    if entity is None:
        raise NotFound("document", entity_id)
    return entity


@router.post("/rules/{system}/calculate", operation_id="rules_calculate")
async def calculate_rule(system: str, body: RuleCalcIn, c: ServerContainer = Depends(get_container)) -> RuleCalcOut:
    entity = await _sample(c, system, body.entity_id)
    result = await asyncio.to_thread(
        run_calculation, body.code, docs={entity.name: entity.attributes}, reason=body.reason
    )
    return RuleCalcOut.of(result)


@router.post("/rules/{system}/ai-test", operation_id="rules_ai_test")
async def ai_test_rule(
    system: str,
    body: RuleAiTestIn,
    c: ServerContainer = Depends(get_container),
    collab: DocumentCollab = Depends(document_collab),
) -> RuleAiTestOut:
    # Barrier: the rule snapshot the model reads is refreshed from every edit made in live rule editors.
    await collab.flush_all()
    entity = await _sample(c, system, body.entity_id)
    snapshot = await c.repos.rule_snapshots.active(system)
    if snapshot is None:
        raise NotFound("rule", system)
    calculations: list[RuleCalcOut] = []
    docs = {entity.name: entity.attributes}

    async def calculate(deps: TurnDeps, code: str, reason: str = "") -> str:
        """Run deterministic Python code in Monty. Finish with a JSON scalar, list, or dictionary.

        docs maps the exact sample name directly to its attribute dictionary. For example, a sample
        named "Skiff" with a speed attribute exposes docs["Skiff"]["speed"]. Local Python variables
        may be defined before the final expression.
        """
        result = RuleCalcOut.of(await asyncio.to_thread(run_calculation, code, docs=docs, reason=reason))
        calculations.append(result)
        return result.model_dump_json()

    host = await c.agent_host()
    instance = await host.instance("authoring_assistant", Purpose.rule_sandbox.value)
    result = await instance.run(
        instructions="Test the rule against the supplied document. "
        "Verify numerical results with calculate using Python expressions. The tool's docs mapping exposes only "
        "the sample's attributes, keyed by its exact name. Return a JSON-compatible value and report any ambiguity.\n"
        + snapshot.core_markdown,
        prompt=json.dumps({"question": body.prompt, "document": entity.model_dump()}, ensure_ascii=False),
        output_type=str,
        ctx=CallContext(world_id=entity.container_id),
        tools=(define_tool(calculate),),
        max_tool_calls=6,
    )
    return RuleAiTestOut(reply=result.output, calculations=calculations)
