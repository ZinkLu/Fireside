"""Local command-line host. Commands use the application services composed by fireside_bootstrap."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import webbrowser
from collections.abc import AsyncGenerator, Coroutine
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

import typer

from fireside_models.ids import ModuleVersionId

if TYPE_CHECKING:
    from fireside_bootstrap.config import FiresideConfig
    from fireside_bootstrap.container import Container
    from fireside_bootstrap.doctor import DoctorCheck
    from fireside_models.document_index import IndexRebuild
    from fireside_models.media import GcReport, IntegrityCheck
    from fireside_models.module import ModuleVersion
    from fireside_models.samples import SampleInstall
    from fireside_store.database import Database, MigrationReport
    from fireside_store.workspace_backup import WorkspaceBackup

logger = logging.getLogger(__name__)

app = typer.Typer(help="Fireside tabletop roleplaying", no_args_is_help=True)
db_app = typer.Typer(help="Database maintenance")
module_app = typer.Typer(help="Import and export modules")
media_app = typer.Typer(help="Manage media assets")
openapi_app = typer.Typer(help="OpenAPI document")
config_app = typer.Typer(help="Configuration")
agents_app = typer.Typer(help="Agent traces")
rules_app = typer.Typer(help="Import rules")
game_app = typer.Typer(help="Export a game replay")
index_app = typer.Typer(help="Maintain the document index")
for sub, name in (
    (db_app, "db"),
    (module_app, "module"),
    (media_app, "media"),
    (openapi_app, "openapi"),
    (config_app, "config"),
    (agents_app, "agents"),
    (rules_app, "rules"),
    (game_app, "game"),
    (index_app, "index"),
):
    app.add_typer(sub, name=name)

EXIT_OK, EXIT_FAILURE, EXIT_USAGE, EXIT_DOCTOR, EXIT_PROVIDER, EXIT_MIGRATION = 0, 1, 2, 3, 4, 5


class _State:
    home: Path | None = None
    config_paths: list[str] | None = None
    json_output: bool = False


state = _State()


@app.callback()
def main(
    home: Path | None = typer.Option(
        None, "--home", envvar="FIRESIDE_HOME", help="Data directory (default ~/.fireside)"
    ),
    config: list[str] = typer.Option(
        None, "--config", "-c", help="YAML configuration file or directory. Later entries take precedence."
    ),
    json_output: bool = typer.Option(False, "--json", help="Machine-readable output"),
) -> None:
    state.home = home
    state.config_paths = list(config) if config else None
    state.json_output = json_output


T = TypeVar("T")


def _settings(**overrides: object) -> FiresideConfig:
    from fireside_bootstrap.config import load_settings

    return load_settings(state.config_paths, home=state.home, overrides=overrides or None)


def _container(**overrides: object) -> Container:
    from fireside_bootstrap.container import Container

    return Container(_settings(**overrides))


@asynccontextmanager
async def _started(*, read_only: bool = False, **overrides: object) -> AsyncGenerator[Container, None]:
    """Bind an existing read-only database or start the writer and guarantee resource cleanup."""
    from fireside_bootstrap.container import Container

    c = Container(_settings(**overrides), read_only=read_only)
    await c.start()
    try:
        yield c
    finally:
        await c.shutdown()


def _run(coro: Coroutine[Any, Any, T]) -> T:
    """Run an asynchronous command and translate domain failures to exit codes."""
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
        }.get(exc.code, EXIT_FAILURE)
        typer.echo(f"{exc.code.value}: {exc.message}", err=True)
        raise typer.Exit(code)


# ------------------------------------------------------------------ serve / demo / doctor
@app.command()
def serve(
    host: str | None = typer.Option(None, "--host", help="Listen address (default server.bind)"),
    port: int | None = typer.Option(None, "--port", help="Port (default server.port)"),
    open_browser: bool = typer.Option(False, "--open", help="Open the browser after startup"),
    open_url: str | None = typer.Option(None, "--open-url", help="Path to open after startup"),
    dev: bool = typer.Option(False, "--dev", help="Serve the API without static assets"),
    no_migrate: bool = typer.Option(False, "--no-migrate", help="Disable automatic migration"),
) -> None:
    """Start a single-process Fireside server."""
    import uvicorn

    from fireside_bootstrap.config import write_template
    from fireside_server.app import create_app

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
        # Validate the database before entering Uvicorn's startup loop.
        pending = _database(cfg)[1].pending()
        if pending and no_migrate:
            # Refuse to start without the schema required by the server.
            from fireside_kernel.errors import ValidationError

            raise ValidationError(
                "Pending migrations. Run fireside db migrate before starting with --no-migrate.",
                {"pending": pending},
            )
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
        raise
    url = f"http://{cfg.server.bind}:{cfg.server.port}{open_url or '/'}"
    if open_browser or open_url:
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001 - Headless clients may have no browser.
            typer.echo(url)
    typer.echo(f"Fireside → {url}")
    uvicorn.run(application, host=cfg.server.bind, port=cfg.server.port, workers=1, log_config=None)


@app.command()
def demo(
    name: str = typer.Option("spring-pavilion", "--name"),
    no_open: bool = typer.Option(False, "--no-open"),
) -> None:
    """Install a bundled adventure and open its lobby."""
    from fireside_models.llm import CallContext, Purpose
    from fireside_samples.service.installs import SampleService

    use_test = False
    container = _container()
    if container.config.agents.loop_for("gm") == "pydantic_ai":
        try:
            container.gateway.resolve_model(Purpose.gm_turn.value, CallContext())
        except Exception:  # noqa: BLE001
            typer.echo("No available provider. Using the offline test provider for this demo.")
            use_test = True

    async def body() -> SampleInstall:
        async with _started(model="test") if use_test else _started() as c:
            return await (await c.load(SampleService)).install(name)

    installed = _run(body())
    typer.echo(f"Sample installed: {installed.module_id}")
    if use_test:
        import os

        os.environ["FIRESIDE_MODEL"] = "test"
    serve(host=None, port=None, open_browser=not no_open, open_url="/play", dev=False, no_migrate=False)


@app.command()
def doctor() -> None:
    """Inspect database integrity, providers, disk space and media."""
    from fireside_bootstrap.doctor import run_checks
    from fireside_server.app import static_path

    async def body() -> list[DoctorCheck]:
        async with _started(read_only=True) as c:
            return await run_checks(c, static_dir=static_path(c.config.server))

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
    """Display the effective configuration with secrets masked."""
    from fireside_kernel.config import collect_config_files

    cfg = _settings()
    typer.echo("# files: " + ", ".join(str(p) for p in collect_config_files(state.config_paths, home=state.home)))
    _out(_mask_secrets(cfg.model_dump(by_alias=True, mode="json")))


_SECRET_KEYS = frozenset({"token", "api_key", "secret", "password"})


def _mask_secrets(value: object) -> object:
    if isinstance(value, dict):
        return {k: ("***" if k in _SECRET_KEYS and v else _mask_secrets(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_secrets(item) for item in value]
    return value


@config_app.command("init")
def config_init() -> None:
    """Create the configuration template if absent."""
    from fireside_bootstrap.config import write_template

    cfg = _settings()
    path = write_template(cfg.home_path)
    typer.echo(str(path) if path else "config.yaml already exists")


# ------------------------------------------------------------------ db
def _database(cfg: FiresideConfig | None = None) -> tuple[FiresideConfig, Database]:
    from fireside_store.database import Database

    cfg = cfg or _settings()
    return cfg, Database(cfg.storage.db_path or cfg.home_path / "fireside.db")


@db_app.command("migrate")
def db_migrate() -> None:
    _cfg, db = _database()

    async def body() -> MigrationReport:
        from fireside_store.process_lock import DatabaseProcessLock

        lock = DatabaseProcessLock(db.path)
        try:
            await asyncio.to_thread(lock.acquire)  # Migrations acquire the same writer lock as the server.
            return await db.migrate()
        finally:
            await db.dispose()
            lock.release()

    try:
        rep = asyncio.run(body())
    except Exception as exc:  # noqa: BLE001
        typer.echo(f"Migration failed: {exc}", err=True)
        raise typer.Exit(EXIT_MIGRATION) from exc
    _out({"applied": rep.applied, "backup": rep.backup})


@db_app.command("backup")
def db_backup(
    out: Path | None = typer.Option(None, "--out"),
    with_blobs: bool = typer.Option(False, "--with-blobs", help="Back up the database and original assets"),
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

    note = (
        "Includes the database and original assets" if with_blobs else "Copy the blobs directory alongside the database"
    )
    _out({"backup": str(_run(body())), "note": note})


def _workspace_backup(cfg: FiresideConfig, db: Database) -> WorkspaceBackup:
    from fireside_store.workspace_backup import WorkspaceBackup

    return WorkspaceBackup(db=db, blobs=Path(cfg.storage.blobs_dir or cfg.home_path / "blobs"))


@db_app.command("restore")
def db_restore(file: Path, yes: bool = typer.Option(False, "--yes")) -> None:
    if not yes:
        typer.echo("Restore replaces the database after backing it up. Pass --yes to confirm.", err=True)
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
    typer.echo("Restored")


@module_app.command("export")
def module_export(version_id: str, out: Path | None = typer.Option(None, "--out")) -> None:
    """Export a frozen module version and its referenced assets."""
    from fireside_authoring.service.packages import ModulePackageService

    async def body() -> tuple[str, bytes]:
        async with _started(read_only=True) as c:
            return await (await c.load(ModulePackageService)).export(ModuleVersionId(version_id))

    filename, data = _run(body())
    target = out or Path(filename)
    target.write_bytes(data)
    _out({"out": str(target), "bytes": len(data)})


@module_app.command("import")
def module_import(file: Path) -> None:
    """Install a module package into this workspace."""
    from fireside_authoring.service.packages import ModulePackageService
    from fireside_store.orm.transaction import transaction_scope

    async def body() -> ModuleVersion:
        async with _started() as c:
            packages = await c.load(ModulePackageService)
            parsed = await packages.prepare_import(await asyncio.to_thread(file.read_bytes))
            async with transaction_scope():
                return await packages.install(parsed)

    version = _run(body())
    _out({"module_id": version.module_id, "version_id": version.id, "number": version.number})


# ------------------------------------------------------------------ media
@rules_app.command("import")
def rules_import(file: Path) -> None:
    """Install Markdown rules and activate their immutable snapshot."""
    from fireside_authoring.service.rules import RuleService, parse_rule_zip
    from fireside_store.orm.transaction import transaction_scope

    async def body() -> dict[str, object]:
        async with _started() as c:
            service = await c.load(RuleService)
            package = await asyncio.to_thread(lambda: parse_rule_zip(file.read_bytes()))
            async with transaction_scope():
                rule = await service.install(package)
            return {"system": rule.system, "title": rule.title, "active_snapshot_id": rule.active_snapshot_id}

    _out(_run(body()))


@game_app.command("export")
def game_export(
    game_id: str,
    out: Path = typer.Option(Path("replay.json"), "--out"),
    markdown: Path | None = typer.Option(
        None, "--markdown", help="Markdown output path (defaults to the JSON filename with a .md suffix)"
    ),
    view: str = typer.Option("owner", "--view", help="owner / public / seat"),
    seat: str | None = typer.Option(None, "--seat"),
) -> None:
    """Export the visible game events as JSON and Markdown."""
    from typing import cast

    from fireside_kernel.errors import ValidationError

    from fireside_models.ids import GameId, SeatId
    from fireside_models.play import ReplayView
    from fireside_play.service.replays import ReplayService

    async def body() -> dict[str, Any]:
        if view not in ("owner", "public", "seat"):
            raise ValidationError("Choose owner, public or seat as the replay view")
        async with _started(read_only=True) as c:
            return await (await c.load(ReplayService)).export(
                GameId(game_id), view=cast("ReplayView", view), seat_id=SeatId(seat) if seat else None
            )

    replay = _run(body())
    md = markdown or out.with_suffix(".md")
    if md.resolve() == out.resolve():
        raise typer.BadParameter("Choose different paths for the Markdown and JSON files")
    out.parent.mkdir(parents=True, exist_ok=True)
    md.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(replay, ensure_ascii=False, indent=2), encoding="utf-8")
    md.write_text(ReplayService.markdown(replay), encoding="utf-8")
    _out(
        {
            "json": str(out),
            "markdown": str(md),
            "events": len(replay["events"]),
            "traces": replay["usage"]["trace_count"],
            "ended": replay["completion"]["ended"],
        }
    )


@media_app.command("gc")
def media_gc(dry_run: bool = typer.Option(True, "--dry-run/--no-dry-run")) -> None:
    from fireside_media.service.gc import MediaGcService
    from fireside_store.orm.transaction import transaction_scope

    async def body() -> GcReport:
        async with _started() as c:
            gc = await c.load(MediaGcService)
            async with transaction_scope():
                return await gc.gc_blobs(dry_run=dry_run)

    r = _run(body())
    _out({"scanned": r.scanned, "orphans": r.orphans, "freed_bytes": r.freed_bytes, "dry_run": r.dry_run})


@media_app.command("check")
def media_check() -> None:
    from fireside_media.service.gc import MediaGcService

    async def body() -> list[IntegrityCheck]:
        async with _started(read_only=True) as c:
            return await (await c.load(MediaGcService)).integrity_check()

    _out([x.model_dump() for x in _run(body())])


@media_app.command("migrate-s3")
def media_migrate_s3() -> None:
    """Backfill local media blobs into the configured S3 bucket, verifying every copied object.

    Requires storage.backend: s3. Idempotent: objects already present with the same size are skipped. Run it
    before turning storage.s3.fallback_local off; until then reads fall back to the local blobs directory.
    """
    from fireside_bootstrap.blob_migration import BackfillReport, migrate_blobs_to_s3

    cfg = _settings()
    if cfg.storage.backend != "s3":
        typer.echo("storage.backend is not s3; configure the bucket before migrating", err=True)
        raise typer.Exit(EXIT_USAGE)

    async def body() -> BackfillReport:
        async with _started(read_only=True) as c:
            return await migrate_blobs_to_s3(c)

    report = _run(body())
    _out(
        {
            "scanned": report.scanned,
            "copied": report.copied,
            "skipped": report.skipped,
            "bytes_copied": report.bytes_copied,
            "derived_copied": report.derived_copied,
            "derived_skipped": report.derived_skipped,
            "failures": [{"ref": ref, "reason": reason} for ref, reason in report.failures],
        }
    )
    if not report.ok:
        raise typer.Exit(EXIT_FAILURE)


@index_app.command("rebuild")
def index_rebuild(
    full: bool = typer.Option(False, "--full", help="Empty the index and index every stored snapshot again"),
) -> None:
    """Bring the document index level with the stored snapshots."""
    from fireside_play.service.document_index import DocumentIndexService
    from fireside_store.orm.transaction import transaction_scope

    async def body() -> IndexRebuild:
        async with _started() as c:
            index = await c.load(DocumentIndexService)
            async with transaction_scope():
                return await index.rebuild(full=full)

    r = _run(body())
    unreadable = [f"{snapshot.kind}:{snapshot.id}" for snapshot in r.unreadable]
    _out({"indexed": r.indexed, "removed": r.removed, "kept": r.kept, "unreadable": unreadable, "full": full})


@openapi_app.command("export")
def openapi_export(out: Path = typer.Option(Path("openapi.json"), "--out")) -> None:
    from fireside_server.app import create_app, openapi_document

    application = create_app(_settings(model="test"))
    out.write_text(json.dumps(openapi_document(application), ensure_ascii=False, indent=2), encoding="utf-8")
    typer.echo(str(out))


# ------------------------------------------------------------------ agents
@agents_app.command("prune")
def agents_prune(
    days: int | None = typer.Option(None, "--days", help="Defaults to agents.trace_retention_days"),
) -> None:
    """Prune agent traces older than the selected retention period."""
    from fireside_agents.service.traces import AgentTraceService
    from fireside_store.orm.transaction import transaction_scope

    async def body() -> int:
        async with _started() as c:
            traces = await c.load(AgentTraceService)
            async with transaction_scope():
                return await traces.prune_traces(days or c.config.agents.trace_retention_days)

    _out({"pruned": _run(body())})


if __name__ == "__main__":
    app()
