"""Exercise the request-local evidence ledger and the actual tool host's paging limits."""

import json
import re
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fireside_agents.config import AgentsConfig
from fireside_agents.tool_host import ToolHost
from fireside_agents.tools import ENOUGH, ToolOutputBudget, TurnDeps
from fireside_authoring.service.context import progressive_context
from fireside_authoring.service.tools import CONTINUED, AuthoringTools
from fireside_authoring.workspace import ReadLedger, ReadRange, WorkspaceView
from fireside_models.authoring import (
    AuthoringMessage,
    AuthoringTarget,
    BeforeState,
    Citation,
    Operation,
    Proposal,
    Snapshot,
)
from fireside_models.llm import CallContext
from fireside_models.rule import RuleDocumentSchema
from fireside_models.world import Entity, TreeNode, World

NOW = datetime.now(UTC)
WORLD = World(id="wld_port", name="Harbor", description="Ships in the fog.", updated_at=NOW, created_at=NOW)
SCHEMA = RuleDocumentSchema(system="port", title="Harbor", doc_types=())
TARGET = AuthoringTarget(world_id=WORLD.id, name=WORLD.name, revision="base")


def entity(id, name, body="", **kw):
    return Entity(id=id, name=name, body_markdown=body, container_id=WORLD.id, **kw)


