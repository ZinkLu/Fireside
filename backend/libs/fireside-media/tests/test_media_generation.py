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


def _secret_trait(w):
    with w.env.uow() as u:
        from fireside_kernel.triple import Triple

        zh = w.s.entity_ids["周衡"]
        entities.update_entity(
            u, zh, summary="灰港的账房先生", attributes={"appearance": "瘦高，戴圆框眼镜", "secret_plan": "不该出现"}
        )
        common = facts.create_handwritten_fact(
            u,
            w.s.world_id,
            statement="周衡总穿一件旧灰长衫",
            structured=Triple(subject=zh, predicate="has_trait", object={"literal": "旧灰长衫"}),
        )
        secret = facts.create_handwritten_fact(
            u,
            w.s.world_id,
            statement="周衡左手有一道刀疤（秘密）",
            structured=Triple(subject=zh, predicate="has_trait", object={"literal": "刀疤"}),
            knowledge=Knowledge(scope="secret", known_by=(zh,)),
        )
        u.commit()
    return common.id, secret.id


def test_compose_prompt_no_llm_and_no_secrets(tmp_path):  # AC-MED-06
    w = make_world(tmp_path)
    common_id, secret_id = _secret_trait(w)
    forbidden = FakeTextGateway(forbid=True)
    with w.env.uow() as u:
        create_style_preset(
            u,
            w.s.world_id,
            name="水墨",
            prompt_prefix="水墨画风",
            prompt_suffix="留白",
            negative="现代建筑",
            is_default=True,
        )
        u.commit()
    with w.env.uow(readonly=True) as u:
        d = compose_prompt(
            u, world_id=w.s.world_id, purpose="portrait", entity_id=w.s.entity_ids["周衡"], gateway=forbidden
        )
    assert d.llm_calls == 0 and not d.polished and forbidden.calls == []
    assert "周衡" in d.text and "旧灰长衫" in d.text and "瘦高" in d.text
    assert "刀疤" not in d.text and "不该出现" not in d.text and "签字人" not in d.text
    assert d.text.startswith("水墨画风") and d.text.endswith("留白。") and d.negative == "现代建筑"
    assert d.sources.fact_ids == (common_id,) and d.sources.entity_ids == (w.s.entity_ids["周衡"],)
    # 作者显式勾选秘密 fact
    with w.env.uow(readonly=True) as u:
        d2 = compose_prompt(
            u, world_id=w.s.world_id, purpose="portrait", entity_id=w.s.entity_ids["周衡"], include_fact_ids=[secret_id]
        )
    assert "刀疤" in d2.text and secret_id in d2.sources.fact_ids
    # polish=true：恰 1 次 media_prompt
    gw = FakeTextGateway()
    with w.env.uow(readonly=True) as u:
        d3 = compose_prompt(
            u, world_id=w.s.world_id, purpose="portrait", entity_id=w.s.entity_ids["周衡"], polish=True, gateway=gw
        )
    assert len(gw.calls) == 1 and str(gw.calls[0][0]) == "media_prompt" and gw.calls[0][2].world_id == w.s.world_id
    assert d3.polished and d3.llm_calls == 1 and d3.text.startswith("润色后")


def test_compose_scene_and_audio(tmp_path):
    w = make_world(tmp_path)
    from fireside_timeline.application import service as tl
    from fireside_timeline.domain.model import Scene

    with w.env.uow() as u:
        tl.update_draft_meta(u, w.s.act_id, scene=Scene(place="城南酒馆", time="雨夜"))
        u.commit()
    with w.env.uow(readonly=True) as u:
        d = compose_prompt(u, world_id=w.s.world_id, purpose="scene", act_id=w.s.act_id)
        assert "城南酒馆" in d.text and "张三" in d.text and d.sources.act_id == w.s.act_id
        assert w.s.entity_ids["酒馆"] in d.sources.entity_ids
        assert "签字人" not in d.text
        b = compose_prompt(u, world_id=w.s.world_id, purpose="bgm", act_id=w.s.act_id)
        assert "潮湿" in b.text and "无人声" in b.text
        c = compose_prompt(u, world_id=w.s.world_id, purpose="cover")
        assert "灰港" in c.text
        with pytest.raises(DomainError):
            compose_prompt(u, world_id=w.s.world_id, purpose="sfx")
        assert "木门" in compose_prompt(u, world_id=w.s.world_id, purpose="sfx", text="木门吱呀").text


