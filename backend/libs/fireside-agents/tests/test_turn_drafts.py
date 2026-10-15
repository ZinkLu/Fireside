"""模型边写边显示的草稿（D-070）：引擎 / 网关的累计输出 → 已经写出的文字，内容变了才回调。"""

from fireside_agents.contracts import TurnDraft
from fireside_agents.drafts import TurnDrafter, text_projector


def _feed(*chunks: str) -> list[TurnDraft]:
    seen: list[TurnDraft] = []
    drafter = TurnDrafter(seen.append)
    text = ""
    for chunk in chunks:
        text += chunk
        drafter.output(text)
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
    drafter = TurnDrafter(seen.append)
    drafter.output('{"speech": "第一版台词"')
    drafter.output('{"speech": "第二')
    assert [d.speech for d in seen] == ["第一版台词", "第二"]


def test_thoughts_stream_before_the_line_and_stay_in_the_draft():
    seen: list[TurnDraft] = []
    drafter = TurnDrafter(seen.append)
    drafter.thought('{"text": "他')
    drafter.thought('{"text": "他在撒谎"}')
    drafter.thought_done("他在撒谎")
    drafter.thought('{"text": "先稳住')
    drafter.output('{"speech": "好')
    assert [(d.inner, d.speech) for d in seen] == [
        (("他",), ""),
        (("他在撒谎",), ""),
        (("他在撒谎", "先稳住"), ""),
        (("他在撒谎", "先稳住"), "好"),
    ]


def test_single_field_outputs_project_their_own_field():
    texts: list[str] = []
    project = text_projector(texts.append, field="instruction")
    for raw in ('{"instr', '{"instruction": "先看清', '{"instruction": "先看清退路"}'):
        project(raw)
    narration: list[str] = []
    text_projector(narration.append)('{"text": "雾从港口漫上来')
    assert texts == ["先看清", "先看清退路"] and narration == ["雾从港口漫上来"]
