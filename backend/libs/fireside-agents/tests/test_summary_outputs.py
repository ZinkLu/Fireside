"""总结字段名占位校验的行为边界；不改写真正的引用或普通括号内容。"""

from copy import deepcopy

import pytest
from fireside_agents.outputs import SummaryOut
from pydantic import ValidationError

PLACEHOLDER = {"statement": "（candidates）", "gate1_reason": "（gate1_reason）"}
VALID = {"statement": "地下储藏室的铜门已经锁闭。", "gate1_reason": "影响之后进入储藏室的行动。"}


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"deviations": []},
        {"deviations": [{"text": "角色提前关闭铜门，阻断了原计划的进入路线。"}]},
        {"deviations": [{"text": "（报告偏离，不复述剧情）"}]},
    ],
    ids=["omitted-deviations", "empty-deviations", "ordinary-deviation", "placeholder-deviation"],
)
def test_summary_rejects_paired_field_placeholders_independently_of_deviation(extra):
    with pytest.raises(ValidationError):
        SummaryOut.model_validate({"candidates": [PLACEHOLDER], **extra})


@pytest.mark.parametrize(
    ("statement", "reason"),
    [
        (" （candidates） ", "（gate1_reason）"),
        ("（candidates）", "\n（gate1_reason）\t"),
        ("\t（candidates）\n", " \n（gate1_reason）\t "),
    ],
    ids=["statement-padding", "reason-padding", "both-padding"],
)
def test_summary_compares_padded_placeholders_without_mutating_the_input(statement, reason):
    data = {"candidates": [{"statement": statement, "gate1_reason": reason}]}
    before = deepcopy(data)
    with pytest.raises(ValidationError):
        SummaryOut.model_validate(data)
    assert data == before


@pytest.mark.parametrize("data", [{}, {"candidates": []}], ids=["omitted", "empty"])
def test_summary_allows_no_candidates(data):
    assert SummaryOut.model_validate(data).candidates == []


@pytest.mark.parametrize(
    ("statement", "reason"),
    [
        ("“（candidates）”", "（gate1_reason）"),
        ("（candidates）", "“（gate1_reason）”"),
        ("「（candidates）」", "『（gate1_reason）』"),
        ('"（candidates）"', '"（gate1_reason）"'),
        ("`（candidates）`", "（gate1_reason）"),
        ("（candidates）", "`（gate1_reason）`"),
        ("```text\n（candidates）\n```", "（gate1_reason）"),
        ("（candidates）", "```text\n（gate1_reason）\n```"),
        ("纸条写着（candidates）。", "（gate1_reason）"),
        ("（candidates）是纸条上的接头暗号。", "（gate1_reason）"),
        ("（candidates）", "请按暗号（gate1_reason）接头。"),
        ("（candidates）", "（gate1_reason）是下一次通信使用的代号。"),
        ("  （铜门已经锁闭）  ", "\n（影响后续进出）\t"),
        ("（candidates）", "这个标记是接头暗号，会影响未来通信。"),
        ("角色把接头暗号写在纸条上。", "（gate1_reason）"),
    ],
    ids=[
        "quoted-statement",
        "quoted-reason",
        "corner-quotes",
        "ascii-quotes",
        "code-statement",
        "code-reason",
        "fenced-statement",
        "fenced-reason",
        "statement-prefix",
        "statement-suffix",
        "reason-prefix",
        "reason-suffix",
        "ordinary-parentheses-with-padding",
        "statement-alone",
        "reason-alone",
    ],
)
def test_summary_preserves_quotes_code_prose_parentheses_and_unpaired_fields(statement, reason):
    data = {"candidates": [{"statement": statement, "gate1_reason": reason}]}
    before = deepcopy(data)
    output = SummaryOut.model_validate(data)
    assert data == before
    assert output.candidates[0].statement == statement
    assert output.candidates[0].gate1_reason == reason


def test_summary_does_not_pair_placeholder_fields_from_different_candidates():
    data = {
        "candidates": [
            {"statement": "（candidates）", "gate1_reason": "这个标记是接头暗号。"},
            {"statement": "角色把接头暗号写在纸条上。", "gate1_reason": "（gate1_reason）"},
        ]
    }
    output = SummaryOut.model_validate(data)
    assert [(item.statement, item.gate1_reason) for item in output.candidates] == [
        (item["statement"], item["gate1_reason"]) for item in data["candidates"]
    ]


@pytest.mark.parametrize("candidates", [[PLACEHOLDER, VALID], [VALID, PLACEHOLDER]], ids=["first", "last"])
def test_summary_rejects_a_mixed_result_without_silently_dropping_any_candidate(candidates):
    data = {"candidates": deepcopy(candidates)}
    before = deepcopy(data)
    with pytest.raises(ValidationError):
        SummaryOut.model_validate(data)
    assert data == before
