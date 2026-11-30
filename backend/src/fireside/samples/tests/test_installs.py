"""Which installations the samples service reports as current and which it upgrades on service start."""

import pytest
from fireside.module.service.modules import ModuleService
from fireside.samples.service import installs
from fireside.samples.service.installs import SampleService
from fireside.models.ids import new_module_version_id
from tests.support.env import make_env


@pytest.fixture
async def env(tmp_path):
    e = await make_env(tmp_path)
    yield e
    await e.db.dispose()


async def test_only_factory_installations_of_versions_2_and_3_upgrade(env, monkeypatch):
    samples = await env.load(SampleService)
    records = {
        "sunken-belfry": "2",
        "spring-pavilion": "1",
        "private-adventure": "3",
        "current-adventure": installs.SAMPLE_VERSION,
    }
    async with env.write() as repos:
        module = (await (await env.load(ModuleService)).create(title="Factory module")).module
        for name, version in records.items():
            await repos.sample_installs.add(
                name=name, version=version, module_id=module.id, module_version_id=new_module_version_id()
            )
    assert await samples.current("sunken-belfry") is None
    current = await samples.current("current-adventure")
    assert current is not None and current.module_id == module.id
    upgraded: list[str] = []

    async def install(name: str) -> None:
        upgraded.append(name)

    monkeypatch.setattr(samples, "install", install)
    await samples.upgrade_installed()
    assert upgraded == ["sunken-belfry"]
