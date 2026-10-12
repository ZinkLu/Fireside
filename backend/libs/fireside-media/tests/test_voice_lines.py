"""声线与稿纸配音（19-media.md §4.9，AC-MED-10…13）：念什么、谁念、过期判断、排队与逐条执行、受众裁决、停排与恢复。

生成走真实的 mediagen 网关 + 离线 ``test:speech``（FIRESIDE_MODEL=test 同款），不发任何网络请求。
"""

from __future__ import annotations

import pytest
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, ValidationError
from fireside_llm import InMemorySecretsStore
from fireside_media import GenerationService, VoiceLineService, VoiceProfileService, line_text
from fireside_media.domain.voice import VoiceLine, VoiceSettings, wants_voice
from fireside_mediagen import MediagenConfig, build_media_gateway
from fireside_rehearsal.application import RepoCastProvider

from media_helpers import FakeMediaGateway, fetch_all, make_world


# ---------------------------------------------------------------------- 纯函数
def test_line_text_rules():
    assert line_text("speech", "“（低声）你来了。”") == "你来了。"
    assert line_text("speech", "（叹气）") is None
    assert line_text("action", "推开门。", actor_name="周衡") == "周衡推开门。"
    assert line_text("action", "周衡推开门。", actor_name="周衡") == "周衡推开门。"
    assert line_text("narration", "  夜深了，\n港口起了雾。 ") == "夜深了， 港口起了雾。"
    for kind in ("inner_monologue", "direction_note", "ooc", "system", "degraded_summary"):
        assert line_text(kind, "任何内容") is None


def test_signature_and_modes():
    a, b = VoiceSettings(model="test:speech", options={"voice": "tenor"}), VoiceSettings(options={"voice": "bass"})
    assert a.signature("你好") == VoiceSettings(model="test:speech", options={"voice": "tenor"}).signature("你好")
    assert a.signature("你好") != b.signature("你好") and a.signature("你好") != a.signature("再见")
    sig = a.signature("你好")
    assert wants_voice(None, sig, "missing")
    voiced = VoiceLine(
        event_id="evt_1", world_id="wld_1", channel_id="chn_1", act_id="act_1", asset_id="med_1", signature=sig,
        created_at=None, updated_at=None,  # type: ignore[arg-type]  # 纯判断不读时间
    )  # fmt: skip
    assert not wants_voice(voiced, sig, "missing") and not wants_voice(voiced, sig, "stale")
    assert wants_voice(voiced, b.signature("你好"), "stale") and wants_voice(voiced, sig, "all")


# ---------------------------------------------------------------------- 组装
async def _world(tmp_path, *, gateway=None):
    w = await make_world(tmp_path)
    gw = gateway or build_media_gateway(
        MediagenConfig(model="test"),
        repos=w.repos,
        transaction=w.transaction,
        clock=w.env.clock,
        secrets=InMemorySecretsStore({}),
    )
    quoter = w.quoter if gateway is not None else gw
    gen = await w.build(GenerationService, gateway=gw, quoter=quoter)
    lines = await w.build(VoiceLineService, generation_service=gen, quoter=quoter)
    profiles = await w.env.load(VoiceProfileService)
    events = await w.env.load(ChannelEventService)
    cast = await w.env.load(RepoCastProvider)
    return w, gen, lines, profiles, events, cast


async def _append(w, events, cast, kind, text, author, sub_channel_id=None):
    async with w.env.write():
        return await events.append_event(
            cast,
            channel_id=w.s.channel_id,
            act_id=w.s.act_id,
            kind=kind,
            author=author,
            content=Content(text=text),
            sub_channel_id=sub_channel_id,
        )


async def _script(w, events, cast):
    seat = w.s.seat_ids
    narration = await _append(w, events, cast, "narration", "夜深了，港口起了雾。", Author.driver())
    speech = await _append(w, events, cast, "speech", "“（低声）你来了。”", Author.seat(seat["张三"]))
    action = await _append(w, events, cast, "action", "推开门。", Author.seat(seat["周衡"]))
    await _append(w, events, cast, "inner_monologue", "他到底知道多少？", Author.seat(seat["李四"]))
    return narration, speech, action


async def _drain(lines, channel_id) -> int:
    n = 0
    while await lines.run_next(channel_id):
        n += 1
    return n


