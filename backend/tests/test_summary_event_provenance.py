"""总结真实输入与事实出处的 HTTP 回归；固定离线候选不代表模型抽取准确率。"""

import json
import re
from dataclasses import replace

import pytest
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_llm.testing import TestProviderControl
from fireside_rehearsal.application.cast import RepoCastProvider
from fireside_store import transaction_scope

API = "/api/v1"
SAME_NAME = "同名旅人"
SAME_PROMISE = "我承诺明日把黄铜钥匙交给你。"
DRIVER_LABEL = "主持人"
HIDDEN_THOUGHT = "尚未说出口的念头：其实我准备连夜逃走。"


@pytest.fixture(autouse=True)
def _reset_provider():
    TestProviderControl.reset()
    previous = TestProviderControl.responder("summary")
    yield
    if previous is None:
        TestProviderControl.unregister_responder("summary")
    else:
        TestProviderControl.register_responder("summary", previous)
    TestProviderControl.reset()


async def _seed_events(container, sample, seats):
    service = await container.load(ChannelEventService)
    cast = await container.load(RepoCastProvider)
    channel = await container.repos.channels.get(sample["channel_id"])
    assert channel is not None
    driver = await container.repos.seats.driver_seat(channel.id)
    first, second, _outsider = seats[:3]
    events = {}
    scopes = {}

    async def append(key, kind, author, text, sub=None):
        events[key] = await service.append_event(
            cast,
            channel_id=channel.id,
            act_id=sample["act_id"],
            kind=kind,
            author=author,
            content=Content(text=text),
            sub_channel_id=sub.id if sub else None,
        )
        scopes[key] = sub.kind if sub else None

    async def sub_channel(kind, members):
        return await service.ensure_sub_channel(
            cast,
            channel_id=channel.id,
            act_id=sample["act_id"],
            kind=kind,
            member_seat_ids=members,
        )

    async with transaction_scope():
        await container.repos.channels.save(
            replace(
                channel,
                permissions=replace(channel.permissions, driver_label=DRIVER_LABEL, adjudication=True),
            )
        )
        # 两个角色故意同名：姓名不足以证明第一人称承诺属于哪个席位。
        for seat in (first, second):
            entity = await container.repos.entities.get(seat["entity_id"])
            assert entity is not None
            await container.repos.entities.save(replace(entity, name=SAME_NAME))
        await append("first_public", "speech", Author.seat(first["id"]), SAME_PROMISE)
        await append("second_public", "speech", Author.seat(second["id"]), SAME_PROMISE)
        await append("quoted_promise", "speech", Author.seat(first["id"]), f"他对我说：“{SAME_PROMISE}”")
        await append("action", "action", Author.seat(first["id"]), "把黄铜钥匙放在桌心。\n随后退到门边。")
        private = await sub_channel("private", (first["id"], second["id"]))
        await append("private", "speech", Author.seat(second["id"]), SAME_PROMISE, private)
        director = await sub_channel("director", (driver.id, first["id"]))
        await append("direction", "direction_note", Author.driver(), "试着说服对方交出钥匙。", director)
        await append("narration", "narration", Author.driver(), "门外的吊桥已经升起。")
        await append("system_narration", "narration", Author.system(), "墙上的铜钟响了三下。")
        adjudication = await sub_channel("adjudication", (driver.id,))
        await append("adjudication", "adjudication_process", Author.system(), "检定过程：点数为十五。", adjudication)
        await append("result", "adjudication_result", Author.system(), "公开裁定：机关仍未打开。")
        await append("system", "system", Author.system(), "记录：这一轮结束。")
        await append("request", "request", Author.seat(first["id"]), "请主持人批准私下谈话。")
        await append("inner", "inner_monologue", Author.seat(first["id"]), HIDDEN_THOUGHT)
        # 总结时甲席已经离场；digest.cast 不再含它，但早先事件仍须保留真实作者。
        record = await container.repos.act_records.get(sample["act_id"])
        assert record is not None
        await container.repos.act_records.save(
            replace(record, present_seat_ids=tuple(sid for sid in record.present_seat_ids if sid != first["id"]))
        )
    return events, scopes


def _initial_prompt(trace):
    # 仅查看模型首次响应前的真正请求；避免模型回声或后续工具输出伪造输入证据。
    initial = []
    for message in trace["messages"]:
        if message["kind"] == "response":
            break
        initial.append(message)
    prompts = [
        part["content"] for message in initial for part in message["parts"] if part["part_kind"] == "user-prompt"
    ]
    assert len(prompts) == 1
    return prompts[0]


def _fixed_candidates(events):
    def candidate(statement, *keys):
        return {
            "statement": statement,
            "gate1_reason": "保留对后续有影响的承诺或状态。",
            "source_event_ids": [events[key].id for key in keys],
        }

    return [
        candidate("甲席公开承诺明日交出钥匙。", "first_public"),
        candidate("乙席私下承诺明日交出钥匙。", "private"),
        candidate("吊桥已升起。", "narration"),
        candidate("乙席的私下承诺与公开裁定并存。", "private", "result", "private"),
        candidate("纯系统证据应被拒绝。", "result"),
        candidate("内部独白不应进入事实。", "inner"),
        {
            "statement": "不存在的来源不应进入事实。",
            "source_event_ids": ["evt_missing_provenance"],
        },
    ]


