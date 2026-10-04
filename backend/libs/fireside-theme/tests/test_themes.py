"""主题生成、输入边界、独立快照与并发保护。

故事素材来自 ``ThemeContextSource``（实现在组合层，私密内容的隔离由 channel 的可见性查询保证，
见 channel 包与 server 的集成测试）；这里用假的素材来源，只测主题自身的规则。
"""

from dataclasses import replace

import pytest
from fireside_kernel.errors import NotFound, PreconditionFailed
from fireside_store import transaction_scope
from fireside_store.orm.session import close_current_session
from fireside_store.testing import make_env, seed
from fireside_theme import ThemeContextSource, ThemeSpec
from fireside_theme.application import ThemeService
from fireside_theme.domain.generation import FAMILIES, family_spec, generate_spec
from fireside_theme.domain.model import ThemeContext
from pydantic import ValidationError


class FakeContexts:
    """按故事 id 给出固定素材；不认识的故事返回 None（等同故事不存在）。"""

    def __init__(self, **contexts: ThemeContext) -> None:
        self.contexts = contexts
        self.calls: list[str] = []

    async def get(self, channel_id: str) -> ThemeContext | None:
        self.calls.append(channel_id)
        return self.contexts.get(channel_id)


async def _env_with_contexts(tmp_path, **story):
    env = await make_env(tmp_path)
    s = await seed(env)
    contexts = FakeContexts(**{s.channel_id: ThemeContext(channel_id=s.channel_id, title="灰港", **story)})
    env.container.bind_instance(ThemeContextSource, contexts)
    return env, s, contexts


def test_generation_is_deterministic_and_uses_story_context():
    context = ThemeContext(channel_id="one", title="深海", world_description="海港的雨夜")
    assert generate_spec(context) == generate_spec(replace(context, channel_id="other"))
    assert generate_spec(context) != generate_spec(replace(context, public_story="森林树木" * 30))
    for family in FAMILIES:
        value = family_spec(family)
        assert value.version == 1 and value.light != value.dark
        assert ThemeSpec.model_validate_json(value.model_dump_json()) == value


@pytest.mark.parametrize(
    "mutation",
    [
        lambda spec: spec.update(css="body {display:none}"),
        lambda spec: spec["light"].update(accent="url(https://example.com/tracker)"),
        lambda spec: spec["background"].update(opacity=1.1),
        lambda spec: spec["background"].update(angle=-1),
        lambda spec: spec["background"].update(kind="image"),
        lambda spec: spec.update(version=2),
        lambda spec: spec["dark"].update(accent_text="#fff"),
    ],
)
def test_spec_rejects_css_urls_unknown_fields_and_invalid_ranges(mutation):
    spec = family_spec(FAMILIES[0]).model_dump()
    mutation(spec)
    with pytest.raises(ValidationError):
        ThemeSpec.model_validate(spec)


async def test_templates_are_idempotent_and_story_snapshots_survive_reload(tmp_path):
    env, s, _ = await _env_with_contexts(tmp_path, world_description="雾中的港口小城")
    svc = await env.load(ThemeService)
    try:
        async with transaction_scope():
            await svc.seed_templates()
            await svc.seed_templates()
            original = await svc.ensure(s.channel_id)
            assert await svc.ensure(s.channel_id) == original
            templates = await svc.list_templates()
            assert len(templates) == len(FAMILIES)
            applied = await svc.apply(s.channel_id, template_id=templates[0].id, expected_revision=1)
            assert applied.source == "template" and applied.revision == 2
            edited_spec = applied.spec.model_copy(update={"radius": "square"})
            edited = await svc.update(s.channel_id, name="我的主题", spec=edited_spec, expected_revision=2)
            shared = await svc.create_template(name="共享主题", description="可复用的主题", spec=edited.spec)
            assert shared.builtin is False
        await close_current_session()
        assert await svc.get(s.channel_id) == edited
        assert (await env.repos.theme_templates.get(templates[0].id)).spec == templates[0].spec
        assert shared.spec == edited.spec
        with pytest.raises(PreconditionFailed) as conflict:
            async with transaction_scope():
                await svc.update(s.channel_id, name="过时编辑", spec=original.spec, expected_revision=1)
        assert conflict.value.code == "E_THEME_CONFLICT"
        await close_current_session()
        assert (await svc.get(s.channel_id)).name == "我的主题"
        async with transaction_scope():
            generated = await svc.generate(s.channel_id, expected_revision=3)
        assert generated.source == "generated" and generated.template_id is None and generated.revision == 4
    finally:
        await close_current_session()
        await env.db.dispose()


async def test_story_theme_is_generated_from_its_context_and_missing_story_is_not_found(tmp_path):
    env, s, contexts = await _env_with_contexts(tmp_path, world_description="海港的雨夜", public_story="雨落在码头")
    svc = await env.load(ThemeService)
    try:
        async with transaction_scope():
            theme = await svc.ensure(s.channel_id)
        expected_name, expected_spec = generate_spec(contexts.contexts[s.channel_id])
        assert (theme.name, theme.spec) == (expected_name, expected_spec) and theme.source == "generated"
        assert contexts.calls == [s.channel_id]
        async with transaction_scope():
            assert await svc.ensure(s.channel_id) == theme  # 已有主题不再读素材、不被覆盖
        assert contexts.calls == [s.channel_id]
        with pytest.raises(NotFound):
            async with transaction_scope():
                await svc.ensure("chn_missing")
    finally:
        await close_current_session()
        await env.db.dispose()
