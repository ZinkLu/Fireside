import pytest
from fireside_samples.play import load_play_sample
from fireside_authoring.markdown.module import parse_module_files

API = "/api/v1"


@pytest.mark.parametrize("sample_name", ["spring-pavilion", "sunken-belfry"])
def test_installed_adventure_uses_public_summaries_and_frozen_rules(client, sample_name):
    sample = load_play_sample(sample_name)
    source = parse_module_files(sample.files).content
    install = client.post(f"{API}/play/samples/{sample_name}")
    assert install.status_code == 201, install.text
    version = install.json()["module_version_id"]
    assert client.post(f"{API}/play/samples/{sample_name}").json()["module_version_id"] == version
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()
    seated = {e.id for e, _ in source.seated}
    assert {s["name"]: s["summary"] for s in lobby["seats"]} == {
        e.name: e.summary for e in source.characters if e.id in seated
    }
    assert all(e.body_markdown.strip() not in str(lobby) for e in source.characters)
    workspace = client.get(f"{API}/modules/{install.json()['module_id']}").json()
    docs = client.get(f"{API}/worlds/{workspace['world']['id']}/entities").json()
    if source.front_page_id is None:
        page = next(d for d in docs if d["id"] == workspace["module"]["front_page_id"])
        assert source.seed.strip() in page["body_markdown"]
        assert sample.spec.description in page["body_markdown"]
        docs.remove(page)
    assert {(d["name"], d["doc_type"]) for d in docs} == {(e.name, e.doc_type) for e in source.entities}


def test_spring_pavilion_opens_with_the_inn_picture_and_clears_it_once(client):
    sample = load_play_sample("spring-pavilion")
    source = parse_module_files(sample.files).content
    inn = next(e for e in source.entities if e.avatar_ref == "assets/L01-spring-pavilion-default.png")
    install = client.post(f"{API}/play/samples/spring-pavilion").json()
    workspace = client.get(f"{API}/modules/{install['module_id']}").json()
    docs = client.get(f"{API}/worlds/{workspace['world']['id']}/entities").json()
    place = next(d for d in docs if d["name"] == inn.name)
    page_id = workspace["module"]["front_page_id"]
    opened = client.post(
        f"{API}/module-versions/{install['module_version_id']}/games",
        json={"seats": [{"occupant": "me", "role": "gm"}]},
    )
    assert opened.status_code == 201, opened.text
    base = f"{API}/games/{opened.json()['id']}"

    refused = client.post(base + "/scene", json={"place": page_id})
    assert refused.status_code == 400 and "location document" in refused.json()["detail"]
    scene = client.post(base + "/scene", json={"title": inn.name, "place": place["id"]})
    assert scene.is_success, scene.text
    assert scene.json()["scene_place"] == place["id"]
    assert scene.json()["images"][place["id"]]["key"]
    assert page_id not in scene.json()["images"]

    # The human route shares the same no-op semantics and can clear both visuals with one null place.
    assert client.post(base + "/scene", json={"place": place["id"]}).is_success
    cleared = client.post(base + "/scene", json={"place": None})
    assert cleared.is_success, cleared.text
    assert cleared.json()["scene_place"] is None and cleared.json()["scene_image"] is None
    assert client.post(base + "/scene", json={"place": None, "image": None}).is_success
    scenes = [e for e in client.get(base + "/events").json()["events"] if e["kind"] == "scene"]
    assert len(scenes) == 2
    assert scenes[0]["detail"]["doc"] == place["id"]
    assert scenes[1]["detail"]["doc"] is None and scenes[1]["detail"].get("image") is None
