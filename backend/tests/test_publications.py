"""作品版本端到端：真实 SQLite、固定资料/素材、公开阅读和独立取用。"""

import io
import json
import zipfile
from dataclasses import replace

import pytest
from fireside_channel.domain.model import Author, Content, Event
from fireside_curation.application import AnnotationService
from fireside_curation.domain.annotation import AnnotationRefs
from fireside_kernel.ids import new_event_id
from fireside_media import MediaAssetService, MediaBindingService, Target
from fireside_rehearsal.domain.model import ActRecord, Direction
from fireside_rehearsal.domain.rules import empty_summary
from fireside_store import transaction_scope
from fireside_timeline.application import TimelineService
from fireside_world.application import FactService
from fireside_world.domain.model import FactDraft, Knowledge, Provenance
from PIL import Image
from fastapi.testclient import TestClient
from fireside_server import create_app, load_settings

API = "/api/v1"


@pytest.fixture
def publication_sample(client):
    sample = client.post(f"{API}/samples/gray-harbor/install").json()
    seats = client.get(f"{API}/channels/{sample['channel_id']}/seats").json()
    actors = [seat for seat in seats if seat["role"] == "character"]

    async def prepare():
        c = client.container
        timeline = await c.load(TimelineService)
        facts = await c.load(FactService)
        async with transaction_scope():
            secret = await facts.create_fact(
                FactDraft(
                    world_id=sample["world_id"],
                    layer="world",
                    statement="主持秘密资料不可阅读",
                    knowledge=Knowledge(scope="secret", known_by=(actors[0]["entity_id"],)),
                    presentation="gm_notes",
                    provenance=Provenance(kind="handwritten", author_role="driver"),
                )
            )
            channel_fact = await facts.create_fact(
                FactDraft(
                    world_id=sample["world_id"],
                    layer="channel",
                    channel_id=sample["channel_id"],
                    born_act_id=sample["act_id"],
                    statement="这次游戏新增的历史设定",
                    provenance=Provenance(kind="handwritten", author_role="driver"),
                )
            )
            for seq, kind, text, audience in (
                (1, "speech", "固定公开台词", tuple(seat["id"] for seat in seats)),
                (2, "inner_monologue", "固定私人独白不可阅读", (actors[0]["id"],)),
            ):
                await c.repos.events.add(
                    Event(
                        id=new_event_id(),
                        channel_id=sample["channel_id"],
                        act_id=sample["act_id"],
                        sub_channel_id=None,
                        seq=seq,
                        kind=kind,
                        author=Author.seat(actors[0]["id"]),
                        content=Content(text=text),
                        audience_seat_ids=audience,
                        created_at=c.clock.now(),
                    )
                )
            record = await c.repos.act_records.get(sample["act_id"])
            await c.repos.act_records.save(replace(record, summary=empty_summary()))
            await timeline.commit_apply(sample["act_id"])
            draft = await timeline.open_draft(sample["branch_id"], reason="import")
            await c.repos.events.add(
                Event(
                    id=new_event_id(),
                    channel_id=sample["channel_id"],
                    act_id=draft.id,
                    sub_channel_id=None,
                    seq=1,
                    kind="speech",
                    author=Author.driver(),
                    content=Content(text="未定稿台词不可发布"),
                    audience_seat_ids=tuple(seat["id"] for seat in seats),
                    created_at=c.clock.now(),
                )
            )
            image = io.BytesIO()
            Image.new("RGB", (4, 5), color="navy").save(image, format="PNG")
            asset = (
                await (await c.load(MediaAssetService)).upload_asset(
                    world_id=sample["world_id"],
                    data=image.getvalue(),
                    filename="fixed.png",
                    declared_mime="image/png",
                )
            ).asset
            await (await c.load(MediaBindingService)).bind(
                asset_id=asset.id, target=Target(kind="fact", id=channel_fact.id), slot="illustration"
            )
        return secret.id, channel_fact.id, asset.id, image.getvalue(), draft.id

    return sample, actors, client.portal.call(prepare)


