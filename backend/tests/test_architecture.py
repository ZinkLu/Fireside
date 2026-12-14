"""Package dependencies, domain isolation, database classification and public contracts."""

import ast
import json
import re
import sys
import tomllib
from pathlib import Path

from packaging.requirements import Requirement

BACKEND = Path(__file__).resolve().parents[1]
PACKAGES = BACKEND / "packages"
LIBS = BACKEND / "libs"
ROOT = BACKEND.parent

# Import layers, highest first. Each unit is a distribution with one top-level Python package.
LIBRARY_LAYERS = [
    {"fireside_docs", "fireside_files", "fireside_llmkit", "fireside_websearch"},
    {"fireside_kernel"},
    {"fireside_ioc", "fireside_dice", "fireside_calc"},
]
LAYERS = [
    {"fireside_cli"},
    {"fireside_server"},
    {"fireside_bootstrap"},
    {"fireside_access", "fireside_samples"},
    {"fireside_authoring", "fireside_play"},
    {"fireside_media", "fireside_editor", "fireside_agents"},
    {"fireside_llm"},
    {"fireside_store"},
    {"fireside_models"},
    *LIBRARY_LAYERS,
]
DOMAIN = {
    "fireside_access",
    "fireside_agents",
    "fireside_authoring",
    "fireside_docs",
    "fireside_editor",
    "fireside_media",
    "fireside_models",
    "fireside_play",
}
IO_FORBIDDEN = {
    "sqlite3",
    "sqlalchemy",
    "httpx",
    "aiohttp",
    "requests",
    "anthropic",
    "openai",
    "fastapi",
    "PIL",
    "fireside_files",
    "fireside_server",
}
#: Business modules use the store only through its repositories; sessions and engines stay behind them.
STORE_PUBLIC = {"fireside_store.repos", "fireside_store.repositories"}
#: The CLI uses the HTTP host to serve, export its schema and locate its bundled frontend.
HOST_LAUNCH = {"fireside_cli": {"fireside_server.app"}}
#: The composition root and the hosts: they define no services and never write to repositories.
HOSTS = ("fireside_bootstrap", "fireside_cli", "fireside_server")
#: The model gateway and the provider plumbing it builds on: the only units that reach model providers.
MODEL_PROVIDER_UNITS = {"fireside_llm", "fireside_llmkit"}
#: The only units that import httpx: the model provider clients and the search provider clients.
HTTP_CLIENTS = {*MODEL_PROVIDER_UNITS, "fireside_websearch"}
#: The standalone web search client library, reusable outside Fireside.
WEB_SEARCH_LIB = LIBS / "fireside-websearch"
#: Pure derivations that define persisted identifiers, fingerprints and schemas; they ship with the shared models,
#: as do the typed identifier constructors new_<kind>_id in fireside_models/ids.py.
MODEL_FUNCTIONS = {
    "base_world_schema",
    "check_rule_id",
    "document_paths",
    "resolve_rule_schema",
    "rule_fingerprint",
    "stable_id",
}
LAYER_NAMED_DIRECTORIES = {"application", "domain", "protocol", "protocols"}
#: The lowest layer, with the third-party packages each library there may import besides the standard library.
#: Each library is its own wheel, so these are also exactly the dependencies its pyproject.toml declares.
STANDALONE_LIBRARIES = {
    "fireside_ioc": {"dependency_injector"},
    "fireside_dice": set(),
    "fireside_calc": {"pydantic", "pydantic_monty"},
}
#: The file library's dependencies, as _declared_dependencies names them, and the import name of each: the kernel's
#: errors and blob contract, Pillow, and boto3/botocore for the S3-compatible blob backend. No ORM, shared models,
#: services or business modules, so files stay apart from the media asset workflow.
FILES_DEPENDENCIES = {
    "fireside_kernel": "fireside_kernel",
    "pillow": "PIL",
    "boto3": "boto3",
    "botocore": "botocore",
}
#: The provider plumbing's dependencies, as _declared_dependencies names them, and the import names each provides: the
#: kernel's redaction, httpx for plain endpoint calls, httpx2 under the SDK clients, Pydantic for the catalog records,
#: and pydantic-ai with the Anthropic and OpenAI SDKs of its extras.
LLMKIT_DEPENDENCIES = {
    "fireside_kernel": {"fireside_kernel"},
    "httpx": {"httpx"},
    "httpx2": {"httpx2"},
    "pydantic": {"pydantic"},
    "pydantic_ai_slim": {"pydantic_ai", "anthropic", "openai"},
}
#: The provider SDKs and the HTTP client under them; their clients are built only in fireside_llmkit.
PROVIDER_SDKS = {"anthropic", "openai", "httpx2"}
#: Repository classes are named after what they store. The retired names carried the storage technology as a
#: prefix, Sql<Name>Repository for each repository and Sql before Repositories for the set that holds them.
RETIRED_REPOSITORY_NAME = re.compile(r"\bSql\w*Repositor(?:y|ies)\b")
# Runtime-only plugins loaded dynamically by SQLAlchemy or FastAPI rather than imported directly in source.
RUNTIME_ONLY_DEPENDENCIES = {
    "fireside_store": {"aiosqlite", "greenlet"},
    "fireside_server": {"python_multipart"},
}
# Distribution names that differ from their top-level import (after normalizing hyphens).
IMPORT_NAMES = {
    "fireside": "fireside_cli",
    "markdown_it_py": "markdown_it",
    "pillow": "PIL",
    "pydantic_ai_slim": "pydantic_ai",
    "pyyaml": "yaml",
}