def view(docs, tree=(), proposals=()):
    return WorkspaceView(
        Snapshot(world=WORLD.model_copy(update={"file_tree": tree}), entities=tuple(docs), revision="base"), proposals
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
        assert brief["editing"] == {
            "staging": True,
            "limits": {"tool_calls": 40, "write_calls": 30, "documents": 30, "created": 10},
        }
        ask_ctx = progressive_context(view(docs), ReadLedger(), selected, "Summarize.", "ask", (), history, SCHEMA)
        assert "editing" not in json.loads(ask_ctx.prompt)
    assert max(sizes) < 1200 and max(sizes) - min(sizes) < 10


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


async def test_header_only_attributes_are_recorded_in_ledger_and_citable():
    # Document with empty body and structured attributes (e.g. a character stat block).
    stat_block = entity("ent_stats", "Aboleth", "", attributes={"hp": 135, "ac": 17, "cr": "10"})
    empty_doc = entity("ent_empty", "Blank Sheet", "", attributes={})
    tools, ledger = host(view([stat_block, empty_doc]))

    out = await call(tools, "read_document", doc=stat_block.id)
    assert '"hp":135' in out
    assert stat_block.id in ledger.entries
    assert any(r.field == "attributes" for r in ledger.entries[stat_block.id].ranges)
    [cite] = ledger.citations((stat_block.id,))
    assert cite.id == stat_block.id and "135" in cite.excerpt

    # Empty body with empty attributes still marks header_read, without granting a spurious body citation.
    await call(tools, "read_document", doc=empty_doc.id)
    assert ledger.has_read_header(empty_doc.id)
    assert empty_doc.id not in ledger.entries


async def test_minimum_page_limit_always_advances_read_document_cursor():
    cjk_a, cjk_b, cjk_c = chr(0x6807), chr(0x9898), chr(0x6E2F)
    nasty_body = f"# {cjk_a}{cjk_b}\n" + (f'"\\{cjk_a}{cjk_c}🙂\t' * 250) + f"\n{cjk_b}{cjk_c}"
    doc = entity(
        "ent_min",
        f"{cjk_a}{cjk_b}{cjk_c}" * 20,
        nasty_body,
        aliases=tuple(f"{cjk_a}{i}" for i in range(20)),
        summary=f"{cjk_b}{cjk_c}" * 100,
        attributes={f"k{i}": f'{cjk_c}"\\' * 30 for i in range(15)},
    )
    tools, _ = host(view([doc]), page=400, total=200000, calls=200)
    cursor = (1, 0)
    recovered: dict[int, str] = {}
    steps = 0
    while True:
        steps += 1
        assert steps < 150
        text = await call(tools, "read_document", doc=doc.id, start_line=cursor[0], start_column=cursor[1])
        rows = text.split("\n")
        if cursor == (1, 0):
            rows.pop(0)
        for row in rows[:-1]:
            num, content = row.split("\t", 1)
            recovered[int(num)] = recovered.get(int(num), "") + content.removesuffix(CONTINUED)
        if rows[-1] == "End of document":
            break
        match = re.fullmatch(r"Continue at start_line=(\d+) start_column=(\d+)", rows[-1])
        assert match is not None, rows[-1]
        next_cursor = (int(match[1]), int(match[2]))
        assert next_cursor > cursor, f"cursor did not advance: {cursor} -> {next_cursor}"
        cursor = next_cursor
    assert "\n".join(recovered.values()) == nasty_body


@pytest.mark.parametrize("page_chars", [400, 401, 450, 500, 650, 1200, 6000])
async def test_all_read_tools_never_exceed_page_budget_with_cjk_and_escapes(page_chars):
    harbor, fog, sec, hit, old = chr(0x6E2F), chr(0x96FE), chr(0x8282), chr(0x547D), chr(0x65E7)
    tricky = f'{harbor}"\\\t\r\b\f🙂'
    docs = [
        entity(
            f"ent_{i}",
            f"{fog}{harbor}{tricky}{i}" * 4,
            f"# {sec}{i}\n\n" + (tricky * 120) + f"\n{hit}{harbor} {i}\n" + (harbor * 300),
            aliases=(f"{sec}{tricky}{i}",),
            summary=tricky * 40,
            attributes={"note": tricky * 50, "tag": f"{hit}{harbor}{i}"},
        )
        for i in range(25)
    ]
    folders = (
        TreeNode(id="fld_cjk", kind="folder", name=f"{fog}{sec}" + tricky * 6),
        *(TreeNode(id=d.id, kind="file", parent_id="fld_cjk") for d in docs),
    )
    ops = tuple(
        Operation(
            action="update_entity",
            entity_id=docs[i].id,
            body_markdown=tricky * 400,
            before=BeforeState(name=docs[i].name, body_markdown=f"{old}{sec}" * 300),
        )
        for i in range(5)
    )
    prop = Proposal(
        id="prop_stress",
        world_id=WORLD.id,
        session_id=None,
        status="pending",
        summary=tricky * 60,
        operations=ops,
        citations=(),
        base_revision="base",
        created_at=NOW,
    )
    tools, _ = host(view(docs, folders, proposals=(prop,)), page=page_chars, total=500000, calls=100)
    await call(tools, "list_folder")
    await call(tools, "list_folder", folder="fld_cjk")
    await call(tools, "find_documents", query=f"{fog}{harbor}")
    await call(tools, "search_text", query=f"{hit}{harbor}")
    await call(tools, "read_document", doc=docs[0].id)
    await call(tools, "read_document", doc=docs[0].id, start_line=3, start_column=10)
    await call(tools, "get_proposal", id=prop.id)


async def test_proposal_diffs_show_the_seat_a_type_change_drops():
    hero = entity("ent_h", "Hero", "base", doc_type="character")
    retyped = Operation(
        action="update_entity",
        entity_id=hero.id,
        doc_type="text",
        before=BeforeState(name=hero.name, doc_type="character"),
        before_seat="player",
    )
    renamed = Operation(
        action="update_entity",
        entity_id=hero.id,
        name="Heroine",
        before=BeforeState(name=hero.name, doc_type="character"),
        before_seat="npc",
    )
    # The seat survives storage, which the read tool pages proposals from.
    stored = tuple(Operation.model_validate(op.to_storage_dict()) for op in (retyped, renamed))
    proposal = Proposal(
        id="prop_seat",
        world_id=WORLD.id,
        session_id=None,
        status="pending",
        summary="Retype the hero",
        operations=stored,
        citations=(),
        base_revision="base",
        created_at=NOW,
    )
    tools, _ = host(view([hero], proposals=(proposal,)))
    items = json.loads(await call(tools, "get_proposal", id=proposal.id))["items"]
    assert "-seat: player" in items[0]["diff"] and "+seat: none" in items[0]["diff"]
    # A seat the change keeps is context, not a change.
    assert " seat: npc" in items[1]["diff"] and "-seat" not in items[1]["diff"] and "+seat" not in items[1]["diff"]