def _publish(client, sample, kind="script"):
    response = client.post(
        f"{API}/works",
        json={
            "kind": kind,
            "title": "固定作品",
            "description": "版本说明",
            "world_id": sample["world_id"],
            **({"branch_id": sample["branch_id"], "to_act_id": sample["act_id"]} if kind == "script" else {}),
        },
    )
    assert response.status_code == 201, response.text
    assert response.headers["X-LLM-Calls"] == "0"
    return response.json()


def test_script_snapshot_read_and_use_without_source_world(client, publication_sample, tmp_path):
    sample, actors, (_secret, _fact, _asset, original_bytes, _draft) = publication_sample
    published = _publish(client, sample)
    version = published["version"]
    assert version["number"] == 1 and version["acts_count"] == 1 and version["to_act_id"] == sample["act_id"]
    first_read = client.get(f"{API}/work-versions/{version['id']}").json()["reading"]["content"]
    assert "固定公开台词" in first_read
    for private in ("主持秘密资料不可阅读", "固定私人独白不可阅读", "未定稿台词不可发布"):
        assert private not in first_read

    async def stored():
        repos = client.container.repos
        version_data = await repos.work_versions.get(version["id"])
        return await repos.works.get(published["work"]["id"]), version_data

    work_data, version_data = client.portal.call(stored)
    retained = {
        ref: client.container.publications.read(ref)
        for ref in (version_data.document_ref, version_data.bundle_ref, version_data.reading_ref)
    }
    app = create_app(
        load_settings([], home=tmp_path / "no-source", overrides={"model": "test", "memory": {"prewarm": False}})
    )
    with TestClient(app) as isolated:
        isolated.container = app.state.container

        async def copy_version():
            async with transaction_scope():
                await isolated.container.repos.works.add(work_data)
                await isolated.container.repos.work_versions.add(version_data)
            for ref, data in retained.items():
                owner, filename = ref.split("/")
                isolated.container.publications.put(owner, filename, data)

        isolated.portal.call(copy_version)
        assert isolated.get(f"{API}/worlds").json() == []
        assert isolated.get(f"{API}/work-versions/{version['id']}").json()["reading"]["content"] == first_read
        used = isolated.post(f"{API}/work-versions/{version['id']}/use", json={"title": "独立续玩"})
        assert used.status_code == 201, used.text
        assert used.headers["X-LLM-Calls"] == "0"
        ids = used.json()
        assert ids["world_id"] != sample["world_id"] and ids["channel_id"] != sample["channel_id"]
        assert ids["source_version_id"] == version["id"]
        next_act = isolated.get(f"{API}/acts/{ids['act_id']}").json()
        assert next_act["record"]["direction"]["text"] == ""
        assert next_act["record"]["summary"] is None
        changed = isolated.patch(f"{API}/acts/{ids['act_id']}", json={"direction": {"text": "用户填写下一幕方向"}})
        assert changed.status_code == 200, changed.text
        assert changed.json()["record"]["direction"]["text"] == "用户填写下一幕方向"
        assert changed.json()["capabilities"]["can_run"] is True
        world = isolated.get(f"{API}/worlds/{ids['world_id']}").json()
        assert world["origin"]["source_ref"] == version["id"]
        screen = isolated.get(f"{API}/channels/{ids['channel_id']}/screen").json()
        assert len(screen["acts"]) == 2
        assert screen["acts"][0]["act"]["status"] == "committed"
        assert screen["acts"][1]["act"]["status"] == "draft"
        assert {event["content"]["text"] for event in screen["acts"][0]["events"]} == {
            "固定公开台词",
            "固定私人独白不可阅读",
        }
        facts = isolated.get(f"{API}/worlds/{ids['world_id']}/facts", params={"branch": ids["branch_id"]}).json()
        copied_fact = next(fact for fact in facts if fact["statement"] == "这次游戏新增的历史设定")
        assert copied_fact["born_act_id"] == screen["acts"][0]["act"]["id"]

        async def media():
            assets = await isolated.container.repos.media_assets.list(ids["world_id"])
            return assets.items

        assets = isolated.portal.call(media)
        assert assets and any(isolated.container.blobs.read(asset.blob_ref) == original_bytes for asset in assets)
        again = isolated.post(f"{API}/work-versions/{version['id']}/use")
        assert again.status_code == 201 and again.json()["world_id"] != ids["world_id"]