def _import_name(distribution: str) -> str:
    normalized = distribution.lower().replace("-", "_")
    return IMPORT_NAMES.get(normalized, normalized)


MEMBERS = {
    _import_name(manifest.parent.name): manifest.parent
    for root in (LIBS, PACKAGES)
    for manifest in root.glob("*/pyproject.toml")
}
PRODUCT_UNITS = {unit for unit, member in MEMBERS.items() if member.parent == PACKAGES}


def _rel(path: Path) -> str:
    return str(path.relative_to(BACKEND))


def _unit(path: Path) -> str:
    return path.relative_to(BACKEND).parts[3]


def _layer(unit: str | None) -> int | None:
    for i, layer in enumerate(LAYERS):
        if unit in layer:
            return i
    return None


def _source_files() -> list[Path]:
    """Every production module, including Alembic revisions. Tests live beside each member's src/."""
    return sorted(f for root in (LIBS, PACKAGES) for f in root.glob("*/src/**/*.py"))


def _files(*units: str) -> list[Path]:
    return [f for f in _source_files() if _unit(f) in units]


def _imports(files: list[Path]):
    """Yield (file, absolute module name) for every import, including `from package import submodule`."""
    for f in files:
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                for a in node.names:
                    yield f, a.name
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0, f"{_rel(f)}:{node.lineno}: use absolute imports"
                if node.module in MEMBERS:
                    for a in node.names:
                        yield f, f"{node.module}.{a.name}"
                elif node.module:
                    yield f, node.module


def _matches(module: str, names: set[str]) -> bool:
    return any(module == name or module.startswith(name + ".") for name in names)


def _base_names(node: ast.ClassDef) -> set[str]:
    out = set()
    for base in node.bases:
        if isinstance(base, ast.Subscript):
            base = base.value
        if isinstance(base, ast.Name):
            out.add(base.id)
        elif isinstance(base, ast.Attribute):
            out.add(base.attr)
    return out


def test_every_source_file_belongs_to_a_layer():
    unclassified = sorted({_rel(f) for f in _source_files() if _layer(_unit(f)) is None})
    assert not unclassified, "Unclassified source files:\n" + "\n".join(unclassified)


def test_layers_are_one_way():
    bad = []
    for f, module in _imports(_source_files()):
        mine, target = _unit(f), module.split(".")[0]
        if target not in MEMBERS or target == mine:
            continue
        if _layer(target) <= _layer(mine) or (
            mine in HOST_LAUNCH and target == "fireside_server" and not _matches(module, HOST_LAUNCH[mine])
        ):
            bad.append(f"{_rel(f)}: {mine} → {target} ({module})")
    for unit in MEMBERS:
        for target in _workspace_dependencies(unit):
            if _layer(target) <= _layer(unit):
                bad.append(f"{unit}/pyproject.toml: {unit} → {target}")
    assert not bad, "\n".join(bad)


