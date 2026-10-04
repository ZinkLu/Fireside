"""故事主题 HTTP 全流程、共享模板、输入校验、客人权限与并发冲突。"""

import pytest

API = "/api/v1"


def create_channel(client, title="海港", **kwargs):
    world = client.post(f"{API}/worlds", json={"name": "主题测试", "description": "雾中的海港"}).json()
    response = client.post(f"{API}/channels", json={"world_id": world["id"], "title": title, **kwargs})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_new_stories_have_saved_generated_themes_and_can_share_a_template(client):
    channel_id = create_channel(client)
    response = client.get(f"{API}/channels/{channel_id}/theme")
    assert response.status_code == 200, response.text
    theme = response.json()
    assert theme["source"] == "generated" and theme["revision"] == 1
    assert response.headers["X-LLM-Calls"] == "0"
    templates = client.get(f"{API}/themes/templates").json()
    assert len(templates) == 5 and all(t["builtin"] for t in templates)
    updated_spec = theme["spec"]
    updated_spec["light"]["accent"] = "#884433"
    update = client.put(
        f"{API}/channels/{channel_id}/theme", json={"name": "自定义", "spec": updated_spec, "expected_revision": 1}
    )
    assert update.status_code == 200, update.text
    edited = update.json()
    assert edited["source"] == "custom" and edited["revision"] == 2
    shared = client.post(
        f"{API}/themes/templates", json={"name": "共享配色", "description": "暖色", "spec": edited["spec"]}
    )
    assert shared.status_code == 201, shared.text
    other = create_channel(client, theme_template_id=shared.json()["id"])
    copied = client.get(f"{API}/channels/{other}/theme").json()
    assert copied["source"] == "template" and copied["spec"] == edited["spec"]
    generated = client.post(f"{API}/channels/{channel_id}/theme/generate", json={"expected_revision": 2})
    assert generated.status_code == 200, generated.text
    assert generated.json()["source"] == "generated" and generated.headers["X-LLM-Calls"] == "0"
    assert client.get(f"{API}/channels/{other}/theme").json() == copied
    assert all("public_story" not in t for t in client.get(f"{API}/themes/templates").json())


@pytest.mark.parametrize("operation", ["update", "generate", "apply"])
def test_stale_revision_never_overwrites_theme(client, operation):
    channel_id = create_channel(client)
    path = f"{API}/channels/{channel_id}/theme"
    theme = client.get(path).json()
    assert client.post(path + "/generate", json={"expected_revision": 1}).status_code == 200
    if operation == "update":
        response = client.put(path, json={"name": "旧的编辑", "spec": theme["spec"], "expected_revision": 1})
    elif operation == "apply":
        response = client.post(path + "/apply", json={"template_id": "theme_builtin_forest", "expected_revision": 1})
    else:
        response = client.post(path + "/generate", json={"expected_revision": 1})
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "E_THEME_CONFLICT" and client.get(path).json()["revision"] == 2


def test_theme_input_and_template_creation_are_validated(client):
    channel_id = create_channel(client)
    path = f"{API}/channels/{channel_id}/theme"
    theme = client.get(path).json()
    spec = theme["spec"]
    spec["background"]["color"] = "url(https://example.com)"
    assert client.put(path, json={"name": "颜色", "spec": spec, "expected_revision": 1}).status_code == 400
    assert client.post(path + "/generate", json={}).status_code == 400
    assert client.get(path).json()["revision"] == 1
    assert client.get(f"{API}/channels/missing/theme").status_code == 404


def test_guest_theme_access_is_bound_to_own_story_and_read_only(client):
    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    seats = client.get(f"{API}/channels/{sample['channel_id']}/seats").json()
    seat = next(s for s in seats if s["role"] == "character")
    invitation = client.post(f"{API}/channels/{sample['channel_id']}/invites", json={"seat_id": seat["id"]}).json()
    token = invitation["url"].rsplit("/", 1)[-1]
    claim = client.post(f"{API}/invites/{token}/claim", json={"display_name": "客人"}).json()
    headers = {"Authorization": f"Bearer {claim['token']}"}
    path = f"{API}/channels/{sample['channel_id']}/theme"
    own = client.get(path, headers=headers)
    assert own.status_code == 200, own.text
    assert client.get(f"{API}/themes/templates", headers=headers).status_code == 403
    assert (
        client.post(
            f"{API}/themes/templates", json={"name": "x", "spec": own.json()["spec"]}, headers=headers
        ).status_code
        == 403
    )
    assert (
        client.put(
            path, json={"name": "x", "spec": own.json()["spec"], "expected_revision": 1}, headers=headers
        ).status_code
        == 403
    )
    assert client.post(path + "/generate", json={"expected_revision": 1}, headers=headers).status_code == 403
    assert (
        client.post(
            path + "/apply", json={"template_id": "theme_builtin_forest", "expected_revision": 1}, headers=headers
        ).status_code
        == 403
    )
    other_id = create_channel(client, "另一个故事")
    assert client.get(f"{API}/channels/{other_id}/theme", headers=headers).status_code == 403


