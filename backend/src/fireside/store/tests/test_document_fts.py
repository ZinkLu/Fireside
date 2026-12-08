"""How snapshot text is tokenized for the index, and how a query becomes a match expression."""

from __future__ import annotations

import unicodedata

from fireside.models.document_index import IndexDocument, SnapshotRef
from fireside.store.document_fts import fts_rows, fts_text, match_expressions
from tests.support.cjk import AT, CHECK, PERCEPTION, SILVER_NOTE


def test_a_cjk_run_becomes_its_overlapping_two_grams_closed_by_its_last_character():
    run = PERCEPTION + CHECK
    assert fts_text(run).split() == [run[0:2], run[1:3], run[2:4], run[3]]
    assert fts_text(run[0]).split() == [run[0]]


def test_words_of_other_scripts_stay_as_written_around_cjk_runs():
    assert fts_text(f"D20 Tests{CHECK}DC 15").split() == ["D20", "Tests", CHECK, CHECK[1], "DC", "15"]
    # Punctuation ends a run, so no 2-gram spans it.
    assert fts_text(f"{PERCEPTION}, {CHECK}").split() == [PERCEPTION, PERCEPTION[1], ",", CHECK, CHECK[1]]


def test_width_and_compatibility_forms_are_folded_before_tokenizing():
    wide = unicodedata.normalize("NFKC", "D20")
    assert fts_text("".join(chr(ord(c) + 0xFEE0) for c in "D20")) == wide == "D20"
    assert match_expressions("".join(chr(ord(c) + 0xFEE0) for c in "D20")) == ('"D20" *',)


def test_a_query_asks_for_every_word_first_and_for_any_of_them_second():
    assert match_expressions("D20 Tests") == ('"D20" * AND "Tests" *', '"D20" * OR "Tests" *')
    # Words of three letters or more also match the words they begin; shorter words and numbers match whole.
    assert match_expressions("AC 15 of") == ('"AC" AND "15" AND "of"', '"AC" OR "15" OR "of"')
    assert match_expressions("tavern") == ('"tavern" *',)


def test_a_cjk_run_is_matched_as_a_phrase_of_its_two_grams_and_one_character_by_prefix():
    run = PERCEPTION + CHECK
    grams = [run[0:2], run[1:3], run[2:4]]
    assert match_expressions(run) == ('"' + " ".join(grams) + '"', " OR ".join(f'"{gram}"' for gram in grams))
    assert match_expressions(PERCEPTION) == (f'"{PERCEPTION}"',)
    assert match_expressions(AT) == (f'"{AT}" *',)
    mixed = match_expressions(f"{SILVER_NOTE}ledger")
    assert mixed == (f'"{SILVER_NOTE}" AND "ledger" *', f'"{SILVER_NOTE}" OR "ledger" *')


def test_punctuation_and_query_syntax_never_reach_the_match_expression():
    assert match_expressions('"; DROP TABLE x -- NEAR(a b) *') == (
        '"DROP" * AND "TABLE" * AND "x" AND "NEAR" * AND "a" AND "b"',
        '"DROP" * OR "TABLE" * OR "x" OR "NEAR" * OR "a" OR "b"',
    )
    assert match_expressions("  ?!  ") == ()
    # A long query is matched by its first words only.
    assert len(match_expressions(" ".join(f"word{n}" for n in range(40)))[0].split(" AND ")) == 12


def test_a_row_holds_names_and_text_tokenized_and_asset_references_never():
    document = IndexDocument(
        key="ent_1",
        ref=f"Places/{SILVER_NOTE}",
        doc_type="item",
        name=SILVER_NOTE,
        aliases=("Silver Note",),
        folders=("Places",),
        text=f"{AT}{SILVER_NOTE}",
    )
    (row,) = fts_rows(SnapshotRef(kind="module", id="mvr_1"), [document])
    assert (row["snapshot_kind"], row["snapshot_id"], row["doc_key"], row["doc_type"], row["ref"]) == (
        "module",
        "mvr_1",
        "ent_1",
        "item",
        f"Places/{SILVER_NOTE}",
    )
    assert row["name_tokens"].split() == [SILVER_NOTE, SILVER_NOTE[1], "/", "Silver", "Note", "/", "Places"]
    assert row["body_tokens"].split() == [AT + SILVER_NOTE[0], SILVER_NOTE, SILVER_NOTE[1]]
    # Names are also kept whole and normalized, so a query that is exactly one of them ranks first.
    assert row["name_keys"].split("\x1f") == ["", SILVER_NOTE, "silvernote", f"places/{SILVER_NOTE}", ""]