def test_domain_packages_do_no_io():
    bad = [
        f"{_rel(f)}: {module}"
        for f, module in _imports(_files(*DOMAIN))
        if _matches(module, IO_FORBIDDEN)
        or (_matches(module, {"fireside_store"}) and not _matches(module, STORE_PUBLIC))
    ]
    assert not bad, "\n".join(bad)


def test_store_imports_no_business_modules():
    bad = [
        f"{_rel(f)}: {module}"
        for f, module in _imports(_files("fireside_store"))
        if _matches(module, PRODUCT_UNITS - {"fireside_store", "fireside_models"})
    ]
    assert not bad, "The store persists shared models only:\n" + "\n".join(bad)


def test_repositories_carry_no_sql_prefix():
    """Each repository is a <Name>Repository class of fireside_store.repos, and no code, test or guide names the
    retired Sql-prefixed classes, so neither the classes nor stale imports, aliases or references come back."""
    from fireside_bootstrap.bindings import repository_types

    bad = [
        f"Repositories.{member} returns {cls.__module__}.{cls.__qualname__}"
        for member, cls in repository_types().items()
        if not cls.__module__.startswith("fireside_store.repos.")
        or not re.fullmatch(r"[A-Z][A-Za-z]*Repository", cls.__name__)
        or cls.__name__.startswith("Sql")
    ]
    python = [*PACKAGES.rglob("*.py"), *LIBS.rglob("*.py"), *(BACKEND / "tests").rglob("*.py")]
    files = [*python, *(BACKEND / "scripts").rglob("*.py"), *BACKEND.glob("*.md"), *ROOT.glob("*.md")]
    for f in sorted(f for f in files if "__pycache__" not in f.parts):
        for lineno, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            bad.extend(f"{f.relative_to(ROOT)}:{lineno}: {name}" for name in RETIRED_REPOSITORY_NAME.findall(line))
    assert not bad, (
        "Repositories are <Name>Repository classes of fireside_store.repos, with no Sql prefix:\n" + "\n".join(bad)
    )


def test_loro_confined_to_docs():
    others = [f for f in _source_files() if _unit(f) != "fireside_docs"]
    bad = [f"{_rel(f)}: {module}" for f, module in _imports(others) if _matches(module, {"loro", "pycrdt"})]
    assert not bad, "\n".join(bad)


def test_monty_confined_to_calc():
    others = [f for f in _source_files() if _unit(f) != "fireside_calc"]
    bad = [f"{_rel(f)}: {module}" for f, module in _imports(others) if _matches(module, {"pydantic_monty"})]
    assert not bad, "\n".join(bad)


def test_pillow_confined_to_files():
    others = [f for f in _source_files() if _unit(f) != "fireside_files"]
    bad = [f"{_rel(f)}: {module}" for f, module in _imports(others) if _matches(module, {"PIL"})]
    assert not bad, "Image decoding stays inside fireside_files:\n" + "\n".join(bad)


def test_only_gateways_talk_to_providers():
    bad = []
    for f, module in _imports([f for f in _source_files() if _unit(f) not in MODEL_PROVIDER_UNITS]):
        if _matches(module, {"anthropic", "openai", "replicate", "elevenlabs", "stability_sdk", "fireside_llmkit"}):
            bad.append(f"{_rel(f)}: {module}")
        if _matches(module, {"httpx"}) and _unit(f) not in HTTP_CLIENTS:
            bad.append(f"{_rel(f)}: httpx")
    assert not bad, "\n".join(bad)


