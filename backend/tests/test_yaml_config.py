"""YAML-only operational configuration and the deleted Settings API."""

from collections.abc import Iterator
from pathlib import Path
from typing import get_args, get_origin

import pytest
import yaml as pyyaml
from fireside_kernel.errors import ValidationError
from pydantic import BaseModel

from fireside_bootstrap.config import FiresideConfig, load_settings
from fireside_llm.gateway import build_gateway
from fireside_llm.secrets import InMemorySecretsStore
from fireside_models.llm import CallContext, DecisionQuestion, DecisionRequest, Purpose
from fireside_store.orm.transaction import transaction_scope
from tests.support.env import make_env

API = "/api/v1"
EXAMPLE = Path(__file__).parents[1] / "config.example.yaml"


def test_annotated_example_supports_multiple_providers_models_roles_and_purposes(tmp_path):
    config = load_settings([EXAMPLE], home=tmp_path)
    assert set(config.llm.providers) == {"anthropic", "openai", "local", "typesafe"}
    assert len(config.llm.models) == 5
    assert config.llm.slots.default == "anthropic:claude-sonnet-5-5"
    assert config.llm.slots.cheap == "openai:gpt-6-luna"
    assert "channel_judge" not in config.llm.purposes
    assert config.agents.roles["gm"].model == "anthropic:claude-sonnet-5-5"
    assert config.agents.roles["player"].compact_trigger_tokens == 100_000
    assert config.llm.providers["local"].base_url == "http://127.0.0.1:11434/v1"
    assert config.llm.models["openai:gpt-6.1-sol"].thinking is False
    assert config.llm.models["openai:gpt-6.1-sol"].prompt_cache is True


def _is_open_map(annotation: object) -> bool:
    """Whether a field is a free-form mapping, whose entry keys only the YAML can enumerate."""
    return get_origin(annotation) is dict


def _section(annotation: object) -> type[BaseModel] | None:
    """The model a field holds, directly or as the member of an optional field."""
    members = [annotation, *get_args(annotation)]
    return next((m for m in members if isinstance(m, type) and issubclass(m, BaseModel)), None)


def _settings(model: type[BaseModel], prefix: str = "") -> Iterator[str]:
    """Every dotted path the configuration declares, descending into sections but not into open maps."""
    for name, field in model.model_fields.items():
        path = f"{prefix}{name}"
        yield path
        if _is_open_map(field.annotation):
            continue
        section = _section(field.annotation)
        if section is not None:
            yield from _settings(section, f"{path}.")


def _open_maps(model: type[BaseModel], prefix: str = "") -> set[str]:
    """The paths under which the YAML may name whatever entries it declares."""
    paths: set[str] = set()
    for name, field in model.model_fields.items():
        path = f"{prefix}{name}"
        if _is_open_map(field.annotation):
            paths.add(path)
            continue
        section = _section(field.annotation)
        if section is not None:
            paths |= _open_maps(section, f"{path}.")
    return paths


def _written(node: object, prefix: str = "") -> Iterator[str]:
    """Every dotted path the example writes, its mapping entries included."""
    assert isinstance(node, dict)
    for key, value in node.items():
        path = f"{prefix}{key}"
        yield path
        if isinstance(value, dict):
            yield from _written(value, f"{path}.")


def test_the_example_documents_every_setting_the_configuration_declares():
    # The example is the configuration's documentation, so a new setting must be written there too: every fixed
    # path appears, and the entries of an open map (providers, models, roles, purposes) are named in its comments.
    written = set(_written(pyyaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))))
    missing = sorted(set(_settings(FiresideConfig)) - written)
    assert not missing, f"backend/config.example.yaml does not document: {', '.join(missing)}"


def test_the_example_writes_no_setting_the_configuration_no_longer_declares():
    # FiresideConfig ignores unknown keys, so a retired setting would linger in the example and be silently dropped.
    written = _written(pyyaml.safe_load(EXAMPLE.read_text(encoding="utf-8")))
    declared = set(_settings(FiresideConfig))
    maps = tuple(f"{path}." for path in _open_maps(FiresideConfig))
    unknown = sorted(path for path in written if path not in declared and not path.startswith(maps))
    assert not unknown, f"backend/config.example.yaml writes unknown settings: {', '.join(unknown)}"