def test_invalid_template_rolls_back_whole_channel_creation(client):
    world = client.post(f"{API}/worlds", json={"name": "空世界"}).json()
    response = client.post(
        f"{API}/channels", json={"world_id": world["id"], "title": "不应保留", "theme_template_id": "missing_template"}
    )
    assert response.status_code == 404, response.text
    assert client.get(f"{API}/channels", params={"world": world["id"]}).json() == []


def test_existing_story_lazily_initializes_once_under_concurrent_requests(client):
    from concurrent.futures import ThreadPoolExecutor
    from fireside_store import transaction_scope
    from fireside_store.entities.theme import StoryThemeEntity
    from fireside_store.orm.session import get_current_session
    from sqlalchemy import delete

    channel_id = create_channel(client)
    path = f"{API}/channels/{channel_id}/theme"

    async def remove_theme():
        async with transaction_scope():
            await get_current_session().execute(
                delete(StoryThemeEntity).where(StoryThemeEntity.channel_id == channel_id)
            )

    client.portal.call(remove_theme)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: client.get(path), range(4)))
    assert all(response.status_code == 200 for response in results)
    first = results[0].json()
    assert first["revision"] == 1
    assert all(response.json() == first for response in results)
    response = client.put(path, json={"name": "已微调", "spec": first["spec"], "expected_revision": 1})
    assert response.status_code == 200
    assert client.get(path).json()["name"] == "已微调"


def test_theme_context_reads_only_public_story_on_the_canon_line(client):
    """配色素材只取正传上所有席位都看得见的主公屏叙事：内心独白与受限受众的对话都不进入（INV-1）。"""
    from fireside_channel.domain.model import Author, Content, Event
    from fireside_kernel.ids import new_event_id
    from fireside_store import transaction_scope
    from fireside_theme import ThemeContextSource

    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    channel_id, act_id = sample["channel_id"], sample["act_id"]
    seats = client.get(f"{API}/channels/{channel_id}/seats").json()
    everyone = tuple(seat["id"] for seat in seats)
    character = next(seat["id"] for seat in seats if seat["role"] == "character")
    driver = next(seat["id"] for seat in seats if seat["role"] == "driver")

    async def add_events_then_read_context():
        repos, clock = client.container.repos, client.container.clock
        async with transaction_scope():
            start = await repos.events.max_seq(act_id)
            for offset, (kind, text, audience, author) in enumerate(
                (
                    ("inner_monologue", "INNER_SECRET", (character,), Author.seat(character)),
                    ("speech", "RESTRICTED_SPEECH", (driver, character), Author.seat(character)),
                    ("narration", "PUBLIC_NARRATION", everyone, Author.driver()),
                ),
                start=1,
            ):
                await repos.events.add(
                    Event(
                        id=new_event_id(),
                        channel_id=channel_id,
                        act_id=act_id,
                        sub_channel_id=None,
                        seq=start + offset,
                        kind=kind,
                        author=author,
                        content=Content(text=text),
                        audience_seat_ids=audience,
                        created_at=clock.now(),
                    )
                )
        return await (await client.container.resolve(ThemeContextSource)).get(channel_id)

    context = client.portal.call(add_events_then_read_context)
    assert "PUBLIC_NARRATION" in context.public_story
    assert "INNER_SECRET" not in context.public_story and "RESTRICTED_SPEECH" not in context.public_story
    generated = client.post(f"{API}/channels/{channel_id}/theme/generate", json={"expected_revision": 1})
    assert generated.status_code == 200, generated.text
    assert "INNER_SECRET" not in generated.text and "PUBLIC_NARRATION" not in generated.text
