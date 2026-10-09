"""``fireside`` 命令行（16-cli-and-samples.md §4.1）。

CLI 子命令 = 用例的另一个入口（AC-CLI-04）：在同一进程内复用 ``fireside_server.Container``，不经 HTTP。
每个子命令是同步的 typer 命令，命令体是一个 ``asyncio.run`` 跑完的协程（全异步栈，D-056）。
本模块不配置 logging（由入口 / 使用者自行配置）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
import webbrowser
from collections.abc import AsyncGenerator, Coroutine
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

import typer
from fireside_kernel.ids import ActId, ChannelId, RunId, SeatId, WorldId

if TYPE_CHECKING:
    from fireside_agents import AgentProfile, AgentTrace
    from fireside_export import ExportKind
    from fireside_import import ImportJob
    from fireside_import.application.module_loader import LoadResult
    from fireside_media import GcReport, IntegrityCheck
    from fireside_rehearsal.application.preview import TurnPreview
    from fireside_server import Container, FiresideConfig
    from fireside_server.composition import InstalledSample
    from fireside_server.doctor import DoctorCheck
    from fireside_store import Database, MigrationReport
    from fireside_store.workspace_backup import WorkspaceBackup

    from fireside_cli.bench import BenchMode

logger = logging.getLogger(__name__)

app = typer.Typer(help="Fireside：本地优先的叙事推演工作台", no_args_is_help=True)
db_app = typer.Typer(help="数据库：迁移 / 备份 / 恢复")
export_app = typer.Typer(help="导出模组或剧本")
import_app = typer.Typer(help="导入模组或规则书")
media_app = typer.Typer(help="素材：清理与检查")
openapi_app = typer.Typer(help="OpenAPI 文档")
config_app = typer.Typer(help="配置")
bench_app = typer.Typer(help="地基验证台（只给观测值）")
agents_app = typer.Typer(help="Agent 实例：档案、试调用、调用记录（20-agents.md）")
for sub, name in (
    (db_app, "db"),
    (export_app, "export"),
    (import_app, "import"),
    (media_app, "media"),
    (openapi_app, "openapi"),
    (config_app, "config"),
    (bench_app, "bench"),
    (agents_app, "agents"),
):
    app.add_typer(sub, name=name)

EXIT_OK, EXIT_FAILURE, EXIT_USAGE, EXIT_DOCTOR, EXIT_PROVIDER, EXIT_MIGRATION, EXIT_BUDGET = 0, 1, 2, 3, 4, 5, 6


class _State:
    home: Path | None = None
    config_paths: list[str] | None = None
    json_output: bool = False


state = _State()


@app.callback()
def main(
    home: Path | None = typer.Option(None, "--home", envvar="FIRESIDE_HOME", help="数据目录（缺省 ~/.fireside）"),
    config: list[str] = typer.Option(None, "--config", "-c", help="YAML 配置文件或目录；可重复，后者覆盖前者"),
    json_output: bool = typer.Option(False, "--json", help="机器可读输出"),
) -> None:
    state.home = home
    state.config_paths = list(config) if config else None
    state.json_output = json_output


T = TypeVar("T")


def _settings(**overrides: object) -> FiresideConfig:
    from fireside_server import load_settings

    return load_settings(state.config_paths, home=state.home, overrides=overrides or None)


def _container(**overrides: object) -> Container:
    from fireside_server import Container

    return Container(_settings(**overrides))


@asynccontextmanager
async def _started(**overrides: object) -> AsyncGenerator[Container, None]:
    """构造容器 → 迁移 / 绑定数据库 / 启动恢复 → 命令体 → 关停。"""
    c = _container(**overrides)
    await c.start()
    try:
        yield c
    finally:
        await c.shutdown()


def _run(coro: Coroutine[Any, Any, T]) -> T:
    """跑一个命令体；领域错误按退出码约定退出。"""
    try:
        return asyncio.run(coro)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
        raise


def _out(data: object) -> None:
    if state.json_output or isinstance(data, (dict, list)):
        typer.echo(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    else:
        typer.echo(str(data))


def _fail(exc: BaseException) -> None:
    from fireside_kernel.errors import DomainError, ErrorCode

    if isinstance(exc, DomainError):
        code = {
            ErrorCode.E_PROVIDER_UNAVAILABLE: EXIT_PROVIDER,
            ErrorCode.E_PROVIDER_REJECTED: EXIT_PROVIDER,
            ErrorCode.E_BUDGET_EXCEEDED: EXIT_BUDGET,
        }.get(exc.code, EXIT_FAILURE)
        typer.echo(f"{exc.code.value}: {exc.message}", err=True)
        raise typer.Exit(code)


# ------------------------------------------------------------------ serve / demo / doctor
@app.command()
def serve(
    host: str | None = typer.Option(None, "--host", help="监听地址（缺省 server.bind）"),
    port: int | None = typer.Option(None, "--port", help="端口（缺省 server.port）"),
    open_browser: bool = typer.Option(False, "--open", help="启动后打开浏览器"),
    open_url: str | None = typer.Option(None, "--open-url", help="启动后打开的路径"),
    dev: bool = typer.Option(False, "--dev", help="开发模式：不托管静态资源"),
    no_migrate: bool = typer.Option(False, "--no-migrate", help="不自动迁移"),
) -> None:
    """启动服务（单进程；workers=1，见 D-001）。"""
    import uvicorn
    from fireside_server import create_app
    from fireside_server.config import write_template

    overrides: dict[str, Any] = {"server": {}}
    if host:
        overrides["server"]["bind"] = host
    if port is not None:
        overrides["server"]["port"] = port
    if no_migrate:
        overrides["storage"] = {"auto_migrate": False}
    if dev:
        overrides["server"]["static_dir"] = "/nonexistent"
    try:
        cfg = _settings(**overrides)
        write_template(cfg.home_path)
        application = create_app(cfg)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
        raise
    url = f"http://{cfg.server.bind}:{cfg.server.port}{open_url or '/'}"
    if open_browser or open_url:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001 - 无桌面环境
            typer.echo(url)
    typer.echo(f"Fireside → {url}")
    uvicorn.run(application, host=cfg.server.bind, port=cfg.server.port, workers=1, log_config=None)


@app.command()
def demo(
    name: str = typer.Option("gray-harbor", "--name"),
    no_open: bool = typer.Option(False, "--no-open"),
    fresh: bool = typer.Option(False, "--fresh"),
) -> None:
    """安装示例世界并启动；没有任何可用提供方时自动改用离线测试模型（AC-CLI-03）。"""
    from fireside_llm import CallContext
    from fireside_server.composition import CompositionService

    use_test = False
    try:
        _container().gateway.resolve_model("actor_turn", CallContext())
    except Exception:  # noqa: BLE001
        typer.echo("没有可用的模型钥匙：使用离线测试模型（占位演出）。加一把钥匙或接本地模型即可真演。")
        use_test = True

    async def body() -> tuple[InstalledSample, bool]:
        async with _started(**({"model": "test"} if use_test else {})) as c:
            return await (await c.load(CompositionService)).install_sample(name, fresh=fresh)

    ids, created = _run(body())
    typer.echo(f"示例{'已安装' if created else '已存在'}：{asdict(ids)}")
    if use_test:
        import os

        os.environ["FIRESIDE_MODEL"] = "test"
    serve(
        host=None,
        port=None,
        open_browser=not no_open,
        open_url=f"/channels/{ids.channel_id}",
        dev=False,
        no_migrate=False,
    )


@app.command()
def doctor() -> None:
    """检查数据库、迁移、密钥、提供方、磁盘、素材文件、静态资源。任一失败退出码 3。"""
    import fireside_server
    from fireside_server.doctor import run_checks

    async def body() -> list[DoctorCheck]:
        async with _started() as c:
            c.static_dir = (
                Path(c.config.server.static_dir)
                if c.config.server.static_dir
                else Path(fireside_server.__file__).parent / "static"
            )
            return await run_checks(c)

    checks = _run(body())
    if state.json_output:
        _out({"checks": [asdict(x) for x in checks]})
    else:
        for ch in checks:
            mark = "✓" if ch.ok else "✗"
            typer.echo(f"{mark} {ch.name}: {ch.detail}" + (f"  → {ch.fix_hint}" if not ch.ok and ch.fix_hint else ""))
    if not all(ch.ok for ch in checks):
        raise typer.Exit(EXIT_DOCTOR)


# ------------------------------------------------------------------ config
@config_app.command("show")
def config_show() -> None:
    """打印合并后的配置（YAML 多文件 + 环境变量 + 缺省；密钥不在其中）。"""
    from fireside_kernel.config import collect_config_files

    cfg = _settings()
    typer.echo("# files: " + ", ".join(str(p) for p in collect_config_files(state.config_paths, home=state.home)))
    _out(cfg.model_dump(by_alias=True, mode="json"))


@config_app.command("init")
def config_init() -> None:
    """在数据目录写出 config.yaml 模板（已存在则不覆盖）。"""
    from fireside_server.config import write_template

    cfg = _settings()
    path = write_template(cfg.home_path)
    typer.echo(str(path) if path else "config.yaml 已存在")


# ------------------------------------------------------------------ db
def _database() -> tuple[FiresideConfig, Database]:
    from fireside_store import Database

    cfg = _settings()
    return cfg, Database(cfg.storage.db_path or cfg.home_path / "fireside.db")


@db_app.command("migrate")
def db_migrate() -> None:
    _cfg, db = _database()

    async def body() -> MigrationReport:
        try:
            return await db.migrate()
        finally:
            await db.dispose()

    try:
        rep = asyncio.run(body())
    except Exception as exc:  # noqa: BLE001
        typer.echo(f"迁移失败：{exc}", err=True)
        raise typer.Exit(EXIT_MIGRATION) from exc
    _out({"applied": rep.applied, "backup": rep.backup, "stamped_legacy": rep.stamped_legacy})


@db_app.command("backup")
def db_backup(
    out: Path | None = typer.Option(None, "--out"),
    with_blobs: bool = typer.Option(False, "--with-blobs", help="备份数据库、原素材和导入/导出产物"),
) -> None:
    cfg, db = _database()
    extension = "zip" if with_blobs else "db"
    target = out or cfg.home_path / "backups" / f"fireside-{time.strftime('%Y%m%d-%H%M%S')}.{extension}"
    target.parent.mkdir(parents=True, exist_ok=True)

    async def body() -> Path:
        try:
            if with_blobs:
                return await _workspace_backup(cfg, db).backup(target)
            return await db.backup(target)
        finally:
            await db.dispose()

    note = "含数据库、原素材、导入/导出产物与作品版本" if with_blobs else "素材在 blobs/ 目录，请一并复制"
    _out({"backup": str(_run(body())), "note": note})


def _workspace_backup(cfg: FiresideConfig, db: Database) -> WorkspaceBackup:
    from fireside_store.workspace_backup import WorkspaceBackup

    return WorkspaceBackup(
        db=db,
        blobs=Path(cfg.storage.blobs_dir or cfg.home_path / "blobs"),
        imports=Path(cfg.import_.imports_dir or cfg.home_path / "imports"),
        exports=Path(cfg.export.exports_dir or cfg.home_path / "exports"),
        publications=cfg.home_path / "publications",
    )


@db_app.command("restore")
def db_restore(file: Path, yes: bool = typer.Option(False, "--yes")) -> None:
    if not yes:
        typer.echo("恢复会替换当前数据库（会先自动备份）。确认请加 --yes", err=True)
        raise typer.Exit(EXIT_USAGE)
    cfg, db = _database()

    async def body() -> None:
        import zipfile

        from fireside_store.process_lock import DatabaseProcessLock

        lock = DatabaseProcessLock(db.path)
        try:
            await asyncio.to_thread(lock.acquire)
            if file.suffix.lower() == ".zip" or await asyncio.to_thread(zipfile.is_zipfile, file):
                before = cfg.home_path / "backups" / f"before-restore-{time.time_ns()}.zip"
                await _workspace_backup(cfg, db).restore(file, before_backup=before)
            else:
                await db.restore(file)
        finally:
            await db.dispose()
            lock.release()

    _run(body())
    typer.echo("已恢复")


# ------------------------------------------------------------------ export / import
@export_app.command("module")
def export_module(
    world_id: str, format: str = typer.Option("json", "--format"), out: Path | None = typer.Option(None, "--out")
) -> None:
    _export("module", {"world_id": world_id}, format, out)


@export_app.command("script")
def export_script(
    branch_id: str, format: str = typer.Option("json", "--format"), out: Path | None = typer.Option(None, "--out")
) -> None:
    _export("script", {"branch_id": branch_id}, format, out)


def _export(kind: ExportKind, target: dict[str, str], fmt: str, out: Path | None) -> None:
    from fireside_export import LlmProseGateway
    from fireside_export.application import ExportService
    from fireside_store import transaction_scope

    async def body() -> bytes:
        async with _started() as c:
            exports = await c.load(ExportService)
            async with transaction_scope():
                job = await exports.create_export(kind=kind, target=target, format=fmt)
            if job.status != "ready":
                job = await exports.render_export(job.id, prose=LlmProseGateway(c.gateway))
            d = await exports.open_download(job.id)
            return await asyncio.to_thread(d.stream.read)

    data = _run(body())
    if out:
        out.write_bytes(data)
        typer.echo(str(out))
    else:
        sys.stdout.buffer.write(data)


@import_app.command("module")
def import_module(file: Path, into: str | None = typer.Option(None, "--into")) -> None:
    from fireside_import.application import ModuleLoaderService
    from fireside_media.application import MediaRestoreService
    from fireside_store import transaction_scope

    async def body() -> LoadResult:
        async with _started() as c:
            loader = await c.load(ModuleLoaderService)
            restorer = (await c.load(MediaRestoreService)).restore_imported_asset
            data = await asyncio.to_thread(file.read_bytes)
            async with transaction_scope():
                return await loader.load_module(
                    data,
                    filename=file.name,
                    into_world_id=WorldId(into) if into else None,
                    restorer=restorer,
                    files=c.import_files,
                )

    res = _run(body())
    _out({"world_id": res.world_id, "job_id": res.job.id, "status": res.job.status, "hint": res.hint})


@import_app.command("rulebook")
def import_rulebook(
    file: Path,
    world: str | None = typer.Option(None, "--world"),
    accept_all: bool = typer.Option(False, "--accept-all"),
    allow_pdf: bool = typer.Option(False, "--allow-pdf"),
) -> None:
    from fireside_import.application import ImportReviewService, ImportRunnerService, RulebookImportService
    from fireside_store import transaction_scope

    if allow_pdf:
        typer.echo("提示：仅本次进程允许 PDF 导入。请只导入你有权使用的材料（PRD §12.4）。")

    async def body() -> ImportJob:
        async with _started(**({"policy": {"import_allow_pdf": True}} if allow_pdf else {})) as c:
            data = await asyncio.to_thread(file.read_bytes)
            review = await c.load(ImportReviewService)
            async with transaction_scope():
                job = await (await c.load(RulebookImportService)).start_rulebook_import(
                    data,
                    filename=file.name,
                    config=c.config.import_,
                    into_world_id=WorldId(world) if world else None,
                    pdf=c.pdf_extractor,
                    files=c.import_files,
                )
            runner = await c.load(ImportRunnerService)
            await runner.continue_import(job.id, (await c.importers()).get("rulebook"))
            if accept_all:
                async with transaction_scope():
                    await review.accept_items(job.id, None)
            return (await review.get_import(job.id)).job

    job = _run(body())
    _out({"job_id": job.id, "status": job.status, "world_id": job.world_id})


# ------------------------------------------------------------------ media / openapi
@media_app.command("gc")
def media_gc(dry_run: bool = typer.Option(True, "--dry-run/--no-dry-run")) -> None:
    from fireside_media.application import MediaGcService
    from fireside_store import transaction_scope

    async def body() -> GcReport:
        async with _started() as c:
            gc = await c.load(MediaGcService)
            async with transaction_scope():
                return await gc.gc_blobs(dry_run=dry_run)

    r = _run(body())
    _out({"scanned": r.scanned, "orphans": r.orphans, "freed_bytes": r.freed_bytes, "dry_run": r.dry_run})


@media_app.command("check")
def media_check() -> None:
    from fireside_media.application import MediaGcService

    async def body() -> list[IntegrityCheck]:
        async with _started() as c:
            return await (await c.load(MediaGcService)).integrity_check()

    _out([asdict(x) for x in _run(body())])


@openapi_app.command("export")
def openapi_export(out: Path = typer.Option(Path("openapi.json"), "--out")) -> None:
    from fireside_server import create_app, openapi_document

    application = create_app(_settings(model="test"))
    out.write_text(json.dumps(openapi_document(application), ensure_ascii=False, indent=2), encoding="utf-8")
    typer.echo(str(out))


# ------------------------------------------------------------------ agents
@agents_app.command("list")
def agents_list(channel_id: str) -> None:
    """列出一部剧本里每个 Agent 实例的有效档案。"""
    from fireside_agents.application import AgentProfileService

    async def body() -> list[AgentProfile]:
        async with _started() as c:
            return await (await c.load(AgentProfileService)).effective_profiles(ChannelId(channel_id))

    _out(
        [
            {
                "role": p.role,
                "seat_id": p.seat_id,
                "persisted": p.persisted,
                "version": p.version,
                "tools": list(p.effective_tools),
                "monologue": p.monologue.mode,
                "worldview": p.worldview,
            }
            for p in _run(body())
        ]
    )


@agents_app.command("invoke")
def agents_invoke(
    channel_id: str,
    seat: str = typer.Option(..., "--seat", help="角色席位 id"),
    act: str | None = typer.Option(None, "--act", help="缺省 = 正传草稿幕（没有则最新一幕）"),
) -> None:
    """试调用：让该席位的实例在一幕上跑一回合，不落事件，只写调用记录。"""
    from fireside_rehearsal.application import RehearsalPreviewService
    from fireside_server.routers.agents import _default_act
    from fireside_timeline.application import TimelineService

    async def body() -> TurnPreview:
        async with _started() as c:
            act_id = (
                ActId(act) if act else await _default_act(c.repos, await c.load(TimelineService), ChannelId(channel_id))
            )
            return await (await c.load(RehearsalPreviewService)).preview_turn(seat_id=SeatId(seat), act_id=act_id)

    p = _run(body())
    _out(
        {
            "act_id": p.act_id,
            "inner_monologues": list(p.inner_monologues),
            "speech": p.output.speech,
            "action": p.output.action,
            "tools": [t.to_dict() for t in p.trace.tool_calls],
            "trace_id": p.trace.id,
            "tokens": [p.trace.tokens_in, p.trace.tokens_out],
        }
    )


@agents_app.command("traces")
def agents_traces(
    channel_id: str,
    run: str | None = typer.Option(None, "--run"),
    act: str | None = typer.Option(None, "--act"),
    seat: str | None = typer.Option(None, "--seat"),
    limit: int = typer.Option(20, "--limit"),
) -> None:
    """最近的调用记录（工具调用、内心独白、用量）。"""
    from fireside_agents.application import AgentProfileService

    async def body() -> list[AgentTrace]:
        async with _started() as c:
            return await (await c.load(AgentProfileService)).list_traces(
                ChannelId(channel_id),
                run_id=RunId(run) if run else None,
                act_id=ActId(act) if act else None,
                seat_id=SeatId(seat) if seat else None,
                limit=limit,
            )

    _out(
        [
            {
                "id": t.id,
                "role": t.role,
                "seat_id": t.seat_id,
                "outcome": t.outcome,
                "dry_run": t.dry_run,
                "tools": [x.name for x in t.tool_calls],
                "inner_monologues": list(t.inner_monologues),
                "tokens": [t.tokens_in, t.tokens_out],
                "started_at": t.started_at,
            }
            for t in _run(body())
        ]
    )


@agents_app.command("prune")
def agents_prune(days: int | None = typer.Option(None, "--days", help="缺省 = agents.trace_retention_days")) -> None:
    """清掉旧的调用记录（缓存与支撑类，可清空）。"""
    from fireside_agents.application import AgentProfileService
    from fireside_store import transaction_scope

    async def body() -> int:
        async with _started() as c:
            profiles = await c.load(AgentProfileService)
            async with transaction_scope():
                return await profiles.prune_traces(days or c.config.agents.trace_retention_days)

    _out({"pruned": _run(body())})


# ------------------------------------------------------------------ bench
@bench_app.command("foundation")
def bench_foundation(
    sample: str = typer.Option("gray-harbor", "--sample"),
    acts: int = typer.Option(12, "--acts"),
    fork_at: int = typer.Option(3, "--fork-at"),
    axis: str = typer.Option("information", "--axis"),
    budget_usd: float = typer.Option(5.0, "--budget-usd"),
    out: Path = typer.Option(Path("bench-reports"), "--out"),
    allow_test: bool = typer.Option(False, "--allow-test"),
    continuity_guard: bool = typer.Option(
        False, "--continuity-guard", help="开启物理连续性守卫（检查 + 至多重写一次）"
    ),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    """两线各推若干幕并对照：输出逐幕差异条数、早期设定被引用数等观测值（不给结论）。"""
    from fireside_cli.bench import run_foundation

    if (_settings().llm.model or "") == "test" and not allow_test:
        typer.echo("bench 需要真实模型；流水线自检请加 --allow-test", err=True)
        raise typer.Exit(EXIT_USAGE)

    async def body() -> dict[str, Any]:
        async with _started() as c:
            return await run_foundation(
                c,
                sample=sample,
                acts=acts,
                fork_at=fork_at,
                budget_usd_micros=int(budget_usd * 1_000_000),
                out_dir=out,
                confirm=yes,
                axis=axis,
                continuity_guard=continuity_guard,
            )

    _out(_run(body()))


def _single_bench(
    mode: BenchMode, sample: str, acts: int, budget_usd: float, out: Path, allow_test: bool, yes: bool
) -> None:
    from fireside_cli.bench import run_bench

    if (_settings().llm.model or "") == "test" and not allow_test:
        typer.echo("bench 需要真实模型；流水线自检请加 --allow-test", err=True)
        raise typer.Exit(EXIT_USAGE)

    async def body() -> dict[str, Any]:
        async with _started() as c:
            return await run_bench(
                c,
                mode=mode,
                sample=sample,
                acts=acts,
                fork_at=0,
                budget_usd_micros=int(budget_usd * 1_000_000),
                out_dir=out,
                confirm=yes,
            )

    _out(_run(body()))


@bench_app.command("persona-drift")
def bench_persona_drift(
    sample: str = typer.Option("gray-harbor", "--sample"),
    acts: int = typer.Option(12, "--acts"),
    budget_usd: float = typer.Option(5.0, "--budget-usd"),
    out: Path = typer.Option(Path("bench-reports"), "--out"),
    allow_test: bool = typer.Option(False, "--allow-test"),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    """固定方向序列的逐幕角色发言距离与原文。"""
    _single_bench("persona-drift", sample, acts, budget_usd, out, allow_test, yes)


@bench_app.command("context-growth")
def bench_context_growth(
    sample: str = typer.Option("gray-harbor", "--sample"),
    acts: int = typer.Option(12, "--acts"),
    budget_usd: float = typer.Option(5.0, "--budget-usd"),
    out: Path = typer.Option(Path("bench-reports"), "--out"),
    allow_test: bool = typer.Option(False, "--allow-test"),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    """固定方向序列的输入 tokens、hydration 截断与上下文窗口。"""
    _single_bench("context-growth", sample, acts, budget_usd, out, allow_test, yes)


@bench_app.command("hydration-fidelity")
def bench_hydration_fidelity(
    sample: str = typer.Option("gray-harbor", "--sample"),
    acts: int = typer.Option(12, "--acts"),
    budget_usd: float = typer.Option(5.0, "--budget-usd"),
    out: Path = typer.Option(Path("bench-reports"), "--out"),
    allow_test: bool = typer.Option(False, "--allow-test"),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    """同一固定方向：逐回合 hydrate 与完整可见对话的逐幕结构化状态对照。"""
    _single_bench("hydration-fidelity", sample, acts, budget_usd, out, allow_test, yes)