def test_web_search_client_is_standalone():
    """fireside_websearch installs and runs without Fireside: it imports only the standard library and the
    third-party packages it declares, and declares no Fireside distribution. The authoring search adapter in
    bootstrap keeps the business side and reaches the providers only through it (see the httpx rule above)."""
    project = tomllib.loads((WEB_SEARCH_LIB / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = {re.match(r"[A-Za-z0-9._-]+", dep).group(0).lower().replace("-", "_") for dep in project["dependencies"]}
    bad = [
        f"{_rel(WEB_SEARCH_LIB)}/pyproject.toml: depends on {dep}"
        for dep in sorted(declared)
        if dep.startswith("fireside")
    ]
    for f, module in _imports(_files("fireside_websearch")):
        head = module.split(".")[0]
        if head != "fireside_websearch" and head not in declared and head not in sys.stdlib_module_names:
            bad.append(f"{_rel(f)}: imports {module}")
    assert _files("fireside_websearch"), "No fireside_websearch sources found"
    assert not bad, "The web search client must stay standalone:\n" + "\n".join(bad)


def test_pydantic_ai_provider_modules_only_in_model_provider_units():
    forbidden = {"pydantic_ai.models.anthropic", "pydantic_ai.models.openai", "pydantic_ai.providers"}
    others = [f for f in _source_files() if _unit(f) not in MODEL_PROVIDER_UNITS]
    bad = [f"{_rel(f)}: {module}" for f, module in _imports(others) if _matches(module, forbidden)]
    assert not bad, "\n".join(bad)


def test_provider_sdk_clients_confined_to_llmkit():
    others = [f for f in _source_files() if _unit(f) != "fireside_llmkit"]
    bad = [f"{_rel(f)}: {module}" for f, module in _imports(others) if _matches(module, PROVIDER_SDKS)]
    assert not bad, "Provider SDK clients are built only in fireside_llmkit:\n" + "\n".join(bad)


def test_agents_harness_imports_confined_to_default_impl():
    native = {"pydantic_ai.py", "async_compaction.py"}
    files = [f for f in _files("fireside_agents") if not (f.name in native and f.parent.name == "loops")]
    bad = [
        f"{_rel(f)}: {module}"
        for f, module in _imports(files)
        if _matches(module, {"pydantic_ai", "pydantic_ai_harness"})
    ]
    assert not bad, "\n".join(bad)


def test_turn_service_owns_only_event_stream_state():
    module = ast.parse((MEMBERS["fireside_play"] / "src/fireside_play/service/turns.py").read_text())
    banned = {
        "ConversationWindow",
        "WindowStore",
        "SessionSnapshot",
        "AsyncCompaction",
        "compact",
        "compaction_due",
        "record_compaction",
        "session_tokens",
        "splice",
        "history",
        "FiresideConversationStore",
        "ConversationWindowRepository",
        "messages_json",
        "history_json",
        "session_json",
        "previous_model",
        "compaction",
        "conversation_windows",
    }
    nodes = list(ast.walk(module))
    names = {n.id for n in nodes if isinstance(n, ast.Name)}
    names.update(n.attr for n in nodes if isinstance(n, ast.Attribute))
    names.update(n.arg for n in nodes if isinstance(n, (ast.arg, ast.keyword)))
    names.update(n.name.split(".")[-1] for n in nodes if isinstance(n, ast.alias))
    names.update(n.value for n in nodes if isinstance(n, ast.Constant) and isinstance(n.value, str))
    assert not names & banned, names & banned


def test_worker_contracts_keep_conversation_state_opaque():
    from dataclasses import fields
    from fireside_agents.instance import AgentInstance, InstanceResult
    from fireside_agents.loop import AgentLoop, LoopAgent, LoopCapture, LoopRequest, LoopResult

    assert {n for n in vars(AgentLoop) if not n.startswith("_")} == {"tool_names", "run", "agent"}
    assert "name" in AgentLoop.__annotations__
    assert {n for n in vars(LoopAgent) if not n.startswith("_")} == {"run", "cancel", "close"}
    assert not {"compact", "compaction_due", "record_compaction", "session_tokens"} & vars(AgentInstance).keys()
    for contract in (LoopRequest, LoopResult, LoopCapture, InstanceResult):
        assert not {"messages_json", "history_json", "session_json", "previous_model"} & {
            f.name for f in fields(contract)
        }
    assert {"ephemeral", "ephemeral_prompt"} <= {f.name for f in fields(LoopRequest)}


def test_agents_sdk_imports_confined_to_loop_impls():
    bad = [
        f"{_rel(f)}: {module}"
        for f, module in _imports(_files("fireside_agents"))
        if _matches(module, {"claude_agent_sdk"})
        or (
            _matches(module, {"openai_codex", "codex_cli_bin"})
            and f != MEMBERS["fireside_agents"] / "src/fireside_agents/loops/codex.py"
        )
    ]
    assert not bad, "\n".join(bad)


def test_no_layer_named_directories():
    roots = [member / "src" for member in MEMBERS.values()]
    bad = sorted(
        _rel(d)
        for root in roots
        for d in root.rglob("*")
        if d.is_dir() and d.name in LAYER_NAMED_DIRECTORIES and "__pycache__" not in d.parts
    )
    assert not bad, "Organise modules by business area, not by application/domain/protocol layers:\n" + "\n".join(bad)


def test_services_live_in_service_packages():
    bad = []
    for f in _source_files():
        parts = f.relative_to(BACKEND).parts
        in_service = f.is_relative_to(PACKAGES) and parts[4] == "service"
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef) and "BaseService" in _base_names(node) and not in_service:
                bad.append(f"{_rel(f)}: {node.name}")
    assert not bad, "BaseService subclasses belong in the product package's service/:\n" + "\n".join(bad)


def test_module_internals_do_not_import_service():
    bad = []
    for f, module in _imports([f for f in _source_files() if f.is_relative_to(PACKAGES)]):
        if f.relative_to(BACKEND).parts[4] == "service":
            continue
        if _matches(module, {f"{_unit(f)}.service"}):
            bad.append(f"{_rel(f)}: {module}")
    assert not bad, "Code outside service/ must not depend on its module's services:\n" + "\n".join(bad)


def test_models_are_pure_data():
    allowed = {"pydantic", "pydantic_core", "fireside_kernel", "fireside_docs", "fireside_models"}
    bad = []
    files = _files("fireside_models")
    for f, module in _imports(files):
        if not _matches(module, allowed) and module.split(".")[0] not in sys.stdlib_module_names:
            bad.append(f"{_rel(f)}: imports {module}")
        if _matches(module, {"dataclasses", "pydantic.dataclasses"}):
            bad.append(f"{_rel(f)}: imports {module}; shared models are Pydantic models")
    for f in files:
        for node in ast.parse(f.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ClassDef) and _base_names(node) & {"Protocol", "BaseService"}:
                bad.append(f"{_rel(f)}: {node.name} is an interface or service")
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not (
                node.name in MODEL_FUNCTIONS or (f.name == "ids.py" and re.fullmatch(r"new_[a-z_]+_id", node.name))
            ):
                bad.append(f"{_rel(f)}: function {node.name} is not a whitelisted derivation")
    assert not bad, "\n".join(bad)


def test_workspace_layout_and_package_roots():
    root = tomllib.loads((BACKEND / "pyproject.toml").read_text())
    assert set(root["tool"]["uv"]["workspace"]["members"]) == {"libs/*", "packages/*"}
    assert "project" not in root and "build-system" not in root
    assert not (BACKEND / "src").exists()
    assert set(MEMBERS) == set.union(*LAYERS)
    assert {unit for unit, member in MEMBERS.items() if member.parent == LIBS} == set.union(*LIBRARY_LAYERS)
    sources = root["tool"]["uv"]["sources"]
    assert set(sources) == {member.name for member in MEMBERS.values()}
    assert all(entry == {"workspace": True} for entry in sources.values())
    product_version = tomllib.loads((MEMBERS["fireside_cli"] / "pyproject.toml").read_text())["project"]["version"]
    for unit, member in MEMBERS.items():
        config = tomllib.loads((member / "pyproject.toml").read_text())
        assert config["project"]["name"] == member.name
        assert config["project"]["version"] == product_version
        if member.parent == PACKAGES:
            build = config["tool"]["uv"]["build-backend"]
            assert build.get("module-name", member.name.replace("-", "_")) == unit
            assert "tests" in build["wheel-exclude"]
        src = member / "src"
        assert (src / unit / "py.typed").is_file()
        assert {p.name for p in src.iterdir() if p.name != "__pycache__"} == {unit}
        assert (src / unit / "__init__.py").is_file()
        assert (member / "tests").is_dir() and not list(src.rglob("tests"))


def _provided_imports(req: Requirement) -> set[str]:
    name = _import_name(req.name)
    provided = {name}
    # The llmkit wheel obtains these SDKs through the selected pydantic-ai-slim extras.
    if name == "pydantic_ai":
        provided.update(req.extras & {"anthropic", "openai"})
    return provided


def test_production_imports_have_declared_dependencies():
    bad = []
    for unit in MEMBERS:
        allowed = {unit, *sys.stdlib_module_names}
        for req in _requirements(unit):
            allowed.update(_provided_imports(req))
        for f, module in _imports(_files(unit)):
            if module.split(".")[0] not in allowed:
                bad.append(f"{_rel(f)}: declare the dependency providing {module} in {unit}")
    assert not bad, "\n".join(bad)


def test_declared_dependencies_are_used():
    bad = []
    for unit in MEMBERS:
        imported = {module.split(".")[0] for _, module in _imports(_files(unit))}
        runtime_only = RUNTIME_ONLY_DEPENDENCIES.get(unit, set())
        for req in _requirements(unit):
            normalized = req.name.lower().replace("-", "_")
            if normalized in runtime_only:
                continue
            if not (_provided_imports(req) & imported):
                bad.append(f"{_rel(MEMBERS[unit])}/pyproject.toml: unused dependency {req.name}")
    assert not bad, "\n".join(bad)


def test_integration_rules_reference_existing_tests():
    script = (ROOT / "scripts/test.sh").read_text(encoding="utf-8")
    match = re.search(r"RULES='\n(.*?)\n'", script, re.DOTALL)
    assert match is not None, "Could not locate RULES in scripts/test.sh"
    bad = []
    for line in match.group(1).splitlines():
        if not line.strip():
            continue
        _, backend_tests, frontend_specs = line.split(";")
        for test_path in backend_tests.split():
            if test_path != "all" and not (BACKEND / test_path).is_file():
                bad.append(f"scripts/test.sh: missing backend test {test_path}")
        for spec_path in frontend_specs.split():
            if spec_path != "all" and not (ROOT / "frontend" / spec_path).is_file():
                bad.append(f"scripts/test.sh: missing frontend spec {spec_path}")
    assert not bad, "\n".join(bad)


def test_editor_and_play_have_independent_dependency_graphs():
    forbidden = {
        "fireside_editor": {"fireside_authoring", "fireside_agents", "fireside_llm", "fireside_play"},
        "fireside_play": {"fireside_authoring", "fireside_editor"},
    }
    for unit, excluded in forbidden.items():
        pending = [unit]
        seen = set()
        while pending:
            current = pending.pop()
            if current not in seen:
                seen.add(current)
                pending.extend(_workspace_dependencies(current))
        assert not seen & excluded, f"{unit} pulls in {seen & excluded}"


def test_package_specific_frameworks_have_one_owner():
    owners = {
        "fireside_store": {"sqlalchemy", "alembic", "greenlet", "aiosqlite"},
        "fireside_agents": {"pydantic_ai_harness"},
        "fireside_llm": {"fireside_llmkit"},
        "fireside_bootstrap": {"fireside_files", "fireside_websearch"},
        "fireside_server": {"fastapi", "starlette", "python_multipart"},
        "fireside_cli": {"typer", "uvicorn"},
    }
    for owner, dependencies in owners.items():
        assert dependencies <= _declared_dependencies(owner)
        for unit in MEMBERS.keys() - {owner}:
            assert not dependencies & _declared_dependencies(unit), f"{unit} declares a dependency owned by {owner}"


def test_libs_are_business_free():
    files = sorted(LIBS.glob("*/src/**/*.py"))
    bad = [f"{_rel(f)}: {module}" for f, module in _imports(files) if _matches(module, PRODUCT_UNITS)]
    for f in files:
        for node in ast.parse(f.read_text(encoding="utf-8")).body:
            # Business vocabulary lives in fireside_models: resource identifier types and business events.
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                callee = ast.unparse(node.value.func)
                names = [t.id for t in node.targets if isinstance(t, ast.Name)]
                if callee.endswith("NewType") and any(name.endswith("Id") for name in names):
                    bad.append(f"{_rel(f)}: identifier type {', '.join(names)}")
            if isinstance(node, ast.ClassDef) and "DomainEvent" in _base_names(node):
                bad.append(f"{_rel(f)}: business event {node.name}")
    assert not bad, "Libraries under libs/ must not depend on or define Fireside business code:\n" + "\n".join(bad)


def _requirements(unit: str) -> list[Requirement]:
    project = tomllib.loads((MEMBERS[unit] / "pyproject.toml").read_text())["project"]
    return [Requirement(req) for req in project["dependencies"]]


def _declared_dependencies(unit: str) -> set[str]:
    return {req.name.lower().replace("-", "_") for req in _requirements(unit)}


def _workspace_dependencies(unit: str) -> set[str]:
    return {_import_name(req.name) for req in _requirements(unit)} & MEMBERS.keys()


def test_standalone_libraries_import_only_their_declared_dependencies():
    assert set(STANDALONE_LIBRARIES) == LAYERS[-1]
    bad = []
    for unit, allowed in STANDALONE_LIBRARIES.items():
        if (declared := _declared_dependencies(unit)) != allowed:
            bad.append(f"{unit}: pyproject.toml declares {sorted(declared)}, expected {sorted(allowed)}")
        for f, module in _imports(_files(unit)):
            head = module.split(".")[0]
            if head != unit and head not in allowed and head not in sys.stdlib_module_names:
                bad.append(f"{_rel(f)}: {module}")
    heading = "Standalone libraries import only the standard library and the dependencies they declare:\n"
    assert not bad, heading + "\n".join(bad)


def test_files_library_depends_only_on_kernel_pillow_and_boto3():
    assert _files("fireside_files"), "No fireside_files sources found"
    bad = []
    if (declared := _declared_dependencies("fireside_files")) != set(FILES_DEPENDENCIES):
        bad.append(f"fireside_files: pyproject.toml declares {sorted(declared)}, expected {sorted(FILES_DEPENDENCIES)}")
    allowed = {"fireside_files", *FILES_DEPENDENCIES.values()}
    for f, module in _imports(_files("fireside_files")):
        head = module.split(".")[0]
        if head not in allowed and head not in sys.stdlib_module_names:
            bad.append(f"{_rel(f)}: {module}")
    heading = "fireside_files builds only on the standard library, fireside_kernel, Pillow and boto3/botocore:\n"
    assert not bad, heading + "\n".join(bad)


def test_llmkit_imports_only_its_declared_dependencies():
    assert _files("fireside_llmkit"), "No fireside_llmkit sources found"
    bad = []
    if (declared := _declared_dependencies("fireside_llmkit")) != set(LLMKIT_DEPENDENCIES):
        bad.append(
            f"fireside_llmkit: pyproject.toml declares {sorted(declared)}, expected {sorted(LLMKIT_DEPENDENCIES)}"
        )
    allowed = {"fireside_llmkit"}.union(*LLMKIT_DEPENDENCIES.values())
    for f, module in _imports(_files("fireside_llmkit")):
        head = module.split(".")[0]
        if head not in allowed and head not in sys.stdlib_module_names:
            bad.append(f"{_rel(f)}: {module}")
    heading = "fireside_llmkit builds only on the standard library and the dependencies it declares:\n"
    assert not bad, heading + "\n".join(bad)


async def test_tables_are_classified(tmp_path):
    import sqlite3
    from contextlib import closing

    from fireside_store.database import Database

    db = Database(tmp_path / "fireside.db")
    await db.migrate()
    await db.dispose()
    with closing(sqlite3.connect(tmp_path / "fireside.db")) as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    tables = {n for n in names if not n.startswith("sqlite_") and "_fts" not in n}
    content = {
        "worlds",
        "world_snapshots",
        "world_snapshot_documents",
        "documents",
        "document_body_updates",
        "modules",
        "module_versions",
        "media_assets",
        "rules",
        "rule_snapshots",
    }
    play = {
        "games",
        "seats",
        "game_events",
        "game_reading_cursors",
        "game_state",
        "seat_agent_sessions",
        "seat_agent_messages",
        "seat_agent_instructions",
    }
    ledger = {"llm_usage", "agent_traces"}
    jobs_access = {
        "authoring_sessions",
        "authoring_messages",
        "authoring_proposals",
        "principals",
        "sessions",
        "invites",
        "sample_installs",
        "alembic_version",
    }
    classified = content | play | ledger | jobs_access
    assert tables == classified, f"unclassified: {tables - classified}; gone: {classified - tables}"


def test_openapi_has_no_score_fields(client):
    doc = client.get("/api/v1/openapi.json").json()
    bad = []
    pat = re.compile(r"score|rating|grade|rank|quality", re.I)

    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "properties" and isinstance(v, dict):
                    bad.extend(f"{path}.{name}" for name in v if pat.search(name))
                walk(v, f"{path}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]")

    walk(doc, "")
    assert not bad, bad
    ops = [op.get("operationId") for p in doc["paths"].values() for op in p.values() if isinstance(op, dict)]
    assert len(ops) == len(set(ops)), "duplicate operationId"
    json.dumps(doc)


def test_hosts_define_no_services():
    bad = []
    for f in _files(*HOSTS):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef) and "BaseService" in _base_names(node):
                bad.append(f"{_rel(f)}: {node.name}")
    assert not bad, "BaseService belongs in a business module: \n" + "\n".join(bad)