def test_module_starts_fresh_and_versions_duplicate_withdraw_rules(client, publication_sample):
    sample, _actors, _extra = publication_sample
    published = _publish(client, sample, "module")
    work_id, version_id = published["work"]["id"], published["version"]["id"]
    duplicate = client.post(f"{API}/works/{work_id}/versions", json={"world_id": sample["world_id"]})
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "E_PUBLICATION_DUPLICATE"
    assert (
        client.post(f"{API}/worlds/{sample['world_id']}/facts", json={"statement": "版本二公开资料"}).status_code == 201
    )
    second = client.post(f"{API}/works/{work_id}/versions", json={"world_id": sample["world_id"]})
    assert second.status_code == 201 and second.json()["number"] == 2
    used = client.post(f"{API}/work-versions/{version_id}/use").json()
    screen = client.get(f"{API}/channels/{used['channel_id']}/screen").json()
    assert len(screen["acts"]) == 1 and screen["acts"][0]["act"]["depth"] == 1
    for _ in range(2):
        assert client.post(f"{API}/work-versions/{version_id}/withdraw").json()["status"] == "withdrawn"
    blocked = client.post(f"{API}/work-versions/{version_id}/use")
    assert blocked.status_code == 409 and blocked.json()["code"] == "E_PUBLICATION_WITHDRAWN"
    assert client.get(f"{API}/channels/{used['channel_id']}").status_code == 200
    assert client.get(f"{API}/work-versions/{version_id}").status_code == 200
    detail = client.get(f"{API}/works/{work_id}").json()
    assert [version["number"] for version in detail["versions"]] == [2, 1]
    assert detail["work"]["latest_version_id"] == second.json()["id"]


