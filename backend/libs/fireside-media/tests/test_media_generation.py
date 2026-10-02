"""AC-MED-06 / 07 / 08，T-MED-12：描述组装、生成作业、恢复、策略。"""

from __future__ import annotations

import pytest

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_media import (
    MediaConfig,
    cancel_generation,
    compose_prompt,
    create_generation,
    create_style_preset,
    gc_blobs,
    get_generation,
    list_generations,
    quote_generation,
    recover_interrupted,
    run_generation,
    update_asset_meta,
    upload_asset,
)
from fireside_world.application import entities, facts
from fireside_world.domain.model import Knowledge

from media_helpers import FakeMediaGateway, FakeQuoter, FakeTextGateway, make_world, png_bytes


async def _secret_trait(w):
    async with w.env.write() as u:
        from fireside_kernel.triple import Triple

        zh = w.s.entity_ids["周衡"]
        await entities.update_entity(
            u, zh, summary="灰港的账房先生", attributes={"appearance": "瘦高，戴圆框眼镜", "secret_plan": "不该出现"}
        )
        common = await facts.create_handwritten_fact(
            u,
            w.s.world_id,
            statement="周衡总穿一件旧灰长衫",
            structured=Triple(subject=zh, predicate="has_trait", object={"literal": "旧灰长衫"}),
        )
        secret = await facts.create_handwritten_fact(
            u,
            w.s.world_id,
            statement="周衡左手有一道刀疤（秘密）",
            structured=Triple(subject=zh, predicate="has_trait", object={"literal": "刀疤"}),
            knowledge=Knowledge(scope="secret", known_by=(zh,)),
        )
    return common.id, secret.id


async def test_compose_prompt_no_llm_and_no_secrets(tmp_path):  # AC-MED-06
    w = await make_world(tmp_path)
    common_id, secret_id = await _secret_trait(w)
    forbidden = FakeTextGateway(forbid=True)
    async with w.env.write() as u:
        await create_style_preset(
            u,
            w.s.world_id,
            name="水墨",
            prompt_prefix="水墨画风",
            prompt_suffix="留白",
            negative="现代建筑",
            is_default=True,
        )
    async with w.env.read() as u:
        d = await compose_prompt(
            u, world_id=w.s.world_id, purpose="portrait", entity_id=w.s.entity_ids["周衡"], gateway=forbidden
        )
    assert d.llm_calls == 0 and not d.polished and forbidden.calls == []
    assert "周衡" in d.text and "旧灰长衫" in d.text and "瘦高" in d.text
    assert "刀疤" not in d.text and "不该出现" not in d.text and "签字人" not in d.text
    assert d.text.startswith("水墨画风") and d.text.endswith("留白。") and d.negative == "现代建筑"
    assert d.sources.fact_ids == (common_id,) and d.sources.entity_ids == (w.s.entity_ids["周衡"],)
    # 作者显式勾选秘密 fact
    async with w.env.read() as u:
        d2 = await compose_prompt(
            u, world_id=w.s.world_id, purpose="portrait", entity_id=w.s.entity_ids["周衡"], include_fact_ids=[secret_id]
        )
    assert "刀疤" in d2.text and secret_id in d2.sources.fact_ids
    # polish=true：恰 1 次 media_prompt
    gw = FakeTextGateway()
    async with w.env.read() as u:
        d3 = await compose_prompt(
            u, world_id=w.s.world_id, purpose="portrait", entity_id=w.s.entity_ids["周衡"], polish=True, gateway=gw
        )
    assert len(gw.calls) == 1 and str(gw.calls[0][0]) == "media_prompt" and gw.calls[0][2].world_id == w.s.world_id
    assert d3.polished and d3.llm_calls == 1 and d3.text.startswith("润色后")


async def test_compose_scene_and_audio(tmp_path):
    w = await make_world(tmp_path)
    from fireside_timeline.application import service as tl
    from fireside_timeline.domain.model import Scene

    async with w.env.write() as u:
        await tl.update_draft_meta(u, w.s.act_id, scene=Scene(place="城南酒馆", time="雨夜"))
    async with w.env.read() as u:
        d = await compose_prompt(u, world_id=w.s.world_id, purpose="scene", act_id=w.s.act_id)
        assert "城南酒馆" in d.text and "张三" in d.text and d.sources.act_id == w.s.act_id
        assert w.s.entity_ids["酒馆"] in d.sources.entity_ids
        assert "签字人" not in d.text
        b = await compose_prompt(u, world_id=w.s.world_id, purpose="bgm", act_id=w.s.act_id)
        assert "潮湿" in b.text and "无人声" in b.text
        c = await compose_prompt(u, world_id=w.s.world_id, purpose="cover")
        assert "灰港" in c.text
        with pytest.raises(DomainError):
            await compose_prompt(u, world_id=w.s.world_id, purpose="sfx")
        assert "木门" in (await compose_prompt(u, world_id=w.s.world_id, purpose="sfx", text="木门吱呀")).text


