"""import 测试共用夹具。"""

from __future__ import annotations

from typing import Any

import pytest
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_channel.domain.ports import ActCastProvider, EntityProbe
from fireside_export import (
    ArtifactStore,
    ExchangeSchemaValidator,
    ExportOptions,
    ExportService,
    ExportTarget,
    RendererRegistry,
)
from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
from fireside_rehearsal.domain.model import ActRecord, Direction
from fireside_store.files.artifacts import LocalArtifactStore
from fireside_store.testing import make_env, seed
from fireside_timeline.application import TimelineService
from fireside_world.application import FactService

from fireside_import import (
    ActRecordWriter,
    ExchangeSchema,
    Extractor,
    ImportConfig,
    RulebookExtraction,
)


async def exported_module(env: Any) -> tuple[Any, Any, dict]:
    """灰港：首幕定稿且"李四在城南酒馆"被演出终止；返回 (env, seeded, module 交换文档)。"""
    sd = await seed(env)
    cp = await env.load(RepoCastProvider)
    async with env.write():
        e = await (await env.load(ChannelEventService)).append_event(
            cp,
            channel_id=sd.channel_id,
            act_id=sd.act_id,
            kind="action",
            author=Author.seat(sd.seat_ids["周衡"]),
            content=Content(text="把李四推出了酒馆。"),
        )
        await (await env.load(FactService)).terminate_fact(
            sd.fact_ids["位置"], act_id=sd.act_id, cause="event", cause_ref=e.id
        )
        await (await env.load(TimelineService)).commit_apply(sd.act_id)
    exports = await env.load(ExportService)
    async with env.read():
        doc = (
            await exports.build_document(
                kind="module",
                target=ExportTarget(world_id=sd.world_id),
                fmt="json",
                options=ExportOptions(),
                export_id="exp_roundtrip",
            )
        ).doc
    return env, sd, doc


class FakeExtractor:
    """按块内容给出抽取结果；``fail_on`` 中的块号抛受限输出失败；记录每次调用的块。"""

    def __init__(self, *, fail_on: set[int] = frozenset(), unavailable_on: set[int] = frozenset()) -> None:
        self.calls: list[str] = []
        self.fail_on = set(fail_on)
        self.unavailable_on = set(unavailable_on)

    async def extract_rulebook(self, chunk_text: str, ctx: Any) -> RulebookExtraction:
        n = len(self.calls)
        self.calls.append(chunk_text)
        if n in self.unavailable_on:
            self.unavailable_on.discard(n)
            raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "提供方暂时不可用", provider="fake")
        if n in self.fail_on:
            raise ProviderError(ErrorCode.E_MODEL_OUTPUT_INVALID, "输出不合法", provider="fake")
        head = chunk_text.splitlines()[0]
        return RulebookExtraction.model_validate(
            {
                "entities": [
                    {"kind": "place", "name": "雾郡", "summary": "北方的郡"},
                    {"kind": "character", "name": "守卫", "summary": "门口的守卫"},
                ],
                "facts": [
                    {"statement": f"规则：{head}", "tags": ["规则"], "source_span": {"start": 0, "end": 5}},
                    {
                        "statement": "守卫位于雾郡",
                        "structured": {"subject_name": "守卫", "predicate": "located_in", "object_name": "雾郡"},
                    },
                ],
            }
        )

    async def split_scenes(self, text):  # noqa: ANN001
        return []

    async def extract_scene(self, scene_text, ctx):  # noqa: ANN001
        raise NotImplementedError


class RecordWriter:
    """``ActRecordWriter`` 替身：直接写 ``act_records``（数据属 rehearsal）。"""

    def __init__(self, repos: Any) -> None:
        self.repos = repos

    async def write(self, act_id, *, direction_text, present_seat_ids):  # noqa: ANN001
        await self.repos.act_records.save(
            ActRecord(
                act_id=act_id,
                kind="rehearsal",
                direction=Direction(text=direction_text, granularity="scene"),
                present_seat_ids=tuple(present_seat_ids),
            )
        )


async def bind_import_deps(e: Any, tmp_path: Any) -> None:
    """导入 Service 的非仓储依赖：缺省抽取替身、交换 schema、配置、剧本导入的幕内容 / 在场 / 实体探针，以及导出（往返用）。"""
    c = e.container
    c.bind_instance(Extractor, FakeExtractor())
    c.bind_instance(ExchangeSchema, ExchangeSchemaValidator())
    c.bind_instance(ImportConfig, ImportConfig(load_entry_points=False))
    c.bind_instance(ActRecordWriter, RecordWriter(e.repos))
    c.bind_instance(ActCastProvider, await e.load(RepoCastProvider))
    c.bind_instance(EntityProbe, await e.load(RepoEntityProbe))
    c.bind_instance(ArtifactStore, LocalArtifactStore(tmp_path / "exports"))
    c.bind_instance(RendererRegistry, RendererRegistry.default(load_entry_points=False))


@pytest.fixture
async def env(tmp_path: Any) -> Any:
    e = await make_env(tmp_path)
    await bind_import_deps(e, tmp_path)
    yield e
    await e.db.dispose()


@pytest.fixture
async def module_doc(env: Any) -> tuple[Any, Any, dict]:
    return await exported_module(env)


@pytest.fixture
def extractor_cls() -> type[FakeExtractor]:
    return FakeExtractor