def test_service_packages_are_registered():
    """The composition root imports every business service package, so each service can be loaded by any host."""
    from fireside_bootstrap.bindings import SERVICE_PACKAGES

    found = {f"{_unit(init)}.service" for init in PACKAGES.glob("*/src/*/service/__init__.py")}
    assert set(SERVICE_PACKAGES) == found


def _repos_write_violations(
    source: str,
    *,
    write_methods: frozenset[str] = frozenset({"add", "save", "update", "delete", "put", "put_model"}),
) -> list[str]:
    """Find write calls on repository chains, including aliases of the repository set."""

    tree = ast.parse(source)
    aliases = {"repos"}
    repository_types = {"Repositories"}

    def on_repos(receiver: ast.expr) -> bool:
        if isinstance(receiver, ast.Name):
            return receiver.id in aliases
        if isinstance(receiver, ast.Attribute):
            return receiver.attr == "repos" or on_repos(receiver.value)
        return False

    assignments = [node for node in ast.walk(tree) if isinstance(node, (ast.Assign, ast.AnnAssign))]
    for node in ast.walk(tree):
        if isinstance(node, ast.arg) and node.annotation:
            annotation = ast.unparse(node.annotation).strip("'\"").split(".")[-1]
            if annotation in repository_types or annotation.endswith(("Repository", "Repos")):
                aliases.add(node.arg)
        if isinstance(node, ast.withitem) and isinstance(node.optional_vars, ast.Name):
            expression = node.context_expr
            if isinstance(expression, ast.Call) and ast.unparse(expression.func).split(".")[-1] in {"write", "read"}:
                aliases.add(node.optional_vars.id)
    while True:
        previous_count = len(aliases)
        for node in assignments:
            if node.value and on_repos(node.value):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                aliases.update(t.id for t in targets if isinstance(t, ast.Name))
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if ast.unparse(node.annotation).strip("'\"").endswith(("Repository", "Repositories", "Repos")):
                    aliases.add(node.target.id)
        if len(aliases) == previous_count:
            break

    bad: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr in write_methods and on_repos(node.func.value):
            bad.append(f"line {node.lineno}: .{node.func.attr}()")
    return bad


