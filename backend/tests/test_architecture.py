"""Package dependencies, domain isolation, database classification and public contracts."""

import ast
import json
import re
from pathlib import Path

LIBS = Path(__file__).resolve().parents[1] / "libs"

LAYERS = [
    {"fireside_cli"},
    {"fireside_server"},
    {"fireside_store"},
    {"fireside_access", "fireside_authoring", "fireside_media"},
    {"fireside_play"},
    {"fireside_agents"},
    {"fireside_world", "fireside_llm", "fireside_samples"},
    {"fireside_docs"},
    {"fireside_kernel"},
    {"fireside_ioc"},
]
ALLOWED_EXTRA: set[tuple[str, str]] = set()
DOMAIN = [
    "fireside_authoring",
    "fireside_docs",
    "fireside_world",
    "fireside_agents",
    "fireside_play",
    "fireside_media",
    "fireside_access",
]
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
    "fireside_store",
    "fireside_server",
}


def _layer(pkg):
    for i, layer in enumerate(LAYERS):
        if pkg in layer:
            return i
    return None


def _imports(pkg):
    root = next(LIBS.glob(f"*/src/{pkg}"))
    for f in root.rglob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    yield f, a.name.split(".")[0]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                yield f, node.module.split(".")[0]


def _all_packages():
    return [p.name for p in LIBS.glob("*/src/fireside_*") if p.is_dir()]


def test_layers_are_one_way():
    bad = []
    for pkg in _all_packages():
        mine = _layer(pkg)
        assert mine is not None, f"Unclassified package: {pkg}"
        for f, mod in _imports(pkg):
            if not mod.startswith("fireside_") or mod == pkg:
                continue
            other = _layer(mod)
            if other is None or mine is None:
                continue
            if other < mine or (other == mine and (pkg, mod) not in ALLOWED_EXTRA):
                if (pkg, mod) not in ALLOWED_EXTRA:
                    bad.append(f"{f.relative_to(LIBS)}: {pkg} → {mod}")
    assert not bad, "\n".join(bad)


def test_domain_packages_do_no_io():
    bad = [f"{f.relative_to(LIBS)}: {mod}" for pkg in DOMAIN for f, mod in _imports(pkg) if mod in IO_FORBIDDEN]
    assert not bad, "\n".join(bad)


def test_loro_confined_to_docs():
    bad = [
        f"{f.relative_to(LIBS)}: {mod}"
        for pkg in _all_packages()
        if pkg != "fireside_docs"
        for f, mod in _imports(pkg)
        if mod in {"loro", "pycrdt"}
    ]
    assert not bad, "\n".join(bad)


def test_only_gateways_talk_to_providers():
    bad = []
    for pkg in _all_packages():
        if pkg == "fireside_llm":
            continue
        for f, mod in _imports(pkg):
            if mod in {"anthropic", "openai", "replicate", "elevenlabs", "stability_sdk"}:
                bad.append(f"{f.relative_to(LIBS)}: {mod}")
            if mod == "httpx" and pkg not in ("fireside_server", "fireside_cli"):
                bad.append(f"{f.relative_to(LIBS)}: httpx")
    assert not bad, "\n".join(bad)


def test_pydantic_ai_provider_modules_only_in_llm():
    forbidden = ("pydantic_ai.models.anthropic", "pydantic_ai.models.openai", "pydantic_ai.providers")
    bad = []
    for pkg in _all_packages():
        if pkg == "fireside_llm":
            continue
        root = next(LIBS.glob(f"*/src/{pkg}"))
        for f in root.rglob("*.py"):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                bad.extend(f"{f.relative_to(LIBS)}: {n}" for n in names if n.startswith(forbidden))
    assert not bad, "\n".join(bad)


def test_agents_harness_imports_confined_to_default_impl():
    allowed = {"pydantic_ai.py"}
    root = next(LIBS.glob("*/src/fireside_agents"))
    bad = []
    for f in root.rglob("*.py"):
        if f.name in allowed and f.parent.name == "loops":
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            bad.extend(
                f"{f.relative_to(LIBS)}: {n}" for n in names if n.startswith(("pydantic_ai", "pydantic_ai_harness"))
            )
    assert not bad, "\n".join(bad)


def test_agents_sdk_imports_confined_to_loop_impls():
    root = next(LIBS.glob("*/src/fireside_agents"))
    bad = []
    for f in root.rglob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            bad.extend(f"{f.relative_to(LIBS)}: {n}" for n in names if n in ("claude_agent_sdk", "openai_codex"))
    assert not bad, "\n".join(bad)


async def test_tables_are_classified(tmp_path):
    import sqlite3
    from contextlib import closing

    from fireside_store import Database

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
    play = {"games", "seats", "game_events", "game_knowledge", "game_state", "seat_agent_sessions"}
    ledger = {"llm_usage", "agent_traces"}
    jobs_access = {
        "authoring_sessions",
        "authoring_messages",
        "authoring_proposals",
        "principals",
        "sessions",
        "invites",
        "settings",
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


def test_server_defines_no_services():
    root = next(LIBS.glob("*/src/fireside_server"))
    bad = []
    for f in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ClassDef):
                continue
            for base in node.bases:
                name = base.id if isinstance(base, ast.Name) else base.attr if isinstance(base, ast.Attribute) else None
                if name == "BaseService":
                    bad.append(f"{f.name}: {node.name}")
    assert not bad, "BaseService belongs in a domain package: \n" + "\n".join(bad)


def _repos_write_violations(
    source: str,
    *,
    allowed_call: str | None = None,
    write_methods: frozenset[str] = frozenset({"add", "save", "update", "delete", "put", "put_model"}),
) -> list[str]:
    """Find write calls on repository chains, including aliases of the repository set."""

    tree = ast.parse(source)
    aliases = {"repos"}
    repository_types = {"SqlRepositories", "Repositories"}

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
        if node.func.attr in write_methods and on_repos(node.func.value) and ast.unparse(node.func) != allowed_call:
            bad.append(f"line {node.lineno}: .{node.func.attr}()")
    return bad


def test_server_does_not_write_repositories():
    """Domain services own content writes. Sample installation may record its install receipt."""
    root = next(LIBS.glob("*/src/fireside_server"))
    bad = []
    for f in sorted(root.rglob("*.py")):
        source = f.read_text(encoding="utf-8")
        allowed = "c.repos.sample_installs.add" if f.name == "samples.py" else None
        bad.extend(f"{f.relative_to(LIBS)}: {v}" for v in _repos_write_violations(source, allowed_call=allowed))
    assert not bad, "Server writes must go through a domain service: \n" + "\n".join(bad)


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
                "async with write(c) as arbitrary: await arbitrary.settings.put_model(key, value)",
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
                "c.gateway.settings.put(update)",
            ]
        )
    )
    assert clean == [], clean
