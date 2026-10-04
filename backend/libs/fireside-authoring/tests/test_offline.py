"""离线 test 模型的创作应答：读真实上下文、输出可校验的提案，关系谓词只从请求给的谓词表里挑。"""

from fireside_authoring import AuthoringOutput, Citation, GenerationRequest
from fireside_authoring.application.prompts import ENTRY_PROMPT, FRAMEWORK_PROMPT
from fireside_authoring.offline import install, respond
from fireside_llm import Message, Purpose
from fireside_llm.testing import TestProviderControl


def _messages(**request) -> list[Message]:
    body = GenerationRequest(world_id="wld_1", world_name="北境", **request).model_dump_json()
    return [
        Message(role="system", content="系统"),
        Message(role="user", content="历史里的纯文本"),
        Message(role="user", content=body),
    ]


def test_framework_uses_only_offered_predicates():
    world = Citation(kind="world", id="wld_1", label="北境", excerpt="冬季漫长。")
    out = AuthoringOutput.model_validate_json(
        respond(_messages(mode="edit", prompt=FRAMEWORK_PROMPT, sources=(world,), predicates=("allied_with",)), 7)
    )
    actions = [op.action for op in out.operations]
    assert actions.count("update_world") == 1 and actions.count("create_entity") == 2
    relation = next(op for op in out.operations if op.subject)
    assert relation.predicate == "allied_with"
    without = AuthoringOutput.model_validate_json(respond(_messages(mode="edit", prompt=FRAMEWORK_PROMPT), 7))
    assert not any(op.subject for op in without.operations)  # 没有可用谓词就不写关系三元组


def test_entry_and_ask_are_deterministic():
    edit = _messages(mode="edit", prompt=ENTRY_PROMPT, kind="character")
    assert respond(edit, 3) == respond(edit, 3)
    entry = AuthoringOutput.model_validate_json(respond(edit, 3))
    assert entry.operations[0].action == "create_entity" and entry.operations[0].profile is not None
    ask = AuthoringOutput.model_validate_json(respond(_messages(mode="ask", prompt="有什么？"), 3))
    assert ask.operations == () and "还没有词条" in ask.answer


def test_install_registers_both_authoring_purposes():
    install()
    assert TestProviderControl.responder(Purpose.authoring_chat) is respond
    assert TestProviderControl.responder(Purpose.authoring_generate) is respond
    TestProviderControl.reset()  # 复位不清除装好的应答器
    assert TestProviderControl.responder(Purpose.authoring_generate) is respond