def test_real_execution_requires_an_explicit_default(tmp_path, monkeypatch):
    monkeypatch.delenv("FIRESIDE_MODEL", raising=False)
    with pytest.raises(ValidationError) as caught:
        load_settings([], home=tmp_path)
    assert "llm.slots.default" in str(caught.value.details)


@pytest.mark.parametrize(
    ("yaml", "path"),
    [
        (
            "llm:\n  slots: {default: openai:gpt-6.1-sol}\n  models:\n    openai:gpt-6.1-sol:\n      provider: missing\n      model: gpt-6.1-sol\n",
            "llm.models.openai:gpt-6.1-sol.provider",
        ),
        (
            "llm:\n  providers: {openai: {kind: openai}}\n  models:\n    wrong:\n      provider: openai\n      model: gpt-6.1-sol\n  slots: {default: wrong}\n",
            "llm.models.wrong",
        ),
        (
            "llm:\n  providers: {openai: {kind: openai}}\n  models:\n    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol}\n  slots: {default: openai:typo}\n",
            "llm.slots.default",
        ),
        (
            "llm:\n  providers: {openai: {kind: openai}}\n  models:\n    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol}\n  slots: {default: openai:gpt-6.1-sol, cheap: openai:typo}\n",
            "llm.slots.cheap",
        ),
        (
            "llm:\n  model: openai:typo\n  providers: {openai: {kind: openai}}\n  models:\n    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol}\n  slots: {default: openai:gpt-6.1-sol}\n",
            "llm.model",
        ),
        (
            "llm:\n  providers: {openai: {kind: openai}}\n  models:\n    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol}\n  slots: {default: openai:gpt-6.1-sol}\n  purposes: {gm_turn: openai:typo}\n",
            "llm.purposes.gm_turn",
        ),
        (
            "llm:\n  providers: {openai: {kind: openai}}\n  models:\n    openai:gpt-6.1-sol: {provider: openai, model: gpt-6.1-sol}\n  slots: {default: openai:gpt-6.1-sol}\nagents:\n  roles:\n    gm: {model: openai:typo}\n",
            "agents.roles.gm.model",
        ),
    ],
)
def test_unknown_references_fail_at_load_with_the_configuration_path(tmp_path, yaml, path):
    source = tmp_path / "config.yaml"
    source.write_text(yaml, encoding="utf-8")
    with pytest.raises(ValidationError) as caught:
        load_settings([source], home=tmp_path)
    assert path in str(caught.value.details)


@pytest.mark.parametrize("entry", ["{model: gpt-6.1-sol}", "{provider: openai}"])
def test_incomplete_model_entry_fails_at_its_required_field(tmp_path, entry):
    source = tmp_path / "config.yaml"
    source.write_text(
        "llm:\n  providers: {openai: {kind: openai}}\n"
        f"  models:\n    openai:gpt-6.1-sol: {entry}\n"
        "  slots: {default: openai:gpt-6.1-sol}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError) as caught:
        load_settings([source], home=tmp_path)
    detail = str(caught.value.details)
    assert "Field required" in detail and "llm.models.openai:gpt-6.1-sol" in detail


def test_incomplete_compatible_provider_fails_before_gateway_construction(tmp_path):
    source = tmp_path / "config.yaml"
    source.write_text(
        "llm:\n  providers:\n    local: {kind: openai_compatible}\n"
        "  models:\n    local:qwen: {provider: local, model: qwen}\n"
        "  slots: {default: local:qwen}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError) as caught:
        load_settings([source], home=tmp_path)
    assert "base_url is required" in str(caught.value.details)


def test_the_annotated_example_makes_jev_the_channel_judge(tmp_path):
    config = load_settings([EXAMPLE], home=tmp_path)
    typesafe = config.llm.providers["typesafe"]
    assert (typesafe.kind, typesafe.timeout_s) == ("typesafe", 10)
    assert typesafe.endpoint("typesafe", 300).base_url == "https://api.typesafe.ai"
    lane = config.llm.decision_model(Purpose.channel_judge)
    assert lane is not None
    assert (lane.model_id, lane.intervention_threshold, lane.price_in) == ("typesafe:jev-1.14.0", 0.1, 42_000)
    # Jev is the example's judge: no text purpose is routed to it.
    assert "channel_judge" not in config.llm.purposes
    assert config.llm.decision_model(Purpose.gm_turn) is None
    # Every lane value is written out in the example; none comes from a default.
    raw = pyyaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))["llm"]
    assert raw["decision_models"] == {
        "channel_judge": {
            "provider": "typesafe",
            "model": "jev-1.14.0",
            "intervention_threshold": 0.1,
            "price_in": 42_000,
        }
    }
    assert "typesafe" not in {entry["provider"] for entry in raw["models"].values()}


