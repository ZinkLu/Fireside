"""演员回合的实时草稿（07-rehearsal.md §4.3）：引擎的累计输出 → 台词与动作，内容变了才回调。"""

from fireside_agents.contracts import TurnDraft
from fireside_agents.roles import turn_draft_projector


def _feed(*chunks: str) -> list[TurnDraft]:
    seen: list[TurnDraft] = []
    project = turn_draft_projector(seen.append)
    text = ""
    for chunk in chunks:
        text += chunk
        project(text)
    return seen


def test_speech_and_action_grow_as_the_model_writes():
    seen = _feed('{"spe', 'ech": "你先', "说吧", '。", "act', 'ion": "推过', '铜币"', ', "structured": {"subj')
    assert [(d.speech, d.action) for d in seen] == [
        ("你先", ""),
        ("你先说吧", ""),
        ("你先说吧。", ""),
        ("你先说吧。", "推过"),
        ("你先说吧。", "推过铜币"),
    ]


def test_unicode_escapes_split_mid_character_are_held_back():
    seen = _feed('{"speech": "\\u4f60', "\\u59", "7d")
    assert [d.speech for d in seen] == ["你", "你好"]


def test_fenced_json_and_chatter():
    assert _feed("好的，我来演这一回合。") == []
    assert [d.speech for d in _feed('```json\n{"speech": "雨停了')] == ["雨停了"]


def test_other_tools_arguments_never_become_a_draft():
    assert _feed('{"about": "眼前这个人"}') == []
    assert _feed('{"speech": null, "action": null}') == []


def test_a_retry_restarts_from_the_new_response():
    seen: list[TurnDraft] = []
    project = turn_draft_projector(seen.append)
    project('{"speech": "第一版台词"')
    project('{"speech": "第二')
    assert [d.speech for d in seen] == ["第一版台词", "第二"]
