"""import 测试共用夹具。"""

from __future__ import annotations

from typing import Any

import pytest
from fireside_channel.application.events import append_event
from fireside_channel.domain.model import Author, Content
from fireside_export import ExchangeSchemaValidator, ExportOptions, ExportTarget, build_document
from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_rehearsal.application.cast import RepoCastProvider
from fireside_store.testing import make_env, seed
from fireside_timeline.application import service as tl
from fireside_world.application import facts

from fireside_import import RulebookExtraction


async def exported_module(env: Any) -> tuple[Any, Any, dict]:
    """灰港：首幕定稿且"李四在城南酒馆"被演出终止；返回 (env, seeded, module 交换文档)。"""
    sd = await seed(env)
    async with env.write() as u:
        e = await append_event(
            u,
            RepoCastProvider(u),
            channel_id=sd.channel_id,
            act_id=sd.act_id,
            kind="action",
            author=Author.seat(sd.seat_ids["周衡"]),
            content=Content(text="把李四推出了酒馆。"),
        )
        await facts.terminate_fact(u, sd.fact_ids["位置"], act_id=sd.act_id, cause="event", cause_ref=e.id)
        await tl.commit_apply(u, sd.act_id)
    async with env.read() as u:
        doc = (
            await build_document(
                u,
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


@pytest.fixture
def schema() -> ExchangeSchemaValidator:
    return ExchangeSchemaValidator()


@pytest.fixture
async def env(tmp_path: Any) -> Any:
    e = await make_env(tmp_path)
    yield e
    await e.db.dispose()


@pytest.fixture
async def module_doc(env: Any) -> tuple[Any, Any, dict]:
    return await exported_module(env)


@pytest.fixture
def extractor_cls() -> type[FakeExtractor]:
    return FakeExtractor