async def _create(w, quoter=None, **kw):
    async with w.env.write() as u:
        job = await create_generation(u, quoter, world_id=w.s.world_id, **kw)
    return job


async def test_generation_end_to_end(tmp_path):  # AC-MED-07
    w = await make_world(tmp_path)
    q = FakeQuoter()
    async with w.env.write() as u:
        sty = await create_style_preset(
            u, w.s.world_id, name="胶片", model="test:image", options={"size": "512x512"}, negative="文字"
        )
    async with w.env.read() as u:
        quote = await quote_generation(u, q, world_id=w.s.world_id, purpose="portrait", count=2, style_preset_id=sty.id)
    assert quote["lines"][0]["model"] == "test:image" and q.calls[0][1] == {"size": "512x512"}
    job = await _create(
        w,
        q,
        purpose="portrait",
        prompt={"text": "周衡的画像"},
        count=2,
        style_preset_id=sty.id,
        bind_to={"entity_id": w.s.entity_ids["周衡"]},
    )
    assert job.status == "queued" and job.quote["total_usd_micros"] == 0
    gw = FakeMediaGateway()
    ticks = iter(range(0, 100, 1))
    out = await run_generation(
        w.repos,
        gw,
        w.blobs,
        w.probe,
        job_id=job.id,
        transaction=w.transaction,
        config=MediaConfig(progress_interval_s=5),
        monotonic=lambda: float(next(ticks)),
    )
    assert out.status == "succeeded" and len(out.output_asset_ids) == 2 and out.usage["units"] == 2
    req = gw.calls[0]
    assert req.ctx.job_id == job.id and req.ctx.world_id == w.s.world_id and req.ctx.model_override == "test:image"
    assert req.options == {"size": "512x512"} and req.prompt.negative == "文字"
    assert req.ctx.entity_id == w.s.entity_ids["周衡"]
    async with w.env.read() as u:
        assets = await u.media_assets.by_ids(out.output_asset_ids)
        assert all(a.provenance.kind == "generated" and a.provenance.generation_id == job.id for a in assets)
        assert all(a.provenance.prompt_snapshot.text == "周衡的画像" for a in assets)
        assert {a.provenance.prompt_snapshot.style_preset_name for a in assets} == {"胶片"}
        assert all(a.role == "portrait" and a.kind == "image" for a in assets)
        assert (await u.entities.get(w.s.entity_ids["周衡"])).avatar_ref is None  # 画像不自动覆盖
        assert (await get_generation(u, job.id)).status == "succeeded"
        assert [j.id for j in (await list_generations(u, w.s.world_id)).items] == [job.id]
    with pytest.raises(DomainError) as e:
        async with w.env.write() as u:
            await update_asset_meta(u, out.output_asset_ids[0], {"provenance": {"kind": "uploaded"}})
    assert e.value.code == ErrorCode.E_IMMUTABLE
    names = [e.name for e in w.env.events]
    assert names.count("generation.succeeded") == 1 and names.count("media.created") == 2
    # 节流：3 次进度回调 tick 0,1,2 → interval 5s → 只记 1 次 running 进度（外加 submitted）
    prog = [e for e in w.env.events if e.name == "generation.progress" and e.stage == "rendering"]
    assert len(prog) == 1
    # 幂等
    assert (
        await run_generation(w.repos, gw, w.blobs, w.probe, job_id=job.id, transaction=w.transaction)
    ).status == "succeeded"
    assert len(gw.calls) == 1


async def test_generation_auto_bind_single_output(tmp_path):
    w = await make_world(tmp_path)
    job = await _create(
        w,
        purpose="scene",
        prompt={"text": "酒馆"},
        count=1,
        bind_to={"target": {"kind": "act", "id": w.s.act_id}, "slot": "scene"},
    )
    out = await run_generation(w.repos, FakeMediaGateway(), w.blobs, w.probe, job_id=job.id, transaction=w.transaction)
    async with w.env.read() as u:
        bs = await u.media_bindings.for_target(__import__("fireside_media").Target(kind="act", id=w.s.act_id))
    assert [b.asset_id for b in bs] == list(out.output_asset_ids)


