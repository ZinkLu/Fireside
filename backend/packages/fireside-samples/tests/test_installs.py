"""Which installations the samples service reports as current and which it upgrades on service start."""

import pytest
from fireside_files.blobs import LocalFsBlobStore
from fireside_files.probes import PillowImageProbe, SimpleAudioProbe
from fireside_kernel.blobs import BlobStore
from fireside_media.config import MediaConfig
from fireside_media.probes import AudioProbe, ImageProbe
from fireside_media.service.avatars import MediaAvatarFiles
from fireside_authoring.avatars import AvatarFiles
from fireside_authoring.service.modules import ModuleService
from fireside_samples.service import installs
from fireside_samples.service.installs import SampleService
from fireside_models.ids import new_module_version_id
from tests.support.env import make_env


@pytest.fixture
async def env(tmp_path):
    e = await make_env(tmp_path)
    e.container.bind_instance(BlobStore, LocalFsBlobStore(tmp_path / "blobs"))
    e.container.bind_instance(ImageProbe, PillowImageProbe())
    e.container.bind_instance(AudioProbe, SimpleAudioProbe())
    e.container.bind_instance(MediaConfig, MediaConfig())
    e.container.bind_async(AvatarFiles, lambda: e.container.load(MediaAvatarFiles))
    yield e
    await e.db.dispose()


@pytest.mark.parametrize(
    ("belfry", "pavilion", "expected"),
    [
        ("5", "1", ["sunken-belfry"]),
        ("11", "11", ["sunken-belfry", "spring-pavilion"]),
        ("12", "12", ["spring-pavilion"]),
        ("12", "13", ["spring-pavilion"]),
        ("12", "14", ["spring-pavilion"]),
        ("12", "15", ["spring-pavilion"]),
        ("12", "16", ["spring-pavilion"]),
        ("12", "17", ["spring-pavilion"]),
        ("12", "18", ["spring-pavilion"]),
    ],
)
async def test_only_factory_installations_of_earlier_versions_upgrade(env, monkeypatch, belfry, pavilion, expected):
    samples = await env.load(SampleService)
    records = {
        "sunken-belfry": belfry,
        "spring-pavilion": pavilion,
        "private-adventure": "3",
        "current-adventure": installs.SAMPLE_VERSION,
    }
    async with env.write() as repos:
        module = (await (await env.load(ModuleService)).create(title="Factory module")).module
        for name, version in records.items():
            await repos.sample_installs.add(
                name=name, version=version, module_id=module.id, module_version_id=new_module_version_id()
            )
    assert await samples.current("spring-pavilion") is None
    assert bool(await samples.current("sunken-belfry")) == (belfry == "12")
    current = await samples.current("current-adventure")
    assert current is not None and current.module_id == module.id
    upgraded: list[str] = []

    async def install(name: str) -> None:
        upgraded.append(name)

    monkeypatch.setattr(samples, "install", install)
    await samples.upgrade_installed()
    assert upgraded == expected
