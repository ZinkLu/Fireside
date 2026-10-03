"""主题生成、输入边界、独立快照、并发保护与私密内容隔离。"""

from dataclasses import replace
import pytest
from fireside_channel.domain.model import Author, Content, Event
from fireside_kernel.errors import PreconditionFailed
from fireside_kernel.ids import new_event_id
from fireside_store import transaction_scope
from fireside_store.orm.session import close_current_session
from fireside_store.testing import make_env, seed
from fireside_theme import ThemeSpec
from fireside_theme.application import ThemeService
from fireside_theme.domain.generation import FAMILIES, family_spec, generate_spec
from fireside_theme.domain.model import ThemeContext
from pydantic import ValidationError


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
    env = await make_env(tmp_path)
    s = await seed(env)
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


async def test_generation_context_excludes_restricted_events(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    try:
        original = await env.repos.theme_contexts.get(s.channel_id)
        seats = tuple([s.driver_seat_id, *s.seat_ids.values()])
        seat_id = next(iter(s.seat_ids.values()))
        async with transaction_scope():
            for seq, kind, text, audience, author in (
                (1, "inner_monologue", "机密星云", (seat_id,), Author.seat(seat_id)),
                (2, "speech", "不公开的森林", (s.driver_seat_id, seat_id), Author.seat(seat_id)),
                (3, "narration", "海港的雨落下", seats, Author.driver()),
            ):
                await env.repos.events.add(
                    Event(
                        id=new_event_id(),
                        channel_id=s.channel_id,
                        act_id=s.act_id,
                        sub_channel_id=None,
                        seq=seq,
                        kind=kind,
                        author=author,
                        content=Content(text=text),
                        audience_seat_ids=audience,
                        created_at=env.clock.now(),
                    )
                )
        context = await env.repos.theme_contexts.get(s.channel_id)
        assert context.public_story == "海港的雨落下" and context.title == original.title
        svc = await env.load(ThemeService)
        async with transaction_scope():
            theme = await svc.ensure(s.channel_id)
        assert "机密" not in theme.spec.model_dump_json()
    finally:
        await close_current_session()
        await env.db.dispose()
