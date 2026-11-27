"""Deterministic drafts and citations from the offline authoring model."""

from fireside_models.authoring import AuthoringOutput, Citation, GenerationRequest
from fireside.authoring.service.prompts import ENTRY_PROMPT
from fireside_models.authoring import AuthoringTarget
from fireside.authoring.offline import install, respond
from fireside_models.llm import Message, Purpose
from fireside.llm.testing import TestProviderControl


def _messages(*, module_id=None, entity_id=None, **request) -> list[Message]:
    target = AuthoringTarget(
        world_id="wld_1", module_id=module_id, name="Northlands", revision="r", entity_id=entity_id
    )
    body = GenerationRequest(target=target, **request).model_dump_json()
    return [
        Message(role="system", content="System"),
        Message(role="user", content="A previous plain-text message."),
        Message(role="user", content=body),
    ]


def test_new_character_has_a_deterministic_draft():
    edit = _messages(mode="edit", prompt=ENTRY_PROMPT)
    assert respond(edit, 3) == respond(edit, 3)
    entry = AuthoringOutput.model_validate_json(respond(edit, 3))
    created = entry.operations[0]
    assert created.action == "create_entity" and created.doc_type == "character"
    assert created.name in created.body_markdown
    assert "missing clue" in created.body_markdown


def test_ask_lists_sources_and_proposes_nothing():
    world = Citation(kind="entity", id="ent_1", label="Lighthouse", excerpt="By the sea.")
    ask = AuthoringOutput.model_validate_json(
        respond(_messages(mode="ask", prompt="What is here?", sources=(world,)), 3)
    )
    assert ask.operations == () and "Lighthouse" in ask.answer and ask.citation_ids == ("ent_1",)


def test_target_entity_keeps_its_body():
    prose = "    Indented code\n\nThe original text refers to [[Harbor]]."
    source = Citation(kind="entity", id="ent_1", label="Lighthouse", excerpt="Type: text\nBody:\n" + prose)
    out = AuthoringOutput.model_validate_json(
        respond(_messages(mode="edit", prompt="Expand this.", entity_id="ent_1", sources=(source,)), 3)
    )
    assert out.operations[0].action == "update_entity" and out.operations[0].body_markdown.startswith(prose)


def test_module_target_drafts_the_opening():
    out = AuthoringOutput.model_validate_json(
        respond(_messages(mode="edit", prompt="Opening scene", module_id="mod_1"), 3)
    )
    assert out.operations[0].action == "create_entity" and out.operations[0].doc_type == "text"
    assert out.operations[0].name == "First Meeting" and out.operations[0].body_markdown


def test_install_registers_both_authoring_purposes():
    install()
    assert TestProviderControl.responder(Purpose.authoring_chat) is respond
    assert TestProviderControl.responder(Purpose.authoring_generate) is respond
    TestProviderControl.reset()
    assert TestProviderControl.responder(Purpose.authoring_generate) is respond


def test_progressive_offline_responder_drives_write_tools_and_returns_answer_only():
    import json
    from fireside_models.authoring import AuthoringAnswer

    brief = json.dumps(
        {
            "mode": "edit",
            "prompt": "Expand this.",
            "workspace": {"id": "wld_1", "kind": "world", "name": "North", "description": "Cold port."},
            "target": {"id": "ent_1", "name": "Sage", "body_chars": 20},
        }
    )
    msgs = [Message(role="user", content=brief)]
    step1 = json.loads(respond(msgs, 1))
    assert step1 == {"tool_name": "read_document", "arguments": {"doc": "ent_1"}}

    msgs.append(Message(role="user", content="[read_document] {}\n1\tOriginal line.\nEnd of document"))
    step2 = json.loads(respond(msgs, 1))
    assert step2["tool_name"] == "insert_text" and step2["arguments"]["position"] == "end"

    msgs.append(Message(role="user", content="[insert_text] Staged insertion"))
    step3 = json.loads(respond(msgs, 1))
    assert step3["tool_name"] == "edit_document" and step3["arguments"]["doc"] == "ent_1"

    msgs.append(Message(role="user", content="[edit_document] Staged edit"))
    final = AuthoringAnswer.model_validate_json(respond(msgs, 1))
    assert "Sage" in final.answer and "ent_1" in final.citation_ids


def test_progressive_offline_responder_creates_document_via_tool_call():
    import json
    from fireside_models.authoring import AuthoringAnswer

    brief = json.dumps(
        {
            "mode": "edit",
            "prompt": "Create a character.",
            "workspace": {"id": "wld_1", "kind": "world", "name": "North", "description": "Cold port."},
        }
    )
    msgs = [Message(role="user", content=brief)]
    step1 = json.loads(respond(msgs, 1))
    assert step1["tool_name"] == "find_documents"
    chosen = step1["arguments"]["query"]

    msgs.append(Message(role="assistant", content=f"[call find_documents] {json.dumps({'query': chosen})}"))
    msgs.append(Message(role="user", content='[find_documents] {"total":0,"next_offset":null,"items":[]}'))
    step2 = json.loads(respond(msgs, 1))
    assert step2["tool_name"] == "create_document" and step2["arguments"]["name"] == chosen

    msgs.append(Message(role="assistant", content=f"[call create_document] {json.dumps({'name': chosen})}"))
    msgs.append(Message(role="user", content=f'[create_document] Staged new document "{chosen}" (id=new:1)'))
    final = AuthoringAnswer.model_validate_json(respond(msgs, 1))
    assert chosen in final.answer