def test_script_cutoff_clips_later_material_and_preserves_remapped_author_annotations(client, publication_sample):
    sample, _actors, (_secret, first_fact_id, first_asset_id, _bytes, second_act_id) = publication_sample

    async def extend_history():
        c = client.container
        timeline = await c.load(TimelineService)
        annotations = await c.load(AnnotationService)
        async with transaction_scope():
            seats = await c.repos.seats.by_channel(sample["channel_id"])
            first_event = (await c.repos.events.by_acts([sample["act_id"]]))[0]
            second_event = (await c.repos.events.by_acts([second_act_id]))[0]
            later_fact = await (await c.load(FactService)).create_fact(
                FactDraft(
                    world_id=sample["world_id"],
                    layer="channel",
                    channel_id=sample["channel_id"],
                    born_act_id=second_act_id,
                    statement="后幕独有设定不能进入早幕版本",
                    provenance=Provenance(kind="handwritten", author_role="driver"),
                )
            )
            image = io.BytesIO()
            Image.new("RGB", (8, 9), color="red").save(image, format="PNG")
            later_asset = (
                await (await c.load(MediaAssetService)).upload_asset(
                    world_id=sample["world_id"],
                    data=image.getvalue(),
                    filename="later-only.png",
                    declared_mime="image/png",
                )
            ).asset
            bindings = await c.load(MediaBindingService)
            await bindings.bind(
                asset_id=later_asset.id, target=Target(kind="fact", id=later_fact.id), slot="illustration"
            )
            await bindings.bind(asset_id=later_asset.id, target=Target(kind="act", id=second_act_id), slot="scene")
            await bindings.bind(asset_id=first_asset_id, target=Target(kind="act", id=second_act_id), slot="gallery")
            await c.repos.act_records.save(
                ActRecord(
                    act_id=second_act_id,
                    direction=Direction(text="第二幕方向"),
                    present_seat_ids=tuple(seat.id for seat in seats),
                    summary=empty_summary(),
                )
            )
            await timeline.commit_apply(second_act_id)
            thread = await annotations.create_annotation(
                sample["act_id"],
                kind="thread",
                text="作者私有线头不可公开阅读",
                refs=AnnotationRefs(event_ids=(first_event.id,), fact_ids=(first_fact_id,)),
            )
            await annotations.update_annotation(thread.id, resolved_act_id=second_act_id)
            note = await annotations.create_annotation(
                sample["act_id"],
                kind="note",
                text="作者跨幕批注不可公开阅读",
                refs=AnnotationRefs(
                    event_ids=(first_event.id, second_event.id), fact_ids=(first_fact_id, later_fact.id)
                ),
            )
        return later_fact.id, later_asset.id, later_asset.blob_ref, thread.id, note.id

    later_fact_id, later_asset_id, later_blob, source_thread_id, source_note_id = client.portal.call(extend_history)
    published = _publish(client, sample)
    short_id = published["version"]["id"]
    full = client.post(f"{API}/works/{published['work']['id']}/versions", json={"branch_id": sample["branch_id"]})
    assert full.status_code == 201, full.text
    assert full.json()["acts_count"] == 2

    async def fixed_document(version_id):
        version = await client.container.repos.work_versions.get(version_id)
        return json.loads(client.container.publications.read(version.document_ref))

    async def restored_blob_refs(world_id):
        return {asset.blob_ref for asset in (await client.container.repos.media_assets.list(world_id)).items}

    short = client.portal.call(fixed_document, short_id)
    assert [act["id"] for act in short["acts"]] == [sample["act_id"]]
    assert later_fact_id not in {fact["id"] for fact in short["facts"]}
    assert later_asset_id not in {asset["id"] for asset in short["assets"]}
    first_asset = next(asset for asset in short["assets"] if asset["id"] == first_asset_id)
    assert {(binding["target_kind"], binding["target_id"]) for binding in first_asset["bindings"]} == {
        ("fact", first_fact_id)
    }
    allowed = {
        short["world"]["id"],
        short["channel"]["id"],
        *(entity["id"] for entity in short["entities"]),
        *(fact["id"] for fact in short["facts"]),
        *(act["id"] for act in short["acts"]),
    }
    assert all(binding["target_id"] in allowed for asset in short["assets"] for binding in asset["bindings"])
    thread = next(annotation for annotation in short["annotations"] if annotation["id"] == source_thread_id)
    assert thread["status"] == "open" and thread["resolved_act_id"] is None
    note = next(annotation for annotation in short["annotations"] if annotation["id"] == source_note_id)
    assert len(note["refs"]["event_ids"]) == 1 and note["refs"]["fact_ids"] == [first_fact_id]
    assert "作者私有线头不可公开阅读" not in client.get(f"{API}/work-versions/{short_id}").json()["reading"]["content"]

    short_use = client.post(f"{API}/work-versions/{short_id}/use")
    assert short_use.status_code == 201, short_use.text
    short_ids = short_use.json()
    assert short_ids["world_id"] != sample["world_id"]
    assert later_blob not in client.portal.call(restored_blob_refs, short_ids["world_id"])
    short_annotations = client.get(f"{API}/channels/{short_ids['channel_id']}/annotations").json()
    assert len(short_annotations) == 2
    assert all(annotation["status"] == "open" for annotation in short_annotations)

    full_use = client.post(f"{API}/work-versions/{full.json()['id']}/use")
    assert full_use.status_code == 201 and full_use.headers["X-LLM-Calls"] == "0", full_use.text
    full_ids = full_use.json()
    assert later_blob in client.portal.call(restored_blob_refs, full_ids["world_id"])
    screen = client.get(f"{API}/channels/{full_ids['channel_id']}/screen").json()
    committed = screen["acts"][:2]
    restored = client.get(f"{API}/channels/{full_ids['channel_id']}/annotations").json()
    assert len(restored) == 2
    events = {event["id"] for act in committed for event in act["events"]}
    facts = client.get(f"{API}/worlds/{full_ids['world_id']}/facts", params={"branch": full_ids["branch_id"]}).json()
    fact_ids = {fact["id"] for fact in facts}
    for annotation in restored:
        assert annotation["id"] not in {source_thread_id, source_note_id}
        assert annotation["channel_id"] == full_ids["channel_id"]
        assert annotation["act_id"] == committed[0]["act"]["id"]
        assert set(annotation["refs"]["event_ids"]) <= events
        assert set(annotation["refs"]["fact_ids"]) <= fact_ids
    thread = next(annotation for annotation in restored if annotation["kind"] == "thread")
    assert thread["status"] == "resolved" and thread["resolved_act_id"] == committed[1]["act"]["id"]
    note = next(annotation for annotation in restored if annotation["kind"] == "note")
    assert len(note["refs"]["event_ids"]) == 2 and len(note["refs"]["fact_ids"]) == 2
    role = next(
        seat for seat in client.get(f"{API}/channels/{full_ids['channel_id']}/seats").json() if seat["entity_id"]
    )
    assert (
        client.get(f"{API}/channels/{full_ids['channel_id']}/annotations", params={"as_seat": role["id"]}).status_code
        == 403
    )