async def test_generation_failure_and_partial(tmp_path):
    w = await make_world(tmp_path)
    from fireside_kernel.errors import ProviderError

    job = await _create(w, purpose="cover", prompt={"text": "封面"})
    err = ProviderError(ErrorCode.E_PROVIDER_REJECTED, "拒绝", provider="test", reason="content_policy")
    out = await run_generation(
        w.repos, FakeMediaGateway(fail=err), w.blobs, w.probe, job_id=job.id, transaction=w.transaction
    )
    assert out.status == "failed" and out.error.code == "E_PROVIDER_REJECTED" and out.error.reason == "content_policy"
    job2 = await _create(w, purpose="cover", prompt={"text": "封面2"}, count=3)
    out2 = await run_generation(
        w.repos, FakeMediaGateway(outputs=1), w.blobs, w.probe, job_id=job2.id, transaction=w.transaction
    )
    assert out2.status == "succeeded" and len(out2.output_asset_ids) == 1 and out2.usage["filtered"] == 2
    assert out2.error is None


async def test_cancel_while_running_discards_outputs(tmp_path):
    w = await make_world(tmp_path)
    job = await _create(w, purpose="cover", prompt={"text": "封面"})

    async def cancel_midway(req):
        async with w.env.write() as u:
            await cancel_generation(u, job.id)

    out = await run_generation(
        w.repos, FakeMediaGateway(on_generate=cancel_midway), w.blobs, w.probe, job_id=job.id, transaction=w.transaction
    )
    assert out.status == "cancelled" and out.output_asset_ids == ()
    async with w.env.write() as u:
        assert (await u.media_assets.list(w.s.world_id)).items == []
        rep = await gc_blobs(u, w.blobs, dry_run=False)  # 产物 blob 成为孤儿
    assert rep.orphans == 1


async def test_policy_limits_and_recovery(tmp_path):  # T-MED-12 / AC-MED-08
    w = await make_world(tmp_path)
    with pytest.raises(DomainError) as e:
        async with w.env.write() as u:
            await create_generation(
                u,
                None,
                world_id=w.s.world_id,
                purpose="cover",
                prompt={"text": "x"},
                config=MediaConfig(generation_enabled=False),
            )
    assert e.value.code == ErrorCode.E_MEDIA_POLICY and e.value.http_status == 403
    async with w.env.write() as u:  # 上传不受影响
        await upload_asset(u, w.blobs, w.probe, None, world_id=w.s.world_id, data=png_bytes())
    j1 = await _create(w, purpose="cover", prompt={"text": "a"})
    j2 = await _create(w, purpose="cover", prompt={"text": "b"})
    with pytest.raises(DomainError) as e:
        async with w.env.write() as u:
            await create_generation(u, None, world_id=w.s.world_id, purpose="cover", prompt={"text": "c"})
    assert e.value.code == ErrorCode.E_RUN_ACTIVE
    async with w.env.write() as u:  # 模拟进程在运行中崩溃
        await u.generations.update((await u.generations.get(j1.id)).start(u.clock.now()))
    w.blobs.put(png_bytes((9, 9, 9)), mime="image/png")  # 崩溃前已写入的产物
    async with w.env.write() as u:
        assert sorted(await recover_interrupted(u)) == sorted([j1.id, j2.id])
    async with w.env.write() as u:
        j = await get_generation(u, j1.id)
        assert j.status == "failed" and j.error.code == "E_INTERRUPTED"
        rep = await gc_blobs(u, w.blobs, dry_run=True)
        assert rep.orphans == 1
        await gc_blobs(u, w.blobs, dry_run=False)
        assert (await gc_blobs(u, w.blobs)).orphans == 0
    with pytest.raises(DomainError):
        async with w.env.write() as u:
            await cancel_generation(u, j1.id)  # 已结束
    with pytest.raises(DomainError) as e:
        async with w.env.write() as u:
            await create_generation(
                u,
                None,
                world_id=w.s.world_id,
                purpose="portrait",
                prompt={"text": "x"},
                bind_to={"target": {"kind": "entity", "id": w.s.entity_ids["张三"]}, "slot": "gallery"},
            )
    assert e.value.code == ErrorCode.E_VALIDATION