def _example(tmp_path, edit=None) -> Path:
    raw = pyyaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    if edit is not None:
        edit(raw["llm"])
    source = tmp_path / "config.yaml"
    source.write_text(pyyaml.safe_dump(raw), encoding="utf-8")
    return source


def test_without_the_decision_model_block_the_example_still_routes_no_text_purpose_to_the_judge(tmp_path):
    config = load_settings([_example(tmp_path, lambda llm: llm.pop("decision_models"))], home=tmp_path)
    # The configuration still loads, and no llm.purposes entry names a judge: the gateway chooses one at assembly.
    assert config.llm.decision_model(Purpose.channel_judge) is None
    assert "channel_judge" not in config.llm.purposes


def _drop_cheap(llm: dict) -> None:
    llm.pop("decision_models")
    del llm["slots"]["cheap"]


@pytest.mark.parametrize(
    ("edit", "secrets", "route"),
    [
        (None, {"typesafe": "ts-example-key"}, ("decision_model", "typesafe:jev-1.14.0", 0.1)),
        (None, {}, ("llm.slots.cheap", "openai:gpt-6-luna", 0.1)),
        (lambda llm: llm.pop("decision_models"), {}, ("llm.slots.cheap", "openai:gpt-6-luna", None)),
        (_drop_cheap, {}, ("llm.slots.default", "anthropic:claude-sonnet-5-5", None)),
    ],
    ids=["jev", "jev-without-its-key", "no-decision-model", "no-fast-model"],
)
async def test_the_example_assembles_its_judge_once_jev_then_the_fast_then_the_main_model(
    tmp_path, edit, secrets, route
):
    config = load_settings([_example(tmp_path, edit)], home=tmp_path)
    env = await make_env(tmp_path)
    try:
        gateway = build_gateway(
            config.llm,
            repos=env.repos,
            transaction=transaction_scope,
            clock=env.clock,
            secrets=InMemorySecretsStore(secrets),
        )
    finally:
        await env.db.dispose()
    chosen = gateway.decision_route(Purpose.channel_judge)
    assert chosen is not None and (chosen.source, chosen.model, chosen.threshold) == route


async def test_the_example_decision_model_answers_offline_under_the_test_model(tmp_path):
    config = load_settings([EXAMPLE], home=tmp_path, overrides={"model": "test"})
    env = await make_env(tmp_path)
    try:
        gateway = build_gateway(
            config.llm,
            repos=env.repos,
            transaction=transaction_scope,
            clock=env.clock,
            secrets=InMemorySecretsStore(),
        )
        question = DecisionQuestion(instructions="Continue?", options={"gm_intervene": "Yes.", "continue_queue": "No."})
        result = await gateway.decide(
            Purpose.channel_judge, DecisionRequest(state={}, questions={"floor": question}), ctx=CallContext()
        )
    finally:
        await env.db.dispose()
    # No TypeSafe key is needed and nothing leaves the process: the offline provider answers.
    assert (result.provider, result.model) == ("test", "test:default")


LANE_BASE = "llm:\n  model: test\n  providers:\n    typesafe: {kind: typesafe}\n    openai: {kind: openai}\n"


