"""Deterministic tool calls, drafts and citations from the offline authoring model."""

import json

from fireside.models.authoring import AuthoringAnswer, Citation
from fireside.authoring.service.prompts import ENTRY_PROMPT
from fireside.authoring.offline import install, respond
from fireside.models.llm import Message, Purpose
from fireside.llm.testing import TestProviderControl

NO_MATCHES = '[find_documents] {"total":0,"next_offset":null,"items":[]}'


def _brief(*, kind: str = "world", mode: str = "edit", **fields: object) -> Message:
    workspace = {"id": "mod_1" if kind == "module" else "wld_1", "kind": kind, "name": "Northlands", "description": ""}
    return Message(role="user", content=json.dumps({"mode": mode, "workspace": workspace, **fields}))


def _searched(query: str) -> list[Message]:
    return [
        Message(role="assistant", content=f"[call find_documents] {json.dumps({'query': query})}"),
        Message(role="user", content=NO_MATCHES),
    ]


def test_new_character_has_a_deterministic_draft():
    messages = [
        Message(role="system", content="System"),
        Message(role="user", content="A previous plain-text message."),
        _brief(prompt=ENTRY_PROMPT),
    ]
    assert respond(messages, 3) == respond(messages, 3)
    search = json.loads(respond(messages, 3))
    assert search["tool_name"] == "find_documents"
    name = search["arguments"]["query"]
    created = json.loads(respond([*messages, *_searched(name)], 3))
    arguments = created["arguments"]
    assert created["tool_name"] == "create_document" and arguments["doc_type"] == "character"
    assert arguments["name"] == name and name in arguments["content"] and "missing clue" in arguments["content"]


def test_ask_searches_the_workspace_and_cites_what_it_found():
    web = Citation(kind="web", id="web_1", label="Harbor records", excerpt="Tides.", url="https://example.com/a")
    messages = [_brief(mode="ask", prompt="What is here?", web_results=[web.model_dump(mode="json")])]
    assert json.loads(respond(messages, 3)) == {"tool_name": "search_text", "arguments": {"query": "What is here?"}}
    found = {"items": [{"id": "ent_1", "name": "Lighthouse", "snippets": [{"text": "By the sea."}]}]}
    messages.append(Message(role="user", content="[search_text] " + json.dumps(found)))
    answer = AuthoringAnswer.model_validate_json(respond(messages, 3))
    assert "Lighthouse" in answer.answer and answer.citation_ids == ("wld_1", "web_1", "ent_1")


def test_module_target_drafts_the_opening():
    messages = [_brief(kind="module", prompt="Opening scene")]
    assert json.loads(respond(messages, 3)) == {"tool_name": "find_documents", "arguments": {"query": "First Meeting"}}
    created = json.loads(respond([*messages, *_searched("First Meeting")], 3))
    arguments = created["arguments"]
    assert created["tool_name"] == "create_document" and arguments["doc_type"] == "text"
    assert arguments["name"] == "First Meeting" and arguments["content"]


def test_without_a_brief_the_responder_answers_and_calls_no_tool():
    answer = AuthoringAnswer.model_validate_json(respond([Message(role="user", content="Hello")], 3))
    assert answer.answer.startswith("No authoring request found.") and not answer.citation_ids


def test_install_registers_both_authoring_purposes():
    install()
    assert TestProviderControl.responder(Purpose.authoring_chat) is respond
    assert TestProviderControl.responder(Purpose.authoring_generate) is respond
    TestProviderControl.reset()
    assert TestProviderControl.responder(Purpose.authoring_generate) is respond


def test_progressive_offline_responder_drives_write_tools_and_returns_answer_only():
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
