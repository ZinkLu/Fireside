import pytest
from fireside.samples.play import load_play_sample
from fireside.world.markdown.module import parse_module_files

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
    assert {(d["name"], d["doc_type"]) for d in docs} == {(e.name, e.doc_type) for e in source.entities}
