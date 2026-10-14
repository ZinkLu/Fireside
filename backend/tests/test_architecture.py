"""架构门禁（00-monorepo.md §2、02-principles-and-invariants.md）：依赖单向、领域不做 IO、模式只在预设表、表分类、无评分字段。"""

import ast
import json
import re
from pathlib import Path

LIBS = Path(__file__).resolve().parents[1] / "libs"

LAYERS = [
    {"fireside_cli"},
    {"fireside_server"},
    {"fireside_store"},
    {"fireside_rehearsal", "fireside_export", "fireside_import", "fireside_media", "fireside_authoring"},
    {
        "fireside_memory",
        "fireside_agents",
        "fireside_curation",
        "fireside_insight",
        "fireside_adjudication",
        "fireside_access",
        "fireside_mediagen",
        "fireside_cn_providers",
    },
    {"fireside_world", "fireside_timeline", "fireside_channel", "fireside_llm", "fireside_samples", "fireside_theme"},
    {"fireside_kernel"},
]
# 设计图中允许的同层 / 跨层特例（04-architecture.md §3）
ALLOWED_EXTRA = {
    ("fireside_rehearsal", "fireside_memory"),
    ("fireside_rehearsal", "fireside_curation"),
    ("fireside_rehearsal", "fireside_insight"),
    ("fireside_rehearsal", "fireside_adjudication"),
    ("fireside_media", "fireside_mediagen"),
    ("fireside_mediagen", "fireside_llm"),
    ("fireside_memory", "fireside_llm"),
    ("fireside_import", "fireside_llm"),
    ("fireside_export", "fireside_llm"),
    ("fireside_media", "fireside_llm"),
    ("fireside_rehearsal", "fireside_llm"),
    ("fireside_rehearsal", "fireside_agents"),
    ("fireside_agents", "fireside_llm"),
    # 媒体提供方插件包是 mediagen 的适配层扩展（fireside.media_providers 入口）
    ("fireside_cn_providers", "fireside_mediagen"),
}
DOMAIN = [
    "fireside_authoring",
    "fireside_world",
    "fireside_theme",
    "fireside_timeline",
    "fireside_channel",
    "fireside_memory",
    "fireside_agents",
    "fireside_rehearsal",
    "fireside_curation",
    "fireside_insight",
    "fireside_export",
    "fireside_import",
    "fireside_media",
    "fireside_adjudication",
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


def test_only_gateways_talk_to_providers():
    bad = []
    for pkg in _all_packages():
        # fireside_cn_providers 是 fireside.media_providers 插件包，本身就是提供方适配层
        if pkg in ("fireside_llm", "fireside_mediagen", "fireside_cn_providers"):
            continue
        for f, mod in _imports(pkg):
            if mod in {"anthropic", "openai", "replicate", "elevenlabs", "stability_sdk"}:
                bad.append(f"{f.relative_to(LIBS)}: {mod}")
            if mod == "httpx" and pkg not in ("fireside_server", "fireside_cli"):
                bad.append(f"{f.relative_to(LIBS)}: httpx")
    assert not bad, "\n".join(bad)


def test_pydantic_ai_provider_modules_only_in_llm():
    """D-053：pydantic-ai 的提供方模型 / provider 只在 fireside_llm 里构造；agents 只用核心（Agent / Tool / 消息）。"""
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
    """harness 是第二公民：fireside_agents 里 import pydantic-ai / pydantic-ai-harness 的只有
    pydantic-ai 实现（loops/pydantic_ai.py）；契约（loop.py）、注册表（loops/__init__.py）、工具目录
    （tools.py）与技能发现（harness.py）保持中立。"""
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
    """SDK harness 的第三方包只在自己的实现模块里 import（延迟到调用时也要被看见）：claude_agent_sdk
    只在 loops/claude_sdk.py，openai_codex 只在 loops/codex.py。"""
    allowed = {"claude_sdk.py": "claude_agent_sdk", "codex.py": "openai_codex"}
    root = next(LIBS.glob("*/src/fireside_agents"))
    bad = []
    for f in root.rglob("*.py"):
        allowed_pkgs = {v for k, v in allowed.items() if f.name == k and f.parent.name == "loops"}
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            bad.extend(
                f"{f.relative_to(LIBS)}: {n}"
                for n in names
                if n in ("claude_agent_sdk", "openai_codex") and n not in allowed_pkgs
            )
    assert not bad, "\n".join(bad)


def test_mode_literals_only_in_presets():
    """INV-3：编剧 / 跑团的差别只出现在预设表（以及 server DTO 与示例数据）。"""
    allowed = (
        "permissions/presets.py",
        "fireside_server/",
        "fireside_samples/",
        "/tests/",
        "fireside_import/application/script.py",
        "fireside_export/",
        "fireside_store/testing.py",
    )
    bad = []
    for f in LIBS.rglob("*.py"):
        rel = str(f)
        if any(a in rel for a in allowed):
            continue
        text = f.read_text(encoding="utf-8")
        for lit in ('"trpg"', "'trpg'", '"screenwriter"', "'screenwriter'"):
            if lit in text:
                bad.append(f"{f.relative_to(LIBS)}: {lit}")
    assert not bad, "\n".join(bad)


async def test_tables_are_classified(tmp_path):
    """INV-4（V-4a）：资产表只有五张；其余表都被显式归类。出现未分类的新表即失败。"""
    import sqlite3
    from contextlib import closing

    from fireside_store import Database

    db = Database(tmp_path / "fireside.db")
    await db.migrate()
    await db.dispose()
    with closing(sqlite3.connect(tmp_path / "fireside.db")) as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    tables = {n for n in names if not n.startswith("sqlite_") and "_fts" not in n}
    assets = {"facts", "fact_knowledge", "fact_terminations", "events", "event_audience"}
    structure = {
        "worlds",
        "entities",
        "character_profiles",
        "channels",
        "seats",
        "sub_channels",
        "sub_channel_members",
        "timelines",
        "acts",
        "branches",
        "act_records",
        "runs",
        "advance_tasks",
    }
    metadata = {"fact_candidates", "conflicts", "reminders", "annotations", "fact_references", "agent_profiles"}
    ledger_cache = {"llm_usage", "distill_cache", "monologue_cache", "embedding_cache", "derived_cache", "agent_traces"}
    jobs_access = {
        "authoring_sessions",
        "authoring_messages",
        "authoring_proposals",
        "exports",
        "works",
        "work_versions",
        "imports",
        "import_items",
        "import_chunks",
        "principals",
        "sessions",
        "invites",
        "settings",
        "sample_installs",
        "schema_migrations",
        "alembic_version",
        "_purge_worlds",
    }
    media = {
        "media_assets",
        "media_bindings",
        "media_binding_knowledge",
        "media_style_presets",
        "media_generations",
        "media_voice_profiles",
        "media_voice_lines",
    }
    themes = {"theme_templates", "story_themes"}
    classified = assets | structure | metadata | ledger_cache | jobs_access | media | themes
    assert tables - classified == set(), f"unclassified tables: {tables - classified}"


def test_openapi_has_no_score_fields(client):
    """INV-8（V-8b）：任何响应 schema 字段名不含 score / rating / grade / rank / quality。"""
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