def test_summary_trace_and_materialized_facts_keep_event_provenance(client, run_waiter):
    installed = client.post(f"{API}/samples/gray-harbor/install")
    assert installed.status_code == 201, installed.text
    sample = installed.json()
    channel_id, act_id = sample["channel_id"], sample["act_id"]
    seat_response = client.get(f"{API}/channels/{channel_id}/seats")
    assert seat_response.status_code == 200, seat_response.text
    seats = [seat for seat in seat_response.json() if seat["role"] == "character"]
    events, scopes = client.portal.call(_seed_events, client.container, sample, seats)
    act_detail = client.get(f"{API}/acts/{act_id}")
    assert act_detail.status_code == 200, act_detail.text
    assert seats[0]["id"] not in act_detail.json()["record"]["present_seat_ids"]
    assert events["request"].sub_channel_id is None
    assert set(events["request"].audience_seat_ids).isdisjoint(seat["id"] for seat in seats)
    output = {"candidates": _fixed_candidates(events)}
    TestProviderControl.register_responder("summary", lambda _messages, _seed: json.dumps(output, ensure_ascii=False))

    started = client.post(f"{API}/acts/{act_id}/summary")
    assert started.status_code == 202, started.text
    run_id = started.json()["run_id"]
    done = run_waiter(run_id)
    assert done["status"] == "succeeded", done

    listed = client.get(f"{API}/channels/{channel_id}/agent-traces", params={"run_id": run_id})
    assert listed.status_code == 200, listed.text
    summaries = [trace for trace in listed.json() if trace["purpose"] == "summary"]
    assert len(summaries) == 1
    detail = client.get(f"{API}/agent-traces/{summaries[0]['id']}")
    assert detail.status_code == 200, detail.text
    trace = detail.json()
    assert trace["outcome"] == "ok" and not trace["dry_run"]
    assert trace["requests"] == 1
    prompt = _initial_prompt(trace)
    assert HIDDEN_THOUGHT not in prompt
    assert events["inner"].id not in prompt

    # 以下来源字段断言只针对本幕事件区；实体索引中出现姓名不能替代逐事件作者。
    event_section = prompt.split("本幕发生的事：\n", 1)[1].split("\n\n既有设定：", 1)[0]
    headers = list(re.finditer(r"(?m)^\[([^\]]+)\] (\{.+\})\n原文：", event_section))
    expected_events = [(key, event) for key, event in events.items() if key != "inner"]
    assert len(headers) == len(expected_events)
    seat_by_id = {seat["id"]: seat for seat in seats}
    for index, (header, (key, event)) in enumerate(zip(headers, expected_events, strict=True)):
        assert header.group(1) == event.id
        source = json.loads(header.group(2))
        next_start = headers[index + 1].start() - 1 if index + 1 < len(headers) else len(event_section)
        assert event_section[header.end() : next_start] == event.content.text
        expected_name = DRIVER_LABEL if event.author.kind == "driver" else "系统"
        expected_entity = None
        if event.author.kind == "seat":
            expected_name = SAME_NAME
            expected_entity = seat_by_id[event.author.seat_id]["entity_id"]
        assert source == {
            "seq": event.seq,
            "kind": event.kind,
            "author_kind": event.author.kind,
            "author_seat_id": event.author.seat_id,
            "author_entity_id": expected_entity,
            "author_name": expected_name,
            "sub_channel_id": event.sub_channel_id,
            "sub_channel_kind": scopes[key],
            "audience_seat_ids": list(event.audience_seat_ids),
        }

    got = client.get(f"{API}/acts/{act_id}/candidates")
    assert got.status_code == 200, got.text
    candidates = {candidate["statement"]: candidate for candidate in got.json()}
    assert len(candidates) == 4, candidates
    all_known = sorted(
        seat_by_id[sid]["entity_id"] for sid in events["first_public"].audience_seat_ids if sid in seat_by_id
    )
    private_known = sorted(seat["entity_id"] for seat in seats[:2])
    assert seats[0]["entity_id"] in all_known
    assert set(private_known) < set(all_known)
    expected = {
        "甲席公开承诺明日交出钥匙。": ([events["first_public"].id], "seat", "channel", all_known),
        "乙席私下承诺明日交出钥匙。": ([events["private"].id], "seat", "channel", private_known),
        "吊桥已升起。": ([events["narration"].id], "driver", "world", all_known),
        "乙席的私下承诺与公开裁定并存。": ([events["private"].id, events["result"].id], "seat", "channel", all_known),
    }
    for statement, (ids, role, layer, known_by) in expected.items():
        candidate = candidates[statement]
        assert candidate["source_event_ids"] == ids
        assert candidate["author_role"] == role
        assert candidate["default_layer"] == layer
        assert candidate["default_known_by"] == known_by
        adopted = client.post(f"{API}/candidates/{candidate['id']}/adopt", json={})
        assert adopted.status_code == 200, adopted.text
    committed = client.post(f"{API}/acts/{act_id}/commit")
    assert committed.status_code == 200, committed.text
    final_candidates = client.get(f"{API}/acts/{act_id}/candidates")
    assert final_candidates.status_code == 200, final_candidates.text
    for candidate in final_candidates.json():
        ids, role, layer, known_by = expected[candidate["statement"]]
        fact_response = client.get(f"{API}/facts/{candidate['materialized_fact_id']}")
        assert fact_response.status_code == 200, fact_response.text
        fact = fact_response.json()
        assert fact["provenance"]["source_event_ids"] == ids
        assert fact["provenance"]["author_role"] == role
        assert fact["layer"] == layer
        assert fact["knowledge"] == (
            {"scope": "common", "known_by": []} if role == "driver" else {"scope": "secret", "known_by": known_by}
        )
