"""The SQLite document index: what a query finds across snapshots, in which order, and that rows are write-once."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence

import pytest

from fireside_models.document_index import DocumentMatches, IndexDocument, SnapshotRef
from tests.support.cjk import (
    AT,
    CHECK,
    COUNTER,
    DISADVANTAGE,
    HIDDEN,
    PERCEPTION,
    ROLL,
    SILVER_NOTE,
    UNDER,
    WHEN,
)
from tests.support.env import Env, make_env

MODULE = SnapshotRef(kind="module", id="mvr_index")
WORLD = SnapshotRef(kind="world", id="wsn_index")
RULE = SnapshotRef(kind="rule", id="rsn_index")
ALL = (MODULE, WORLD, RULE)


def doc(
    key: str,
    name: str,
    text: str = "",
    *,
    doc_type: str = "text",
    aliases: tuple[str, ...] = (),
    folders: tuple[str, ...] = (),
) -> IndexDocument:
    return IndexDocument(
        key=key,
        ref="/".join((*folders, name)),
        doc_type=doc_type,
        name=name,
        aliases=aliases,
        folders=folders,
        text=text,
    )


@pytest.fixture
async def env(tmp_path) -> AsyncGenerator[Env]:
    env = await make_env(tmp_path)
    yield env
    await env.db.dispose()


async def _index(env: Env, snapshot: SnapshotRef, *documents: IndexDocument) -> None:
    async with env.write() as repos:
        await repos.document_index.index_snapshot(snapshot, documents)


async def _search(env: Env, query: str, snapshots: Sequence[SnapshotRef] = ALL, **options) -> DocumentMatches:
    async with env.read() as repos:
        return await repos.document_index.search(snapshots, query, **options)


async def _refs(env: Env, query: str, snapshots: Sequence[SnapshotRef] = ALL, **options) -> list[str]:
    return [hit.ref for hit in (await _search(env, query, snapshots, **options)).hits]


async def _rows(env: Env) -> list[tuple[int, str, str, str]]:
    async with env.read():
        from sqlalchemy import text

        from fireside_store.orm.session import get_current_session

        rows = await get_current_session().execute(
            text("SELECT rowid, snapshot_kind, snapshot_id, doc_key FROM snapshot_document_fts ORDER BY rowid")
        )
        return [tuple(row) for row in rows]


async def _chinese_table(env: Env) -> None:
    """A Chinese adventure and rulebook: text without spaces, with an English term inside it."""
    await _index(
        env,
        MODULE,
        doc("m1", "Counting House", f"{SILVER_NOTE}{HIDDEN}{AT}{COUNTER}{UNDER}"),
        doc("m2", SILVER_NOTE, "A folded note.", doc_type="item", aliases=("Silver Note",)),
        doc("m3", "Night Watch", f"{PERCEPTION}{DISADVANTAGE}"),
    )
    await _index(
        env,
        RULE,
        doc("r1", PERCEPTION + CHECK, f"{WHEN}{ROLL}D20", doc_type="rule"),
        doc("r2", "D20 Tests", "Roll a d20 and add the modifier.", doc_type="rule", folders=("Playing the Game",)),
        doc("r3", DISADVANTAGE, f"{PERCEPTION}{CHECK}{WHEN}{DISADVANTAGE}", doc_type="rule"),
    )


async def test_two_character_chinese_terms_match_and_rank_names_above_bodies(env):
    await _chinese_table(env)
    # The rule document named after the term comes before the documents that only mention it.
    assert await _refs(env, PERCEPTION) == [PERCEPTION + CHECK, "Night Watch", DISADVANTAGE]
    assert await _refs(env, SILVER_NOTE) == [SILVER_NOTE, "Counting House"]
    assert await _refs(env, DISADVANTAGE) == [DISADVANTAGE, "Night Watch"]


async def test_chinese_phrases_written_without_spaces_match_where_they_are_written(env):
    await _chinese_table(env)
    assert await _refs(env, f"{SILVER_NOTE}{HIDDEN}{AT}{COUNTER}") == ["Counting House"]
    assert await _refs(env, PERCEPTION + CHECK) == [PERCEPTION + CHECK, DISADVANTAGE]
    # The characters of a phrase in another order are not that phrase; the terms it is made of still are found.
    reordered = await _search(env, CHECK + PERCEPTION)
    assert reordered.partial and {hit.ref for hit in reordered.hits} == {
        PERCEPTION + CHECK,
        DISADVANTAGE,
        "Night Watch",
    }


async def test_a_single_chinese_character_finds_every_place_it_is_written(env):
    await _chinese_table(env)
    # The first character of a term, a character inside a sentence and the last character of a run.
    assert await _refs(env, COUNTER[0]) == ["Counting House"]
    assert await _refs(env, UNDER) == ["Counting House"]
    assert set(await _refs(env, SILVER_NOTE[1])) == {SILVER_NOTE, "Counting House"}


async def test_english_words_match_in_any_case_whole_or_as_the_start_of_a_word(env):
    await _chinese_table(env)
    assert await _refs(env, "D20 Tests") == ["Playing the Game/D20 Tests"]
    assert await _refs(env, "d20 test") == ["Playing the Game/D20 Tests"]
    # The Chinese rule document that says D20 in its body is found after the document named for it.
    assert await _refs(env, "d20") == ["Playing the Game/D20 Tests", PERCEPTION + CHECK]
    assert await _refs(env, "playing game") == ["Playing the Game/D20 Tests"]


async def test_an_exact_name_or_alias_ranks_first_whatever_else_matches(env):
    await _index(
        env,
        MODULE,
        doc("a", "Harbor Lantern Keeper", "lantern lantern lantern lantern"),
        doc("b", "Storm Glass", "A weather glass.", aliases=("Lantern",)),
        doc("c", "Lanterns of the Coast", "Many lanterns."),
    )
    assert (await _refs(env, "lantern"))[0] == "Storm Glass"
    assert (await _refs(env, "  LANTERN "))[0] == "Storm Glass"
    assert (await _refs(env, "Harbor Lantern Keeper"))[0] == "Harbor Lantern Keeper"


async def test_equal_matches_fall_back_to_module_then_world_then_rule(env):
    for snapshot in (RULE, WORLD, MODULE):
        await _index(env, snapshot, doc("same", "Lantern", "A brass lantern."))
    found = await _search(env, "lantern")
    assert [hit.snapshot.kind for hit in found.hits] == ["module", "world", "rule"]


async def test_search_keeps_to_the_given_snapshots_types_and_exclusions(env):
    other = SnapshotRef(kind="world", id="wsn_unbound")
    await _index(
        env,
        MODULE,
        doc("a", "Harbor Map", doc_type="item"),
        doc("b", "Harbor Master", doc_type="character"),
    )
    await _index(env, WORLD, doc("c", "Harbor", doc_type="text"), doc("d", "Harbor Seal", doc_type="item"))
    await _index(env, other, doc("e", "Harbor Vault", doc_type="item"))
    assert set(await _refs(env, "harbor")) == {"Harbor Map", "Harbor Master", "Harbor", "Harbor Seal"}
    assert set(await _refs(env, "harbor", doc_type="item")) == {"Harbor Map", "Harbor Seal"}
    assert await _refs(env, "harbor", (WORLD,), doc_type="character") == []
    assert set(await _refs(env, "harbor", exclude={(WORLD.id, "c")})) == {"Harbor Map", "Harbor Master", "Harbor Seal"}
    assert await _refs(env, "harbor", (other,)) == ["Harbor Vault"]
    assert await _refs(env, "harbor", ()) == []


async def test_some_of_the_words_match_only_when_nothing_has_all_of_them(env):
    await _index(env, MODULE, doc("a", "Harbor", "Fog and gulls."), doc("b", "Dragon", "Scales and smoke."))
    whole = await _search(env, "harbor fog")
    assert [hit.ref for hit in whole.hits] == ["Harbor"] and not whole.partial
    some = await _search(env, "harbor dragon")
    assert {hit.ref for hit in some.hits} == {"Harbor", "Dragon"} and some.partial
    nothing = await _search(env, "kraken")
    assert nothing.hits == () and not nothing.partial and not nothing.more
    assert (await _search(env, " ?! ")).hits == ()


async def test_a_limit_cuts_the_results_and_says_that_more_matched(env):
    await _index(env, MODULE, *(doc(f"d{n}", f"Lantern {n}") for n in range(5)))
    await _index(env, WORLD, *(doc(f"w{n}", f"Lantern {n}") for n in range(5)))
    cut = await _search(env, "lantern", limit=3)
    assert len(cut.hits) == 3 and cut.more
    whole = await _search(env, "lantern", limit=10)
    assert len(whole.hits) == 10 and not whole.more
    # Excluded documents do not use up the limit.
    hidden = {(WORLD.id, f"w{n}") for n in range(5)}
    kept = await _search(env, "lantern", limit=5, exclude=hidden)
    assert [hit.snapshot.kind for hit in kept.hits] == ["module"] * 5 and not kept.more


async def test_a_snapshot_is_indexed_once_and_leaves_as_a_whole(env):
    await _index(env, MODULE, doc("a", "Harbor"), doc("b", "Dragon"))
    await _index(env, WORLD, doc("c", "Harbor"))
    before = await _rows(env)
    # Indexing a snapshot again writes nothing, even with other documents: a stored snapshot never changes.
    await _index(env, MODULE, doc("a", "Harbor"), doc("b", "Dragon"))
    await _index(env, MODULE, doc("z", "Kraken"))
    assert await _rows(env) == before
    assert await _refs(env, "kraken") == []
    async with env.write() as repos:
        await repos.document_index.delete_snapshot(MODULE)
    assert [(kind, sid, key) for _, kind, sid, key in await _rows(env)] == [("world", WORLD.id, "c")]
    assert await _refs(env, "harbor") == ["Harbor"]
