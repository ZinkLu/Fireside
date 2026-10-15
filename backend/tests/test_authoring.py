"""创作助手 HTTP 集成：先提案后写入、世界边界、权限与并发编辑保护。"""

import pytest
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import ValidationError
from fireside_agents.loop import LoopResult
from fireside_agents.loops.pydantic_ai import PydanticAiLoop
from fireside_llm import Message
from fireside_llm.testing import TestProviderControl

API = "/api/v1"


def world(client, name="北境"):
    response = client.post(f"{API}/worlds", json={"name": name, "description": "冬季漫长的港口世界。"})
    assert response.status_code == 201, response.text
    return response.json()


def entity(client, world_id, name="灯塔", **extra):
    response = client.post(f"{API}/worlds/{world_id}/entities", json={"kind": "place", "name": name, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def fact(client, world_id, statement, **extra):
    response = client.post(f"{API}/worlds/{world_id}/facts", json={"statement": statement, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def generate(client, world_id, **body):
    response = client.post(f"{API}/worlds/{world_id}/authoring/generate", json=body)
    assert response.status_code in (200, 201), response.text
    return response.json()


def session(client, world_id):
    response = client.post(f"{API}/worlds/{world_id}/authoring/sessions", json={"title": "港口创作"})
    assert response.status_code in (200, 201), response.text
    return response.json()


def apply(client, proposal_id, body=None):
    return client.post(f"{API}/authoring/proposals/{proposal_id}/apply", json=body or {})


def entities(client, world_id):
    return client.get(f"{API}/worlds/{world_id}/entities").json()


@pytest.fixture(autouse=True)
def reset_test_model():
    TestProviderControl.reset()
    yield
    TestProviderControl.reset()


@pytest.fixture()
def scripted(client, monkeypatch):
    state = {"answer": "请审阅拟议的修改。", "operations": [], "citation_ids": [], "calls": []}

    async def run(self, request, capture):
        assert not write_transaction.get(), "AI 调用不能持有 SQLite 写锁"
        messages = [Message(role="system", content=request.instructions), Message(role="user", content=request.prompt)]
        state["calls"].append({"purpose": request.purpose, "messages": messages, "ctx": request.ctx})
        payload = {key: state[key] for key in ("answer", "operations", "citation_ids")}
        return LoopResult(
            output=request.output_type.model_validate(payload), requests=1, usage=None, messages_json=None
        )

    monkeypatch.setattr(PydanticAiLoop, "run", run)
    return state


def test_real_test_provider_generates_reviewable_entry_and_apply_is_idempotent(client):
    w = world(client)
    proposal = generate(client, w["id"], prompt="创建一座灯塔", kind="place")
    assert proposal["status"] == "pending" and proposal["operations"]
    assert entities(client, w["id"]) == []
    response = apply(client, proposal["id"])
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "applied"
    after = entities(client, w["id"])
    assert after
    repeated = apply(client, proposal["id"])
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["status"] == "applied"
    assert entities(client, w["id"]) == after


def test_chat_persists_history_and_proposal_without_mutating_world(client, scripted):
    w = world(client)
    s = session(client, w["id"])
    scripted["operations"] = [{"action": "create_entity", "kind": "place", "name": "雾塔", "summary": "港湾的灯塔。"}]
    response = client.post(
        f"{API}/authoring/sessions/{s['id']}/messages", json={"content": "给港口添加一座灯塔", "mode": "edit"}
    )
    assert response.status_code in (200, 201), response.text
    proposal = response.json()["proposal"]
    assert proposal["status"] == "pending"
    assert entities(client, w["id"]) == []
    history = client.get(f"{API}/authoring/sessions/{s['id']}").json()
    assert [message["role"] for message in history["messages"]] == ["user", "assistant"]
    assert history["messages"][0]["content"] == "给港口添加一座灯塔"
    assert history["messages"][1]["proposal_id"] == proposal["id"]
    assert any(p["id"] == proposal["id"] for p in history["proposals"])
    assert scripted["calls"][0]["ctx"].world_id == w["id"]


def test_ask_mode_never_proposes_or_applies_model_mutations(client, scripted):
    w = world(client)
    s = session(client, w["id"])
    scripted["operations"] = [{"action": "create_entity", "kind": "place", "name": "不该建立的灯塔"}]
    response = client.post(
        f"{API}/authoring/sessions/{s['id']}/messages", json={"content": "世界里有什么？", "mode": "ask"}
    )
    assert response.status_code in (200, 201), response.text
    assert response.json()["proposal"] is None
    assert entities(client, w["id"]) == []


def test_rejected_proposal_cannot_be_applied(client, scripted):
    w = world(client)
    scripted["operations"] = [{"action": "create_entity", "kind": "place", "name": "未采用的塔"}]
    proposal = generate(client, w["id"], prompt="添加塔")
    rejected = client.post(f"{API}/authoring/proposals/{proposal['id']}/reject")
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    assert apply(client, proposal["id"]).status_code == 409
    assert entities(client, w["id"]) == []


def test_partial_apply_only_writes_selected_operations(client, scripted):
    w = world(client)
    scripted["operations"] = [
        {"action": "create_entity", "kind": "place", "name": "雾塔"},
        {"action": "create_entity", "kind": "place", "name": "旧桥"},
    ]
    proposal = generate(client, w["id"], prompt="补全地点")
    response = apply(client, proposal["id"], {"operation_indexes": [1]})
    assert response.status_code == 200, response.text
    assert response.json()["applied_operation_indexes"] == [1]
    assert [e["name"] for e in entities(client, w["id"])] == ["旧桥"]


@pytest.mark.parametrize("indexes", [[], [-1], [20]])
def test_invalid_selection_never_mutates_world(client, scripted, indexes):
    w = world(client)
    scripted["operations"] = [{"action": "create_entity", "kind": "place", "name": "灯塔"}]
    proposal = generate(client, w["id"], prompt="补全地点")
    response = apply(client, proposal["id"], {"operation_indexes": indexes})
    assert response.status_code in (400, 422), response.text
    assert entities(client, w["id"]) == []


def test_stale_proposal_does_not_overwrite_intervening_manual_edit(client, scripted):
    w = world(client)
    e = entity(client, w["id"], summary="旧的描述")
    scripted["operations"] = [{"action": "update_entity", "entity_id": e["id"], "summary": "AI 描述"}]
    proposal = generate(client, w["id"], prompt="完善灯塔", entity_id=e["id"])
    changed = client.patch(f"{API}/entities/{e['id']}", json={"summary": "作者刚写的描述"})
    assert changed.status_code == 200
    response = apply(client, proposal["id"])
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "E_AUTHORING_CONFLICT"
    assert client.get(f"{API}/entities/{e['id']}").json()["summary"] == "作者刚写的描述"


@pytest.mark.parametrize("target_kind", ["entity", "fact"])
def test_model_cannot_modify_another_world(client, scripted, target_kind):
    w = world(client)
    other = world(client, "南境")
    if target_kind == "entity":
        foreign = entity(client, other["id"])
        operation = {"action": "update_entity", "entity_id": foreign["id"], "summary": "跨世界修改"}
    else:
        foreign = fact(client, other["id"], "南境不会降雪。")
        operation = {"action": "revise_fact", "fact_id": foreign["id"], "statement": "跨世界修改"}
    scripted["operations"] = [operation]
    response = client.post(f"{API}/worlds/{w['id']}/authoring/generate", json={"prompt": "完善世界"})
    assert response.status_code in (400, 404), response.text
    assert entities(client, w["id"]) == []
    if target_kind == "entity":
        assert client.get(f"{API}/entities/{foreign['id']}").json()["summary"] == foreign["summary"]
    else:
        assert client.get(f"{API}/facts/{foreign['id']}").json()["statement"] == foreign["statement"]


def test_foreign_selected_entity_is_rejected_before_model_call(client, scripted):
    w = world(client)
    foreign = entity(client, world(client, "南境")["id"])
    response = client.post(
        f"{API}/worlds/{w['id']}/authoring/generate", json={"prompt": "完善", "entity_id": foreign["id"]}
    )
    assert response.status_code in (400, 404), response.text
    assert scripted["calls"] == []


def test_failed_apply_rolls_back_earlier_operations(client, scripted, monkeypatch):
    from fireside_world.application import EntityService

    w = world(client)
    scripted["operations"] = [
        {"action": "create_entity", "kind": "place", "name": "雾塔"},
        {"action": "create_entity", "kind": "place", "name": "旧桥"},
    ]
    proposal = generate(client, w["id"], prompt="补全地点")
    original = EntityService.create_entity

    async def fail_second(self, world_id, **kwargs):
        if kwargs["name"] == "旧桥":
            raise ValidationError("模拟第二条写入失败")
        return await original(self, world_id, **kwargs)

    monkeypatch.setattr(EntityService, "create_entity", fail_second)
    response = apply(client, proposal["id"])
    assert response.status_code == 400, response.text
    assert entities(client, w["id"]) == []
    monkeypatch.setattr(EntityService, "create_entity", original)
    retried = apply(client, proposal["id"])
    assert retried.status_code == 200, retried.text
    assert {e["name"] for e in entities(client, w["id"])} == {"雾塔", "旧桥"}


def test_fact_revision_preserves_secret_visibility_and_history(client, scripted):
    w = world(client)
    person = client.post(f"{API}/worlds/{w['id']}/entities", json={"kind": "character", "name": "守塔人"}).json()
    original = fact(
        client, w["id"], "守塔人藏有密钥。", knowledge={"scope": "secret", "known_by": [person["id"]]}, tags=["秘密"]
    )
    scripted["operations"] = [
        {"action": "revise_fact", "fact_id": original["id"], "statement": "守塔人把密钥藏在钟楼。"}
    ]
    proposal = generate(client, w["id"], prompt="补充密钥所在位置")
    response = apply(client, proposal["id"])
    assert response.status_code == 200, response.text
    all_facts = client.get(f"{API}/worlds/{w['id']}/facts", params={"layer": "world"}).json()
    revision = next(row for row in all_facts if row.get("revision_of") == original["id"])
    assert revision["knowledge"] == original["knowledge"]
    assert revision["presentation"] == original["presentation"]
    assert revision["tags"] == ["秘密"]
    assert revision["layer"] == "world" and revision["channel_id"] is None
    detail = client.get(f"{API}/facts/{original['id']}").json()
    assert any(t["cause"] == "revision" for t in detail["terminations"])


def test_session_lists_and_history_are_scoped_to_world(client):
    a, b = world(client), world(client, "南境")
    sa, sb = session(client, a["id"]), session(client, b["id"])
    for w, own, other in ((a, sa, sb), (b, sb, sa)):
        rows = client.get(f"{API}/worlds/{w['id']}/authoring/sessions").json()
        assert own["id"] in {row["id"] for row in rows}
        assert other["id"] not in {row["id"] for row in rows}
        assert client.get(f"{API}/authoring/sessions/{own['id']}").json()["session"]["world_id"] == w["id"]


def test_session_on_a_removed_engine_keeps_answering(client, scripted):
    """存量会话的引擎已移除（antigravity，D-069）：列表照常，续聊改用缺省引擎，不再 400「未知的 agent loop harness」。"""
    from dataclasses import replace

    from fireside_kernel.ids import new_authoring_session_id
    from fireside_store import transaction_scope

    w = world(client)
    current = session(client, w["id"])
    c = client.container
    stale_id = new_authoring_session_id()

    async def add_stale():
        async with transaction_scope():
            stored = await c.repos.authoring_sessions.get(current["id"])
            await c.repos.authoring_sessions.add(replace(stored, id=stale_id, loop="antigravity", model="google:x"))

    client.portal.call(add_stale)
    rows = {row["id"]: row for row in client.get(f"{API}/worlds/{w['id']}/authoring/sessions").json()}
    assert rows[stale_id]["loop"] == "pydantic_ai" and rows[stale_id]["model"] is None
    response = client.post(
        f"{API}/authoring/sessions/{stale_id}/messages", json={"content": "世界里有什么？", "mode": "ask"}
    )
    assert response.status_code in (200, 201), response.text
    assert response.json()["session"]["loop"] == "pydantic_ai"
    assert scripted["calls"][-1]["ctx"].model_override is None  # 不再带着已移除引擎的 google: 型号


def test_world_deletion_cascades_authoring_state(client, scripted):
    w = world(client)
    s = session(client, w["id"])
    scripted["operations"] = [{"action": "create_entity", "kind": "place", "name": "灯塔"}]
    proposal = generate(client, w["id"], prompt="添加灯塔")
    deleted = client.delete(f"{API}/worlds/{w['id']}")
    assert deleted.status_code == 204, deleted.text
    assert client.get(f"{API}/authoring/sessions/{s['id']}").status_code == 404
    assert apply(client, proposal["id"]).status_code == 404


def test_guest_and_role_view_cannot_access_authoring_routes(client, scripted):
    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    seat = next(
        s for s in client.get(f"{API}/channels/{sample['channel_id']}/seats").json() if s["role"] == "character"
    )
    invitation = client.post(f"{API}/channels/{sample['channel_id']}/invites", json={"seat_id": seat["id"]}).json()
    token = invitation["url"].rsplit("/", 1)[-1]
    guest = client.post(f"{API}/invites/{token}/claim", json={"display_name": "访客"}).json()
    wid = sample["world_id"]
    s = session(client, wid)
    scripted["operations"] = [{"action": "create_entity", "kind": "place", "name": "新雾塔"}]
    proposal = generate(client, wid, prompt="添加灯塔")
    routes = [
        ("GET", "/authoring/capabilities", None),
        ("GET", f"/worlds/{wid}/authoring/proposals", None),
        ("GET", f"/authoring/proposals/{proposal['id']}", None),
        (
            "PATCH",
            f"/authoring/proposals/{proposal['id']}",
            {"operations": proposal["operations"], "expected_revision": proposal["revision"]},
        ),
        ("GET", f"/worlds/{wid}/authoring/sessions", None),
        ("POST", f"/worlds/{wid}/authoring/sessions", {}),
        ("GET", f"/authoring/sessions/{s['id']}", None),
        ("POST", f"/authoring/sessions/{s['id']}/messages", {"content": "告诉我秘密"}),
        ("POST", f"/worlds/{wid}/authoring/generate", {"prompt": "生成秘密"}),
        ("POST", f"/authoring/proposals/{proposal['id']}/apply", {}),
        ("POST", f"/authoring/proposals/{proposal['id']}/reject", None),
    ]
    for headers, params in (({"Authorization": f"Bearer {guest['token']}"}, {}), ({}, {"as_seat": seat["id"]})):
        for method, path, body in routes:
            response = client.request(method, f"{API}{path}", json=body, headers=headers, params=params)
            assert response.status_code == 403, (method, path, response.text)
            assert response.json()["code"] == "E_VISIBILITY_DENIED"


def test_novel_upload_reads_full_document_and_resumes_without_replaying_completed_chunks(client, monkeypatch):
    import time

    from fireside_import.application.llm_extractor import LlmExtractor
    from fireside_import.domain.extraction import RulebookExtraction
    from fireside_kernel.errors import ErrorCode, ProviderError

    calls, contexts = [], []
    contents = "\n\n".join(f"# 第{i}章\n章节标记{i}。" + "海雾渐渐散去。" * 180 for i in range(24))

    async def extract(self, chunk_text, ctx):
        assert not write_transaction.get()
        calls.append(chunk_text)
        contexts.append(ctx)
        if len(calls) == 2:
            raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "模拟连接中断", provider="test")
        head = chunk_text.splitlines()[0]
        return RulebookExtraction.model_validate(
            {
                "facts": [
                    {"statement": f"章节记录：{head}", "source_span": {"start": 0, "end": min(30, len(chunk_text))}}
                ]
            }
        )

    monkeypatch.setattr(LlmExtractor, "extract_rulebook", extract)
    response = client.post(
        f"{API}/imports/novel",
        files={"file": ("长篇小说.md", contents.encode(), "text/markdown")},
        data={"name": "长篇小说世界"},
    )
    assert response.status_code == 202, response.text
    job = response.json()
    assert job["policy_snapshot"]["source_kind"] == "novel"
    assert job["stats"]["chunks_total"] == 24

    def wait_import(status):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            result = client.get(f"{API}/imports/{job['id']}").json()
            if result["status"] == status:
                return result
            time.sleep(0.02)
        raise AssertionError(result)

    failed = wait_import("failed")
    assert failed["stats"]["chunks_done"] == 1
    first_finished_chunk = calls[0]
    resumed = client.post(f"{API}/imports/{job['id']}/resume")
    assert resumed.status_code == 202, resumed.text
    ready = wait_import("proposed")
    assert ready["stats"]["chunks_done"] == 24
    assert len(calls) == 25 and calls.count(first_finished_chunk) == 1
    assert "章节标记0。" in "".join(calls) and "章节标记23。" in "".join(calls)
    assert all(ctx.source_kind == "novel" and ctx.world_id == job["world_id"] for ctx in contexts)
    assert len(ready["items"]) == 24 and all(item["source_excerpt"] for item in ready["items"])
    assert client.get(f"{API}/worlds/{job['world_id']}/facts").json() == []
    accepted = client.post(f"{API}/imports/{job['id']}/accept", json={"all": True})
    assert accepted.status_code == 200, accepted.text
    facts = client.get(f"{API}/worlds/{job['world_id']}/facts").json()
    assert len(facts) == 24
    assert all(row["layer"] == "world" and row["provenance"]["import_job_id"] == job["id"] for row in facts)


def test_ask_context_contains_only_effective_base_wiki_and_valid_citations(client, scripted):
    import json

    from fireside_store import transaction_scope
    from fireside_world.application import FactService
    from fireside_world.domain.model import FactDraft, Provenance

    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    wid = sample["world_id"]
    current = fact(client, wid, "BASE_VISIBLE_SENTINEL：港口仍然开放。")
    withdrawn = fact(client, wid, "WITHDRAWN_SENTINEL：旧码头存在。")
    assert client.post(f"{API}/facts/{withdrawn['id']}/retract", json={}).status_code == 200
    other = world(client, "隔离世界")
    fact(client, other["id"], "OTHER_WORLD_SENTINEL：外部世界秘密。")

    async def overlay():
        async with transaction_scope():
            return await (await client.container.load(FactService)).create_fact(
                FactDraft(
                    world_id=wid,
                    layer="channel",
                    channel_id=sample["channel_id"],
                    born_act_id=sample["act_id"],
                    statement="OVERLAY_SENTINEL：本次剧本临时变化。",
                    provenance=Provenance(kind="driver", author_role="driver"),
                )
            )

    client.portal.call(overlay)
    s = session(client, wid)
    scripted["citation_ids"] = [current["id"], "fake_external_url", "unknown_world_id"]
    response = client.post(
        f"{API}/authoring/sessions/{s['id']}/messages", json={"content": "查阅基础设定", "mode": "ask"}
    )
    assert response.status_code in (200, 201), response.text
    payload = json.loads(scripted["calls"][0]["messages"][-1].content)
    source_text = json.dumps(payload["sources"], ensure_ascii=False)
    assert "BASE_VISIBLE_SENTINEL" in source_text
    assert all(value not in source_text for value in ("WITHDRAWN_SENTINEL", "OTHER_WORLD_SENTINEL", "OVERLAY_SENTINEL"))
    assert [c["id"] for c in response.json()["message"]["citations"]] == [current["id"]]


def test_selected_text_and_current_entity_are_passed_as_explicit_context(client, scripted):
    import json

    w = world(client)
    target = entity(client, w["id"], summary="巨大的石塔俯视银灯港。")
    scripted["operations"] = [
        {"action": "create_entity", "kind": "place", "name": "银灯港", "summary": "灯塔旁的港口。"}
    ]
    proposal = generate(client, w["id"], prompt="为所选名称创建词条", selected_text="银灯港", entity_id=target["id"])
    payload = json.loads(scripted["calls"][0]["messages"][-1].content)
    assert payload["selected_text"] == "银灯港" and payload["entity_id"] == target["id"]
    assert any(row["id"] == target["id"] and target["summary"] in row["excerpt"] for row in payload["sources"])
    assert proposal["status"] == "pending" and len(entities(client, w["id"])) == 1


def test_same_proposal_relations_resolve_new_entity_names_and_partial_dependencies_are_validated(client, scripted):
    w = world(client)
    scripted["operations"] = [
        {
            "action": "create_fact",
            "statement": "雾塔位于银灯港。",
            "subject": "雾塔",
            "predicate": "located_in",
            "object": "银灯港",
        },
        {"action": "create_entity", "kind": "place", "name": "雾塔"},
        {"action": "create_entity", "kind": "place", "name": "银灯港"},
    ]
    proposal = generate(client, w["id"], prompt="构建港口和灯塔及其关联")
    rejected = apply(client, proposal["id"], {"operation_indexes": [0, 1]})
    assert rejected.status_code == 400, rejected.text
    assert entities(client, w["id"]) == []
    response = apply(client, proposal["id"])
    assert response.status_code == 200, response.text
    ids = {row["name"]: row["id"] for row in entities(client, w["id"])}
    facts = client.get(f"{API}/worlds/{w['id']}/facts").json()
    assert facts[0]["structured"] == {
        "subject": ids["雾塔"],
        "predicate": "located_in",
        "object": ids["银灯港"],
        "qualifier": None,
    }


def test_provider_failure_keeps_existing_history_and_world_unchanged(client, monkeypatch):
    from fireside_kernel.errors import ErrorCode, ProviderError

    w = world(client)
    s = session(client, w["id"])

    async def unavailable(*args, **kwargs):
        raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "暂时不可用", provider="test")

    monkeypatch.setattr(PydanticAiLoop, "run", unavailable)
    response = client.post(f"{API}/authoring/sessions/{s['id']}/messages", json={"content": "添加一个港口"})
    assert response.status_code >= 400, response.text
    history = client.get(f"{API}/authoring/sessions/{s['id']}").json()
    assert history["messages"] == [] and history["proposals"] == []
    assert entities(client, w["id"]) == []


def test_author_can_edit_pending_proposal_before_accepting(client, scripted):
    w = world(client)
    scripted["operations"] = [{"action": "create_entity", "kind": "place", "name": "AI 命名", "summary": "AI 初稿"}]
    proposal = generate(client, w["id"], prompt="创作地点")
    edited = {**proposal["operations"][0], "name": "作者命名", "summary": "作者修改后的描述"}
    response = client.patch(
        f"{API}/authoring/proposals/{proposal['id']}",
        json={"operations": [edited], "expected_revision": proposal["revision"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["operations"][0]["name"] == "作者命名"
    assert entities(client, w["id"]) == []
    accepted = apply(client, proposal["id"], {"expected_revision": response.json()["revision"]})
    assert accepted.status_code == 200, accepted.text
    created = entities(client, w["id"])[0]
    assert created["name"] == "作者命名" and created["summary"] == "作者修改后的描述"
    assert (
        client.patch(
            f"{API}/authoring/proposals/{proposal['id']}",
            json={"operations": [edited], "expected_revision": proposal["revision"]},
        ).status_code
        == 409
    )


def test_editing_proposal_cannot_retarget_operations_or_forge_before_preview(client, scripted):
    w = world(client)
    first, second = entity(client, w["id"], "灯塔", summary="原描述"), entity(client, w["id"], "旧桥")
    scripted["operations"] = [{"action": "update_entity", "entity_id": first["id"], "summary": "新描述"}]
    proposal = generate(client, w["id"], prompt="完善灯塔")
    wrong_target = {**proposal["operations"][0], "entity_id": second["id"]}
    denied = client.patch(
        f"{API}/authoring/proposals/{proposal['id']}",
        json={"operations": [wrong_target], "expected_revision": proposal["revision"]},
    )
    assert denied.status_code == 400, denied.text
    forged_before = {**proposal["operations"][0], "summary": "作者修改", "before": {"summary": "伪造原内容"}}
    response = client.patch(
        f"{API}/authoring/proposals/{proposal['id']}",
        json={"operations": [forged_before], "expected_revision": proposal["revision"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["operations"][0]["before"]["summary"] == "原描述"
    assert apply(client, proposal["id"], {"expected_revision": response.json()["revision"]}).status_code == 200
    assert client.get(f"{API}/entities/{first['id']}").json()["summary"] == "作者修改"
    assert client.get(f"{API}/entities/{second['id']}").json()["summary"] == second["summary"]


def test_proposals_remain_discoverable_after_page_reload_and_are_world_scoped(client, scripted):
    w = world(client)
    other = world(client, "另一个世界")
    scripted["operations"] = [{"action": "create_entity", "kind": "place", "name": "灯塔"}]
    proposal = generate(client, w["id"], prompt="创作地点")
    own = client.get(f"{API}/worlds/{w['id']}/authoring/proposals")
    assert own.status_code == 200, own.text
    assert proposal["id"] in {row["id"] for row in own.json()}
    foreign = client.get(f"{API}/worlds/{other['id']}/authoring/proposals")
    assert foreign.status_code == 200, foreign.text
    assert foreign.json() == []
    restored = client.get(f"{API}/authoring/proposals/{proposal['id']}")
    assert restored.status_code == 200, restored.text
    assert restored.json()["operations"] == proposal["operations"]
    assert restored.json()["status"] == "pending"


def test_followup_receives_previous_proposal_operations_and_review_status(client, scripted):
    w = world(client)
    s = session(client, w["id"])
    scripted["operations"] = [
        {"action": "create_entity", "kind": "place", "name": "提案独有的雾塔名称", "summary": "潮汐发电的灯塔"}
    ]
    first = client.post(f"{API}/authoring/sessions/{s['id']}/messages", json={"content": "设计一座灯塔"})
    assert first.status_code == 200, first.text
    proposal = first.json()["proposal"]
    assert client.post(f"{API}/authoring/proposals/{proposal['id']}/reject").status_code == 200
    scripted["operations"] = []
    response = client.post(
        f"{API}/authoring/sessions/{s['id']}/messages", json={"content": "解释刚刚提案的供能方式", "mode": "ask"}
    )
    assert response.status_code == 200, response.text
    previous_context = scripted["calls"][-1]["messages"][-1].content
    assert "提案独有的雾塔名称" in previous_context and "潮汐发电的灯塔" in previous_context
    assert "rejected" in previous_context
    assert entities(client, w["id"]) == []


def test_selection_context_creates_new_entry_without_overwriting_source(client):
    w = world(client)
    source = entity(client, w["id"], "灯塔", summary="巨大的石塔俯视银灯港。")
    proposal = generate(
        client,
        w["id"],
        prompt="为所选名称创建新词条",
        selected_text="银灯港",
        context_entity_id=source["id"],
        kind="place",
    )
    assert any(op["action"] == "create_entity" and op["name"] == "银灯港" for op in proposal["operations"])
    assert not any(op["action"] == "update_entity" and op["entity_id"] == source["id"] for op in proposal["operations"])
    response = apply(client, proposal["id"])
    assert response.status_code == 200, response.text
    assert {e["name"] for e in entities(client, w["id"])} == {"灯塔", "银灯港"}
    assert client.get(f"{API}/entities/{source['id']}").json()["summary"] == source["summary"]


def test_proposal_revision_prevents_another_tab_accepting_unseen_edits(client, scripted):
    w = world(client)
    scripted["operations"] = [{"action": "create_entity", "kind": "place", "name": "最初的名称"}]
    proposal = generate(client, w["id"], prompt="创作地点")
    edited = {**proposal["operations"][0], "name": "另一个标签页的新名称"}
    response = client.patch(
        f"{API}/authoring/proposals/{proposal['id']}",
        json={"operations": [edited], "expected_revision": proposal["revision"]},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["revision"] == proposal["revision"] + 1
    stale = apply(client, proposal["id"], {"expected_revision": proposal["revision"]})
    assert stale.status_code == 409, stale.text
    assert apply(client, proposal["id"]).status_code == 409
    stale_edit = client.patch(
        f"{API}/authoring/proposals/{proposal['id']}",
        json={"operations": proposal["operations"], "expected_revision": proposal["revision"]},
    )
    assert stale_edit.status_code == 409, stale_edit.text
    assert entities(client, w["id"]) == []
    accepted = apply(client, proposal["id"], {"expected_revision": updated["revision"]})
    assert accepted.status_code == 200, accepted.text
    assert entities(client, w["id"])[0]["name"] == "另一个标签页的新名称"


def test_secret_source_context_and_new_secret_fact_preserve_knowledge_boundaries(client, scripted):
    import json

    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    wid = sample["world_id"]
    seats = [s for s in client.get(f"{API}/channels/{sample['channel_id']}/seats").json() if s["role"] == "character"]
    knower = client.get(f"{API}/entities/{seats[0]['entity_id']}").json()
    original = fact(
        client, wid, "SECRET_KEY_SENTINEL：钥匙藏在钟楼。", knowledge={"scope": "secret", "known_by": [knower["id"]]}
    )
    scripted["operations"] = [
        {
            "action": "create_fact",
            "statement": "SECRET_NEW_SENTINEL：钥匙被一只银盒保护。",
            "knowledge": {"scope": "secret", "known_by": [knower["id"]]},
        }
    ]
    proposal = generate(client, wid, prompt="扩充钥匙的秘密")
    payload = json.loads(scripted["calls"][0]["messages"][-1].content)
    cited = next(c for c in payload["sources"] if c["id"] == original["id"])
    assert "知晓范围" in cited["excerpt"] and knower["name"] in cited["excerpt"]
    response = apply(client, proposal["id"])
    assert response.status_code == 200, response.text
    author_facts = client.get(f"{API}/worlds/{wid}/facts").json()
    created = next(f for f in author_facts if f["statement"].startswith("SECRET_NEW_SENTINEL"))
    assert created["knowledge"] == {"scope": "secret", "known_by": [knower["id"]]}
    knower_facts = client.get(f"{API}/worlds/{wid}/facts", params={"as_seat": seats[0]["id"]}).json()
    outsider_facts = client.get(f"{API}/worlds/{wid}/facts", params={"as_seat": seats[1]["id"]}).json()
    assert created["id"] in {f["id"] for f in knower_facts}
    assert created["id"] not in {f["id"] for f in outsider_facts}
    assert client.get(f"{API}/facts/{created['id']}", params={"as_seat": seats[1]["id"]}).status_code == 404


def test_secret_knowledge_cannot_reference_a_character_in_another_world(client, scripted):
    w, other = world(client), world(client, "别的世界")
    outsider = client.post(
        f"{API}/worlds/{other['id']}/entities", json={"kind": "character", "name": "外部人物"}
    ).json()
    scripted["operations"] = [
        {
            "action": "create_fact",
            "statement": "秘密内容",
            "knowledge": {"scope": "secret", "known_by": [outsider["id"]]},
        }
    ]
    response = client.post(f"{API}/worlds/{w['id']}/authoring/generate", json={"prompt": "生成秘密"})
    assert response.status_code == 400, response.text
    assert client.get(f"{API}/worlds/{w['id']}/facts").json() == []


def test_blank_world_framework_is_reviewable_and_resolves_graph_dependencies(client):
    w = world(client)
    proposal = generate(client, w["id"])
    operations = proposal["operations"]
    assert len(operations) == 5
    assert [op["action"] for op in operations].count("update_world") == 1
    assert {op["kind"] for op in operations if op["action"] == "create_entity"} == {"place", "faction"}
    assert [op["action"] for op in operations].count("create_fact") == 2
    relation_index = next(i for i, op in enumerate(operations) if op["action"] == "create_fact" and op["subject"])
    rejected = apply(client, proposal["id"], {"operation_indexes": [relation_index]})
    assert rejected.status_code == 400, rejected.text
    assert entities(client, w["id"]) == []
    assert client.get(f"{API}/worlds/{w['id']}/facts").json() == []
    assert client.get(f"{API}/worlds/{w['id']}").json()["description"] == w["description"]

    response = apply(client, proposal["id"])
    assert response.status_code == 200, response.text
    updated = client.get(f"{API}/worlds/{w['id']}").json()
    assert updated["description"] != w["description"]
    assert w["description"] in updated["description"]
    created_entities = entities(client, w["id"])
    assert len(created_entities) == 2
    assert {e["kind"] for e in created_entities} == {"place", "faction"}
    ids = {e["id"] for e in created_entities}
    created_facts = client.get(f"{API}/worlds/{w['id']}/facts").json()
    assert len(created_facts) == 2 and all(f["layer"] == "world" for f in created_facts)
    relation = next(f["structured"] for f in created_facts if f["structured"])
    assert relation["subject"] in ids and relation["object"] in ids
    graph = client.get(f"{API}/worlds/{w['id']}/graph")
    assert graph.status_code == 200, graph.text
    assert len(graph.json()["nodes"]) == 2 and len(graph.json()["state_edges"]) == 1
    edge = graph.json()["state_edges"][0]
    assert edge["subject"] in ids and edge["object"] in ids


def test_written_config_template_can_be_loaded_on_next_start(tmp_path, monkeypatch):
    from fireside_server.config import load_settings, write_template

    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    target = write_template(tmp_path)
    assert target == tmp_path / "config.yaml"
    reloaded = load_settings([], home=tmp_path)
    assert reloaded.llm.providers is not None
    assert reloaded.authoring.web_search.provider == "wikipedia"
    assert write_template(tmp_path) is None