@pytest.mark.parametrize(
    ("yaml", "path", "message"),
    [
        (
            LANE_BASE + "  decision_models:\n    channel_judge: {provider: missing, model: jev-1.14.0, "
            "intervention_threshold: 0.5}\n",
            "llm.decision_models.channel_judge.provider",
            "unknown provider 'missing'",
        ),
        (
            LANE_BASE + "  decision_models:\n    channel_judge: {provider: openai, model: gpt-6-luna, "
            "intervention_threshold: 0.5}\n",
            "llm.decision_models.channel_judge.provider",
            "'openai' is a openai provider; a decision model needs kind typesafe",
        ),
        (
            LANE_BASE + "  decision_models:\n    channel_judge: {provider: typesafe, model: jev-1.14.0, "
            "intervention_threshold: 1.0}\n",
            "llm.decision_models.channel_judge.intervention_threshold",
            "less than 1",
        ),
        (
            LANE_BASE + "  decision_models:\n    channel_judge: {provider: typesafe, model: jev-1.14.0, "
            "intervention_threshold: -0.1}\n",
            "llm.decision_models.channel_judge.intervention_threshold",
            "greater than or equal to 0",
        ),
        (
            LANE_BASE + "  decision_models:\n    channel_judge: {provider: typesafe, model: jev-1.14.0, "
            "intervention_threshold: .nan}\n",
            "llm.decision_models.channel_judge.intervention_threshold",
            "finite number",
        ),
        (
            LANE_BASE + "  decision_models:\n    channel_judge: {provider: typesafe, model: jev-1.14.0}\n",
            "llm.decision_models.channel_judge.intervention_threshold",
            "Field required",
        ),
        (
            LANE_BASE + "  decision_models:\n    channel_judge: {provider: typesafe, intervention_threshold: 0.5}\n",
            "llm.decision_models.channel_judge.model",
            "Field required",
        ),
        (
            LANE_BASE + "  decision_models:\n    channel_judge: {provider: typesafe, model: '', "
            "intervention_threshold: 0.5}\n",
            "llm.decision_models.channel_judge.model",
            "at least 1 character",
        ),
        (
            LANE_BASE + "  decision_models:\n    gm_turn: {provider: typesafe, model: jev-1.14.0, "
            "intervention_threshold: 0.5}\n",
            "llm.decision_models.gm_turn",
            "Extra inputs are not permitted",
        ),
        (
            LANE_BASE + "  models:\n    typesafe:jev-1.14.0: {provider: typesafe, model: jev-1.14.0}\n",
            "llm.models.typesafe:jev-1.14.0.provider",
            "serves decision models only",
        ),
        (
            "llm:\n  model: test\n  providers:\n    jev: {kind: typesafe}\n",
            "llm.providers.jev.kind",
            "official typesafe must use the key 'typesafe'",
        ),
        (
            "llm:\n  model: test\n  providers: {openai: {kind: openai}}\n"
            "  models:\n    openai:gpt-6-luna: {provider: openai, model: gpt-6-luna}\n"
            "  purposes: {channel_judge: openai:gpt-6-luna}\n",
            "llm.purposes.channel_judge",
            "channel_judge is not a text purpose; llm.decision_models.channel_judge answers it, else the model of "
            "llm.slots.cheap",
        ),
    ],
    ids=[
        "unknown-provider",
        "text-provider",
        "threshold-one",
        "threshold-negative",
        "threshold-nan",
        "threshold-missing",
        "model-missing",
        "model-empty",
        "other-purpose",
        "typesafe-text-model",
        "typesafe-other-key",
        "text-model-judge",
    ],
)
def test_an_invalid_decision_model_fails_at_load_with_the_configuration_path(tmp_path, yaml, path, message):
    source = tmp_path / "config.yaml"
    source.write_text(yaml, encoding="utf-8")
    with pytest.raises(ValidationError) as caught:
        load_settings([source], home=tmp_path)
    detail = str(caught.value.details)
    assert path in detail and message in detail


def test_legacy_provider_settings_file_is_not_a_configuration_source(tmp_path):
    (tmp_path / "provider-settings.yaml").write_text(
        "llm:\n  providers:\n    openai:\n      base_url: https://old.invalid/v1\n", encoding="utf-8"
    )
    config = load_settings([], home=tmp_path, overrides={"model": "test"})
    assert config.llm.test_mode and config.llm.providers == {}


