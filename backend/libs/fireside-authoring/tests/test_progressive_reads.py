"""Exercise the request-local evidence ledger and the actual tool host's paging limits."""

import json
import re
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fireside_agents.config import AgentsConfig
from fireside_agents.tool_host import ToolHost
from fireside_agents.tools import ENOUGH, ToolOutputBudget, TurnDeps
from fireside_authoring.application.context import progressive_context
from fireside_authoring.application.tools import CONTINUED, AuthoringTools
from fireside_authoring.application.workspace import ReadLedger, ReadRange, WorkspaceView
from fireside_authoring.domain.model import (
    AuthoringMessage,
    AuthoringTarget,
    BeforeState,
    Citation,
    Operation,
    Proposal,
    Snapshot,
)
from fireside_llm import CallContext
from fireside_world.domain.doc_schemas import RuleDocumentSchema
from fireside_world.domain.model import Entity, TreeNode, World

NOW = datetime.now(UTC)
WORLD = World(id="wld_port", name="Harbor", description="Ships in the fog.", updated_at=NOW, created_at=NOW)
SCHEMA = RuleDocumentSchema(system="port", title="Harbor", doc_types=())
TARGET = AuthoringTarget(world_id=WORLD.id, name=WORLD.name, revision="base")


def entity(id, name, body="", **kw):
    return Entity(id=id, name=name, body_markdown=body, container_id=WORLD.id, **kw)


def view(docs, tree=(), proposals=()):
    return WorkspaceView(
        Snapshot(world=replace(WORLD, file_tree=tree), entities=tuple(docs), revision="base"), proposals
    )


def host(view, page=6000, total=180000, calls=40):
    ledger = ReadLedger()
    budget = ToolOutputBudget(page_chars=page, remaining=total)
    tools = AuthoringTools(view=view, ledger=ledger, budget=budget)
    deps = TurnDeps(
        role="authoring_assistant", ctx=CallContext(), config=AgentsConfig(), max_tool_calls=calls, output_budget=budget
    )
    return ToolHost(tools.library(), deps), ledger


async def call(tools, name, **args):
    reply = await tools.call(name, args)
    assert not reply.is_error, reply.text
    record = tools.deps.tool_calls[-1]
    assert len(reply.text) == record.result_chars <= tools.deps.output_budget.page_chars
    return reply.text


def test_only_counts_grow_in_the_brief_for_10_1000_and_20000_documents():
    target = entity("ent_target", "Pilot", "# North\n\nA secret from the west.\nNext line")
    selected = TARGET.model_copy(update={"entity_id": target.id, "selected_text": "west.\nNext"})
    history = tuple(
        AuthoringMessage(
            id=f"m_{i}",
            session_id="ses",
            content=str(i) + "z" * 7000,
            role="assistant" if i % 2 else "user",
            created_at=NOW,
        )
        for i in range(18)
    )
    sizes = []
    for n in (10, 1000, 20000):
        docs = [target, *(entity(f"ent_{i}", f"Hidden title {i}", "Unrelated paragraphs.") for i in range(n - 1))]
        ledger = ReadLedger()
        context = progressive_context(view(docs), ledger, selected, "Expand.", "edit", (), history, SCHEMA)
        brief = json.loads(context.prompt)
        sizes.append(len(context.prompt))
        assert brief["workspace"]["stats"]["documents"] == n
        assert brief["target"]["outline"] == [{"line": 1, "heading": "# North"}]
        assert brief["target"]["selection"] == {
            "text": "west.\nNext",
            "occurrences": 1,
            "start_offset": 27,
            "end_offset": 37,
            "lines": [3, 4],
        }
        assert (
            "A secret" not in context.prompt and "Hidden title" not in context.prompt and "zzzz" not in context.prompt
        )
        assert [(m.role, m.content) for m in context.history] == [(m.role, m.content[:4000]) for m in history[-12:]]
        assert list(ledger.entries) == [WORLD.id]
    assert max(sizes) < 1000 and max(sizes) - min(sizes) < 10


async def test_directory_paths_unfiled_filtering_and_ambiguous_names_are_metadata_only():
    a, b, c = (
        entity("ent_a", "Pilot", "harbor", aliases=("Captain",)),
        entity("ent_b", "Pilot", "boats"),
        entity("ent_c", "Lost log", "outside the tree"),
    )
    tree = (
        TreeNode(id="ships", name="Ships", kind="folder"),
        TreeNode(id="fleet", name="Fleet", kind="folder", parent_id="ships"),
        TreeNode(id=a.id, kind="file", parent_id="fleet"),
        TreeNode(id=b.id, kind="file"),
    )
    tools, ledger = host(view([a, b, c], tree))
    root = json.loads(await call(tools, "list_folder"))["items"]
    assert [i["id"] for i in root] == ["ships", b.id, "__unfiled__"]
    assert (root[0]["documents"], root[0]["folders"]) == (1, 1)
    found = json.loads(await call(tools, "find_documents", query="apt", folder="Ships", doc_type="text"))
    assert [(i["id"], i["path"]) for i in found["items"]] == [(a.id, "Ships/Fleet/Pilot")]
    assert json.loads(await call(tools, "list_folder", folder="__unfiled__"))["items"][0]["id"] == c.id
    assert not ledger.entries
    assert (await tools.call("find_documents", {})).is_error
    ambiguous = await tools.call("read_document", {"doc": "Pilot"})
    assert ambiguous.is_error and a.id in ambiguous.text and b.id in ambiguous.text
    assert "Ships/Fleet/Pilot" in ambiguous.text
    assert "1\tharbor" in await call(tools, "read_document", doc="Ships/Fleet/Pilot")
    assert "1\tboats" in await call(tools, "read_document", doc=b.id)
    assert "1\toutside" in await call(tools, "read_document", doc="Lost log")
    assert (await tools.call("read_document", {"doc": "foreign"})).is_error