# ---------------------------------------------------------------------- 声线
async def test_voice_profiles_upsert_per_target_and_validate(tmp_path):
    w, _gen, _lines, profiles, _events, _cast = await _world(tmp_path)
    zs = w.s.entity_ids["张三"]
    async with w.env.write():
        narrator = await profiles.save_voice_profile(w.s.world_id, entity_id=None, options={"voice": "narrator"})
        first = await profiles.save_voice_profile(
            w.s.world_id, entity_id=zs, model="test:speech", options={"voice": "tenor", "speed": 1.1, "x": None}
        )
        again = await profiles.save_voice_profile(
            w.s.world_id, entity_id=zs, model="test:speech", options={"voice": "bass"}, sample_text=" 我是张三。 "
        )
    assert again.id == first.id and again.created_at == first.created_at
    assert (
        again.options == {"voice": "bass"}
        and again.sample_text == "我是张三。"
        and first.options
        == {
            "voice": "tenor",
            "speed": 1.1,
        }
    )
    async with w.env.read():
        listed = await profiles.list_voice_profiles(w.s.world_id)
    assert {p.id for p in listed} == {narrator.id, first.id} and narrator.entity_id is None
    place = next(e for e in await _entities(w) if e.kind != "character")
    async with w.env.write():
        with pytest.raises(ValidationError):
            await profiles.save_voice_profile(w.s.world_id, entity_id=place.id)
        with pytest.raises(ValidationError):  # 试听素材必须是本世界的音频
            await profiles.save_voice_profile(w.s.world_id, entity_id=zs, sample_asset_id="med_missing")
        await profiles.delete_voice_profile(narrator.id)
    async with w.env.read():
        assert [p.id for p in await profiles.list_voice_profiles(w.s.world_id)] == [first.id]


async def _entities(w):
    async with w.env.read() as u:
        return list(await u.entities.list(w.s.world_id))


# ---------------------------------------------------------------------- 配音
async def test_voice_act_reads_right_text_with_right_voice_and_marks_stale(tmp_path):
    w, gen, lines, profiles, events, cast = await _world(tmp_path)
    narration, speech, action = await _script(w, events, cast)
    zs = w.s.entity_ids["张三"]
    async with w.env.write():
        await profiles.save_voice_profile(w.s.world_id, entity_id=zs, model="test:speech", options={"voice": "tenor"})
    async with w.env.read():
        before = await lines.list_lines(w.s.channel_id, [w.s.act_id])
        quote = await lines.quote_lines(w.s.channel_id, act_ids=[w.s.act_id])
    assert [v.event_id for v in before] == [narration.id, speech.id, action.id]  # 独白不配音
    assert [v.status for v in before] == ["none"] * 3
    assert [v.speaker_entity_id for v in before] == [None, zs, None]  # 动作由旁白念
    assert quote.lines == 3 and quote.characters == len("夜深了，港口起了雾。") + len("你来了。") + len("周衡推开门。")
    assert quote.total_usd_micros == 0 and not quote.cost_unknown

    async with w.env.write():
        queued = await lines.enqueue(w.s.channel_id, act_ids=[w.s.act_id])
        again = await lines.enqueue(w.s.channel_id, act_ids=[w.s.act_id])
    assert queued.queued == (narration.id, speech.id, action.id) and again.queued == ()  # 排队中的不重复排
    assert await _drain(lines, w.s.channel_id) == 3

    async with w.env.read() as u:
        after = await lines.list_lines(w.s.channel_id, [w.s.act_id])
        stored = await u.voice_lines.by_events([narration.id, speech.id, action.id])
        jobs = {e: await u.generations.get(stored[e].generation_id) for e in stored}
        page = await gen.list_generations(w.s.world_id)
        asset = await u.media_assets.get(stored[speech.id].asset_id)
    assert all(v.status == "idle" and v.has_audio and not v.stale and v.duration_ms for v in after)
    assert [jobs[e.id].prompt.text for e in (narration, speech, action)] == [
        "夜深了，港口起了雾。",
        "你来了。",
        "周衡推开门。",
    ]
    assert jobs[speech.id].options == {"voice": "tenor"} and jobs[speech.id].model == "test:speech"
    assert jobs[narration.id].options == {} and jobs[narration.id].model is None
    assert all(j.origin == "voice_line" and j.channel_id == w.s.channel_id for j in jobs.values())
    assert not page.items  # 配音作业不进素材面板的生成记录
    assert asset.kind == "audio" and asset.role == "voice" and asset.mime == "audio/wav"
    rows = await fetch_all(f"SELECT channel_id, act_id FROM llm_usage WHERE job_id = '{jobs[speech.id].id}'")
    assert rows == [(w.s.channel_id, w.s.act_id)]  # 账本按剧本与幕归因

    # 改张三的声线：只有他的台词过期；按"过期"补配只排那一条
    async with w.env.write():
        await profiles.save_voice_profile(w.s.world_id, entity_id=zs, model="test:speech", options={"voice": "bass"})
    async with w.env.read():
        stale = {v.event_id: v.stale for v in await lines.list_lines(w.s.channel_id, [w.s.act_id])}
        missing = await lines.quote_lines(w.s.channel_id, act_ids=[w.s.act_id], mode="missing")
    assert stale == {narration.id: False, speech.id: True, action.id: False} and missing.lines == 0
    async with w.env.write():
        redo = await lines.enqueue(w.s.channel_id, act_ids=[w.s.act_id], mode="stale")
    assert redo.queued == (speech.id,) and redo.quote.skipped == 2
    assert await _drain(lines, w.s.channel_id) == 1
    async with w.env.read():
        assert not any(v.stale for v in await lines.list_lines(w.s.channel_id, [w.s.act_id]))