def test_config_rejects_removed_agent_loop(tmp_path):
    source = tmp_path / "config.yaml"
    source.write_text("model: test\nagents:\n  loop: antigravity\n", encoding="utf-8")
    with pytest.raises(ValidationError) as caught:
        load_settings([source], home=tmp_path)
    detail = str(caught.value.details)
    assert "agents.loop" in detail and "pydantic_ai" in detail and "codex" in detail


@pytest.mark.parametrize(
    ("yaml", "path"),
    [
        ("model: test\nllm:\n  reasoning_effort: minimal\n", "llm.reasoning_effort"),
        ("model: test\nllm:\n  reasoning_efforts:\n    gm_prep: turbo\n", "llm.reasoning_efforts.gm_prep"),
        (
            "model: test\nllm:\n  reasoning_efforts:\n    unknown_purpose: low\n",
            "llm.reasoning_efforts.unknown_purpose",
        ),
        (
            "llm:\n  providers: {openai: {kind: openai}}\n"
            "  models:\n    openai:gpt-6-luna: {provider: openai, model: gpt-6-luna, reasoning_effort: fastest}\n"
            "  slots: {default: openai:gpt-6-luna}\n",
            "llm.models.openai:gpt-6-luna.reasoning_effort",
        ),
    ],
    ids=["global-invalid", "purpose-invalid-effort", "purpose-unknown", "model-invalid"],
)
def test_invalid_reasoning_effort_fails_at_load_with_path(tmp_path, yaml, path):
    source = tmp_path / "config.yaml"
    source.write_text(yaml, encoding="utf-8")
    with pytest.raises(ValidationError) as caught:
        load_settings([source], home=tmp_path)
    assert path in str(caught.value.details)


def test_valid_reasoning_effort_settings_load_across_global_model_and_purpose_levels(tmp_path):
    source = tmp_path / "config.yaml"
    source.write_text(
        "llm:\n"
        "  reasoning_effort: low\n"
        "  reasoning_efforts:\n"
        "    gm_turn: medium\n"
        "    gm_prep: low\n"
        "    channel_judge: none\n"
        "  providers: {openai: {kind: openai}}\n"
        "  models:\n"
        "    openai:gpt-6-luna: {provider: openai, model: gpt-6-luna, reasoning_effort: high}\n"
        "  slots: {default: openai:gpt-6-luna}\n",
        encoding="utf-8",
    )
    config = load_settings([source], home=tmp_path)
    assert config.llm.reasoning_effort == "low"
    assert config.llm.reasoning_efforts == {
        Purpose.gm_turn: "medium",
        Purpose.gm_prep: "low",
        Purpose.channel_judge: "none",
    }
    assert config.llm.models["openai:gpt-6-luna"].reasoning_effort == "high"


def test_operational_configuration_routes_are_deleted(client):
    requests = [
        ("GET", "/settings/providers"),
        ("GET", "/settings/policy"),
        ("PUT", "/settings/providers"),
        ("POST", "/settings/providers/openai/test"),
        ("GET", "/settings/model-defaults"),
        ("PUT", "/settings/model-defaults"),
        ("GET", "/settings/model-catalog"),
        ("POST", "/settings/model-catalog/refresh"),
        ("GET", "/settings/preferences"),
        ("PUT", "/settings/preferences"),
        ("PUT", "/settings/agent-loop"),
        ("GET", "/agent-loops"),
        ("GET", "/agent-templates"),
        ("PUT", "/agent-templates/gm"),
        ("DELETE", "/agent-templates/gm"),
    ]
    for method, path in requests:
        response = client.request(method, API + path, json={})
        assert response.status_code == 404, (method, path, response.text)


def test_read_only_runtime_models_policy_and_usage(client):
    models = client.get(f"{API}/models")
    assert models.status_code == 200 and [m["id"] for m in models.json()] == ["test:default"]
    policy = client.get(f"{API}/runtime/policy").json()
    assert policy["test_model"] is True and policy["max_upload_mb"] > 0
    assert client.get(f"{API}/usage").json()["calls"] == 0