def test_invalid_source_publishes_no_work_and_guest_cannot_read_or_use(client, publication_sample):
    sample, actors, extra = publication_sample
    invalid = client.post(
        f"{API}/works",
        json={"kind": "script", "title": "坏来源", "branch_id": sample["branch_id"], "to_act_id": extra[-1]},
    )
    assert invalid.status_code == 400
    assert client.get(f"{API}/works").json() == []
    published = _publish(client, sample)
    invite = client.post(f"{API}/channels/{sample['channel_id']}/invites", json={"seat_id": actors[0]["id"]}).json()
    token = client.post(
        f"{API}/invites/{invite['url'].rsplit('/', 1)[-1]}/claim", json={"display_name": "访客"}
    ).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    for method, path in (
        ("get", "/works"),
        ("get", f"/works/{published['work']['id']}"),
        ("get", f"/work-versions/{published['version']['id']}"),
        ("post", f"/work-versions/{published['version']['id']}/use"),
        ("post", f"/work-versions/{published['version']['id']}/withdraw"),
    ):
        assert getattr(client, method)(f"{API}{path}", headers=headers).status_code == 403


def test_module_read_and_use_after_world_delete_and_cli_workspace_restore(client, tmp_path):
    from fireside_cli.main import app as cli_app
    from typer.testing import CliRunner

    world = client.post(f"{API}/worlds", json={"name": "独立模组来源"}).json()
    assert (
        client.post(f"{API}/worlds/{world['id']}/facts", json={"statement": "留在固定版本里的公开资料"}).status_code
        == 201
    )
    created = client.post(
        f"{API}/works", json={"kind": "module", "title": "可删除来源", "world_id": world["id"]}
    ).json()
    version_id = created["version"]["id"]
    assert client.delete(f"{API}/worlds/{world['id']}").status_code == 204
    assert "留在固定版本里的公开资料" in client.get(f"{API}/work-versions/{version_id}").json()["reading"]["content"]
    assert client.post(f"{API}/work-versions/{version_id}/use").status_code == 201

    archive = tmp_path / "cli-workspace.zip"
    runner = CliRunner()
    backup = runner.invoke(
        cli_app, ["--home", str(client.container.home), "--json", "db", "backup", "--with-blobs", "--out", str(archive)]
    )
    assert backup.exit_code == 0, backup.output
    assert json.loads(backup.output)["backup"] == str(archive)
    with zipfile.ZipFile(archive) as bundle:
        assert f"publications/{version_id}/bundle.zip" in bundle.namelist()
    target = tmp_path / "restored"
    restored = runner.invoke(cli_app, ["--home", str(target), "--json", "db", "restore", str(archive), "--yes"])
    assert restored.exit_code == 0, restored.output
    with TestClient(
        create_app(load_settings([], home=target, overrides={"model": "test", "memory": {"prewarm": False}}))
    ) as independent:
        assert independent.get(f"{API}/work-versions/{version_id}").status_code == 200
        used = independent.post(f"{API}/work-versions/{version_id}/use")
        assert used.status_code == 201, used.text
        assert used.json()["source_version_id"] == version_id