def _create(w, quoter=None, **kw):
    with w.env.uow() as u:
        job = create_generation(u, quoter, world_id=w.s.world_id, **kw)
        u.commit()
    return job


def test_generation_end_to_end(tmp_path):  # AC-MED-07
    w = make_world(tmp_path)
    q = FakeQuoter()
    with w.env.uow() as u:
        sty = create_style_preset(
            u, w.s.world_id, name="胶片", model="test:image", options={"size": "512x512"}, negative="文字"
        )
        u.commit()
    with w.env.uow(readonly=True) as u:
        quote = quote_generation(u, q, world_id=w.s.world_id, purpose="portrait", count=2, style_preset_id=sty.id)
    assert quote["lines"][0]["model"] == "test:image" and q.calls[0][1] == {"size": "512x512"}
    job = _create(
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
    out = run_generation(
        w.env.uow,
        gw,
        w.blobs,
        w.probe,
        job_id=job.id,
        config=MediaConfig(progress_interval_s=5),
        monotonic=lambda: float(next(ticks)),
    )
    assert out.status == "succeeded" and len(out.output_asset_ids) == 2 and out.usage["units"] == 2
    req = gw.calls[0]
    assert req.ctx.job_id == job.id and req.ctx.world_id == w.s.world_id and req.ctx.model_override == "test:image"
    assert req.options == {"size": "512x512"} and req.prompt.negative == "文字"
    assert req.ctx.entity_id == w.s.entity_ids["周衡"]
    with w.env.uow(readonly=True) as u:
        assets = u.media_assets.by_ids(out.output_asset_ids)
        assert all(a.provenance.kind == "generated" and a.provenance.generation_id == job.id for a in assets)
        assert all(a.provenance.prompt_snapshot.text == "周衡的画像" for a in assets)
        assert {a.provenance.prompt_snapshot.style_preset_name for a in assets} == {"胶片"}
        assert all(a.role == "portrait" and a.kind == "image" for a in assets)
        assert u.entities.get(w.s.entity_ids["周衡"]).avatar_ref is None  # 画像不自动覆盖
        assert get_generation(u, job.id).status == "succeeded"
        assert [j.id for j in list_generations(u, w.s.world_id).items] == [job.id]
    with w.env.uow() as u, pytest.raises(DomainError) as e:
        update_asset_meta(u, out.output_asset_ids[0], {"provenance": {"kind": "uploaded"}})
    assert e.value.code == ErrorCode.E_IMMUTABLE
    names = [e.name for e in w.env.events]
    assert names.count("generation.succeeded") == 1 and names.count("media.created") == 2
    # 节流：3 次进度回调 tick 0,1,2 → interval 5s → 只记 1 次 running 进度（外加 submitted）
    prog = [e for e in w.env.events if e.name == "generation.progress" and e.stage == "rendering"]
    assert len(prog) == 1
    # 幂等
    assert run_generation(w.env.uow, gw, w.blobs, w.probe, job_id=job.id).status == "succeeded"
    assert len(gw.calls) == 1


def test_generation_auto_bind_single_output(tmp_path):
    w = make_world(tmp_path)
    job = _create(
        w,
        purpose="scene",
        prompt={"text": "酒馆"},
        count=1,
        bind_to={"target": {"kind": "act", "id": w.s.act_id}, "slot": "scene"},
    )
    out = run_generation(w.env.uow, FakeMediaGateway(), w.blobs, w.probe, job_id=job.id)
    with w.env.uow(readonly=True) as u:
        bs = u.media_bindings.for_target(__import__("fireside_media").Target(kind="act", id=w.s.act_id))
    assert [b.asset_id for b in bs] == list(out.output_asset_ids)


def test_generation_failure_and_partial(tmp_path):
    w = make_world(tmp_path)
    from fireside_kernel.errors import ProviderError

    job = _create(w, purpose="cover", prompt={"text": "封面"})
    err = ProviderError(ErrorCode.E_PROVIDER_REJECTED, "拒绝", provider="test", reason="content_policy")
    out = run_generation(w.env.uow, FakeMediaGateway(fail=err), w.blobs, w.probe, job_id=job.id)
    assert out.status == "failed" and out.error.code == "E_PROVIDER_REJECTED" and out.error.reason == "content_policy"
    job2 = _create(w, purpose="cover", prompt={"text": "封面2"}, count=3)
    out2 = run_generation(w.env.uow, FakeMediaGateway(outputs=1), w.blobs, w.probe, job_id=job2.id)
    assert out2.status == "succeeded" and len(out2.output_asset_ids) == 1 and out2.usage["filtered"] == 2
    assert out2.error is None


def test_cancel_while_running_discards_outputs(tmp_path):
    w = make_world(tmp_path)
    job = _create(w, purpose="cover", prompt={"text": "封面"})

    def cancel_midway(req):
        with w.env.uow() as u:
            cancel_generation(u, job.id)
            u.commit()

    out = run_generation(w.env.uow, FakeMediaGateway(on_generate=cancel_midway), w.blobs, w.probe, job_id=job.id)
    assert out.status == "cancelled" and out.output_asset_ids == ()
    with w.env.uow() as u:
        assert u.media_assets.list(w.s.world_id).items == []
        rep = gc_blobs(u, w.blobs, dry_run=False)  # 产物 blob 成为孤儿
    assert rep.orphans == 1


def test_policy_limits_and_recovery(tmp_path):  # T-MED-12 / AC-MED-08
    w = make_world(tmp_path)
    with w.env.uow() as u, pytest.raises(DomainError) as e:
        create_generation(
            u,
            None,
            world_id=w.s.world_id,
            purpose="cover",
            prompt={"text": "x"},
            config=MediaConfig(generation_enabled=False),
        )
    assert e.value.code == ErrorCode.E_MEDIA_POLICY and e.value.http_status == 403
    with w.env.uow() as u:  # 上传不受影响
        upload_asset(u, w.blobs, w.probe, None, world_id=w.s.world_id, data=png_bytes())
        u.commit()
    j1 = _create(w, purpose="cover", prompt={"text": "a"})
    j2 = _create(w, purpose="cover", prompt={"text": "b"})
    with w.env.uow() as u, pytest.raises(DomainError) as e:
        create_generation(u, None, world_id=w.s.world_id, purpose="cover", prompt={"text": "c"})
    assert e.value.code == ErrorCode.E_RUN_ACTIVE
    with w.env.uow() as u:  # 模拟进程在运行中崩溃
        u.generations.update(u.generations.get(j1.id).start(u.clock.now()))
        u.commit()
    w.blobs.put(png_bytes((9, 9, 9)), mime="image/png")  # 崩溃前已写入的产物
    with w.env.uow() as u:
        assert sorted(recover_interrupted(u)) == sorted([j1.id, j2.id])
        u.commit()
    with w.env.uow() as u:
        j = get_generation(u, j1.id)
        assert j.status == "failed" and j.error.code == "E_INTERRUPTED"
        rep = gc_blobs(u, w.blobs, dry_run=True)
        assert rep.orphans == 1
        gc_blobs(u, w.blobs, dry_run=False)
        assert gc_blobs(u, w.blobs).orphans == 0
    with w.env.uow() as u, pytest.raises(DomainError):
        cancel_generation(u, j1.id)  # 已结束
    with w.env.uow() as u, pytest.raises(DomainError) as e:
        create_generation(
            u,
            None,
            world_id=w.s.world_id,
            purpose="portrait",
            prompt={"text": "x"},
            bind_to={"target": {"kind": "entity", "id": w.s.entity_ids["张三"]}, "slot": "gallery"},
        )
    assert e.value.code == ErrorCode.E_VALIDATION