def test_hosts_do_not_write_repositories():
    """Business services own every write, including the sample installation record."""
    bad = []
    for f in _files(*HOSTS):
        bad.extend(f"{_rel(f)}: {v}" for v in _repos_write_violations(f.read_text(encoding="utf-8")))
    assert not bad, "Writes must go through a business service: \n" + "\n".join(bad)


def test_repository_write_guard_catches_real_violations():
    violations = _repos_write_violations(
        "\n".join(
            [
                "await self.repos.worlds.add(world)",
                "await c.repos.game_events.delete(event_id)",
                "async with write(c) as repos: await repos.modules.save(draft)",
                "await self.repos.add(x)",
                "async with write(c) as arbitrary: await arbitrary.save(obj)",
                "alias = c.repos.modules",
                "await alias.update(obj)",
                "async def persist(writer: ModuleRepository): await writer.save(obj)",
                "async with write(c) as arbitrary: await arbitrary.sample_installs.add(name='x', version='1', module_id=module_id, module_version_id=version_id)",
            ]
        )
    )
    assert len(violations) == 8, violations
    clean = _repos_write_violations(
        "\n".join(
            [
                "await self.registry.specs()",
                "await u.seats.for_game(ids)",
                "await svc.prepare_update(m)",
                "repos_count = 3",
                "c.gateway.catalog.require(model_id)",
            ]
        )
    )
    assert clean == [], clean