async def test_seat_only_hears_lines_in_its_audience(tmp_path):
    w, _gen, lines, _profiles, events, cast = await _world(tmp_path)
    seat = w.s.seat_ids
    public = await _append(w, events, cast, "narration", "雾里有人走近。", Author.driver())
    async with w.env.write():
        sub = await events.open_sub_channel(
            cast,
            channel_id=w.s.channel_id,
            act_id=w.s.act_id,
            kind="private",
            member_seat_ids=[seat["张三"], seat["李四"]],
        )
    secret = await _append(w, events, cast, "speech", "账本在我这里。", Author.seat(seat["张三"]), sub.id)
    async with w.env.write():
        await lines.enqueue(w.s.channel_id, event_ids=[public.id, secret.id])
    await _drain(lines, w.s.channel_id)
    async with w.env.read():
        outsider = await lines.list_lines(w.s.channel_id, [w.s.act_id], as_seat=seat["周衡"])
        insider = await lines.list_lines(w.s.channel_id, [w.s.act_id], as_seat=seat["李四"])
        assert await lines.audio_for(w.s.channel_id, secret.id, as_seat=seat["李四"])
        assert await lines.audio_for(w.s.channel_id, public.id, as_seat=seat["周衡"])
        with pytest.raises(NotFound):
            await lines.audio_for(w.s.channel_id, secret.id, as_seat=seat["周衡"])
    assert [v.event_id for v in outsider] == [public.id]
    assert [v.event_id for v in insider] == [public.id, secret.id]


async def test_unavailable_provider_stops_the_queue_and_cancel_and_recovery(tmp_path):
    fail = DomainError(ErrorCode.E_PROVIDER_UNAVAILABLE, "没有可用的生成服务", {"reason": "missing_key"})
    fake = FakeMediaGateway(fail=fail)
    w, _gen, lines, _profiles, events, cast = await _world(tmp_path, gateway=fake)
    await _script(w, events, cast)
    async with w.env.write():
        await lines.enqueue(w.s.channel_id, act_ids=[w.s.act_id])
    assert await lines.run_next(w.s.channel_id) and not await lines.run_next(w.s.channel_id)
    async with w.env.read():
        out = await lines.list_lines(w.s.channel_id, [w.s.act_id])
    assert [v.status for v in out] == ["failed"] * 3 and all(v.error.code == "E_PROVIDER_UNAVAILABLE" for v in out)
    assert len(fake.calls) == 1  # 第一条失败后不再逐条撞墙
    # 失败的可以再排；撤下排队；进程重启把排队 / 生成中的标记中断
    async with w.env.write():
        assert len((await lines.enqueue(w.s.channel_id, act_ids=[w.s.act_id])).queued) == 3
        assert await lines.cancel_queued(w.s.channel_id) == 3
        await lines.enqueue(w.s.channel_id, act_ids=[w.s.act_id])
        assert len(await lines.recover_interrupted()) == 3
    async with w.env.read():
        out = await lines.list_lines(w.s.channel_id, [w.s.act_id])
    assert all(v.status == "failed" and v.error.code == "E_INTERRUPTED" for v in out)


async def test_policy_off_rolled_back_events_and_validation(tmp_path):
    w, _gen, lines, _profiles, events, cast = await _world(tmp_path)
    narration, speech, _action = await _script(w, events, cast)
    async with w.env.write():
        with pytest.raises(DomainError) as off:
            await lines.enqueue(w.s.channel_id, act_ids=[w.s.act_id], generation_enabled=False)
        with pytest.raises(ValidationError):
            await lines.enqueue(w.s.channel_id)
        with pytest.raises(ValidationError):
            await lines.enqueue(w.s.channel_id, act_ids=[w.s.act_id], mode="everything")
    assert off.value.code == ErrorCode.E_MEDIA_POLICY
    async with w.env.write():
        await lines.enqueue(w.s.channel_id, act_ids=[w.s.act_id])
    await _drain(lines, w.s.channel_id)
    async with w.env.write():  # 草稿回滚删掉记录：配音行随之删除，素材留在库里
        await events.truncate_draft_events(cast, w.s.act_id, speech.seq)
    async with w.env.read() as u:
        remaining = await u.voice_lines.by_events([narration.id, speech.id])
        assert list(remaining) == [narration.id]
        assert [v.event_id for v in await lines.list_lines(w.s.channel_id, [w.s.act_id])] == [narration.id]