@pytest.mark.parametrize("page_chars", [499, 6000])
async def test_oversized_physical_lines_resume_at_the_exact_column(page_chars):
    original = "# Draft\n\n" + '"\\\t🙂' * 3000 + "\nNext [[link|display]].\n"
    e = entity("ent_x", "Long", original, attributes={"huge": "x" * 10000})
    tools, ledger = host(view([e]), page=page_chars, calls=80)
    cursor = {"start_line": 1, "start_column": 0}
    recovered = {}
    while True:
        rows = (await call(tools, "read_document", doc=e.id, max_lines=2, **cursor)).split("\n")
        if cursor == {"start_line": 1, "start_column": 0}:
            header = json.loads(rows.pop(0))
            assert header["id"] == e.id and header["body_lines"] == 5
            assert header["truncated"]
        data = rows[:-1]
        assert 1 <= len(data) <= 2
        for row in data:
            n, text = row.split("\t", 1)
            recovered[int(n)] = recovered.get(int(n), "") + text.removesuffix(CONTINUED)
        if rows[-1] == "End of document":
            break
        line, column = re.fullmatch(r"Continue at start_line=(\d+) start_column=(\d+)", rows[-1]).groups()
        cursor = {"start_line": int(line), "start_column": int(column)}
    assert "\n".join(recovered.values()) == original
    assert ledger.entries[e.id].citation.excerpt == "# Draft\n"
    spans = ledger.entries[e.id].ranges
    assert spans[0] == ReadRange(1, 0, 2, 0)
    assert any(r.start_line == r.end_line == 3 and r.start_column > 0 for r in spans)
    assert spans[-1].end_line == 5


async def test_page_cursors_and_citations_follow_the_results_actually_disclosed():
    harbor = chr(0x6E2F)  # Chinese ideograph for harbor.
    docs = [
        entity(f"ent_{i}", f"Routes {i}", f"Prelude\n{i}{harbor}log" + harbor * 180, attributes={"color": "blue"})
        for i in range(165)
    ]
    tools, ledger = host(view(docs), page=650, calls=80)
    for tool, args in (("list_folder", {"folder": "__unfiled__"}), ("find_documents", {"query": "Routes"})):
        page = json.loads(await call(tools, tool, **args))
        n = page["next_offset"]
        assert page["total"] == len(docs) and 0 < n < 30
        assert json.loads(await call(tools, tool, offset=n, **args))["items"][0]["id"] == docs[n].id
    assert not ledger.entries
    page = json.loads(await call(tools, "search_text", query=f"{harbor} BLUE"))
    for item in page["items"]:
        hit = item["snippets"][0]
        assert hit["field"] == "body" and hit["line"] == 2 and harbor in hit["text"]
        assert ledger.entries[item["id"]].citation.excerpt == hit["text"]
    assert list(ledger.entries) == [item["id"] for item in page["items"]]
    assert page["next_offset"] == len(ledger.entries)
    first = docs[0]
    await call(tools, "read_document", doc=first.id)
    assert len(ledger.citations((first.id, first.id))) == 1
    assert (
        json.loads(await call(tools, "search_text", query="BLUE", offset=150))["items"][0]["snippets"][0]["field"]
        == "attributes"
    )
    assert (await tools.call("search_text", {"query": "BLUE", "offset": 151})).is_error
    assert json.loads(await call(tools, "search_text", query=f"absent {harbor}"))["total"] == 0


async def test_budget_exhaustion_and_paged_proposal_diffs_never_grant_document_citations():
    e = entity("ent_a", "Ledger", "base")
    ops = tuple(
        Operation(
            action="update_entity",
            entity_id=e.id,
            body_markdown=str(i) * 2500,
            before=BeforeState(name=e.name, body_markdown="original"),
        )
        for i in range(3)
    )
    proposal = Proposal(
        id="prop_x",
        world_id=WORLD.id,
        session_id=None,
        status="pending",
        summary="Prior draft",
        operations=ops,
        citations=(),
        base_revision="base",
        created_at=NOW,
    )
    tools, ledger = host(view([e], proposals=(proposal,)), page=550, total=1200)
    p = json.loads(await call(tools, "get_proposal", id=proposal.id))
    assert p["next_offset"] == 1 and p["status"] == "pending"
    assert "-original" in p["items"][0]["diff"] and "+000" in p["items"][0]["diff"]
    p = json.loads(await call(tools, "get_proposal", id=proposal.id, offset=1))
    assert p["next_offset"] == 2 and "+111" in p["items"][0]["diff"]
    assert await call(tools, "read_document", doc=e.id) == ENOUGH
    assert sum(r.result_chars for r in tools.deps.tool_calls) <= 1200 and not ledger.entries
    tools, _ = host(view([e]), calls=1)
    assert (await tools.call("get_proposal", {"id": proposal.id})).is_error
    assert await call(tools, "read_document", doc=e.id) == ENOUGH
