"""Observed actor protocol spill: reject before persistence, preserve literal story text."""

import pytest
from fireside_agents.outputs import TurnOutput
from pydantic import ValidationError


SPILL = '</speech>\n<parameter name="action">'


@pytest.mark.parametrize("action", [None, "", " \n"])
@pytest.mark.parametrize(
    "marker", [SPILL, "</speech><parameter name='action'>", '</speech>\n<parameter  name = "action" >']
)
def test_rejects_action_spilled_into_speech(marker, action):
    with pytest.raises(ValidationError, match="把角色台词写入 speech、动作写入 action"):
        TurnOutput(speech=f"钥匙在桌上。{marker}他把手收回袖中。", action=action)


def test_rejects_spill_with_omitted_action():
    # The actual supplier response omitted action instead of sending explicit null.
    with pytest.raises(ValidationError, match="action 参数协议标记"):
        TurnOutput.model_validate({"speech": f"钥匙在桌上。{SPILL}他把手收回袖中。"})


@pytest.mark.parametrize(
    "speech,action",
    [
        (None, None),
        ("", None),
        (None, "他把钥匙放在桌上。"),
        ("钥匙在桌上。", "他把手收回袖中。"),
        ('纸上写着 <div class="note">开门</div>。', None),
        ('符文是 <spell name="open">门</spell>。', None),
        (f"他读道：{SPILL}开门</parameter>", None),
        (f"没有闭合标签也要照录：{SPILL}", None),
        (f"{SPILL} \n", None),
        (f"{SPILL}开门", "他念出了纸上的符号。"),
        ("卷宗抬头写着[来源请求]，请按原样读出来。", None),
        ("（推开门）就是这里。", None),
        ('单独的标签 <parameter name="action"> 是线索。', None),
        ("单独的标签 </speech> 是线索。", None),
    ],
)
def test_preserves_story_text_outside_the_confirmed_spill_pattern(speech, action):
    output = TurnOutput(speech=speech, action=action)
    assert output.speech == speech
    assert output.action == action


@pytest.mark.parametrize(
    "opening,closing",
    [
        ("`", "`"),
        ("``", "``"),
        ("```xml\n", "\n```"),
        ("```xml\n", "\n````"),
        ("````xml\n", "\n````"),
        ("~~~xml\n", "\n~~~"),
        ("~~~xml\n", "\n~~~~"),
        ("~~~~xml\n", "\n~~~~"),
        ("“", "”"),
        ("「", "」"),
        ("『", "』"),
        ("‘", "’"),
        ("'", "'"),
    ],
)
def test_preserves_explicit_literal_marker(opening, closing):
    speech = f"纸上写着{opening}{SPILL}开门{closing}，他照字读了。"
    assert TurnOutput(speech=speech).speech == speech


def test_preserves_double_quoted_literal_with_single_quoted_attribute():
    speech = """纸上写着 "</speech>\n<parameter name='action'>开门"，他照字读了。"""
    assert TurnOutput(speech=speech).speech == speech


def test_preserves_nested_backticks_inside_longer_fence():
    speech = f"```xml\n`示例` {SPILL}开门\n```"
    assert TurnOutput(speech=speech).speech == speech


@pytest.mark.parametrize("opening,closing", [("`", "`"), ("“", "”"), ("『", "』")])
def test_apostrophe_in_prose_does_not_hide_later_literal(opening, closing):
    speech = f"It's {opening}</speech><parameter name='action'>open{closing}."
    assert TurnOutput(speech=speech).speech == speech


def test_quoted_literal_does_not_hide_later_unquoted_spill():
    speech = f"纸上写着`{SPILL}`。钥匙在桌上。{SPILL}他把手收回袖中。"
    with pytest.raises(ValidationError, match="action 参数协议标记"):
        TurnOutput(speech=speech)
