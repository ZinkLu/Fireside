"""``fireside`` 命令行（16-cli-and-samples.md §4.1）。

CLI 子命令 = 用例的另一个入口（AC-CLI-04）：在同一进程内复用 ``fireside_server.Container``，不经 HTTP。
本模块不配置 logging（由入口 / 使用者自行配置）。
"""

from __future__ import annotations

import json
import logging
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any

import typer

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


def _settings(**overrides: Any) -> Any:
    from fireside_server import load_settings

    return load_settings(state.config_paths, home=state.home, overrides=overrides or None)


def _container(**overrides: Any) -> Any:
    from fireside_server import Container

    return Container(_settings(**overrides))


def _out(data: Any) -> None:
    if state.json_output:
        typer.echo(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    elif isinstance(data, (dict, list)):
        typer.echo(json.dumps(data, ensure_ascii=False, indent=2, default=str))
    else:
        typer.echo(str(data))


def _fail(exc: Exception) -> None:
    from fireside_kernel.errors import DomainError, ErrorCode

    if isinstance(exc, DomainError):
        code = {
            ErrorCode.E_PROVIDER_UNAVAILABLE: EXIT_PROVIDER,
            ErrorCode.E_PROVIDER_REJECTED: EXIT_PROVIDER,
            ErrorCode.E_BUDGET_EXCEEDED: EXIT_BUDGET,
        }.get(exc.code, EXIT_FAILURE)
        typer.echo(f"{exc.code.value}: {exc.message}", err=True)
        raise typer.Exit(code)
    raise exc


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
        return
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
    from fireside_server.composition import install_sample

    overrides: dict[str, Any] = {}
    c = _container()
    try:
        c.gateway.resolve_model("actor_turn", __import__("fireside_llm").CallContext())
    except Exception:  # noqa: BLE001
        typer.echo("没有可用的模型钥匙：使用离线测试模型（占位演出）。加一把钥匙或接本地模型即可真演。")
        overrides["model"] = "test"
        c.shutdown()
        c = _container(**overrides)
    ids, created = install_sample(c, name, fresh=fresh)
    c.shutdown()
    typer.echo(f"示例{'已安装' if created else '已存在'}：{ids}")
    if overrides.get("model"):
        import os

        os.environ["FIRESIDE_MODEL"] = "test"
    serve(
        host=None,
        port=None,
        open_browser=not no_open,
        open_url=f"/channels/{ids['channel_id']}",
        dev=False,
        no_migrate=False,
    )


@app.command()
def doctor() -> None:
    """检查数据库、迁移、密钥、提供方、磁盘、素材文件、静态资源。任一失败退出码 3。"""
    from dataclasses import asdict

    from fireside_server.doctor import run_checks

    c = _container()
    import fireside_server

    static = (
        Path(c.config.server.static_dir)
        if c.config.server.static_dir
        else Path(fireside_server.__file__).parent / "static"
    )
    c.static_dir = static  # type: ignore[attr-defined]
    checks = run_checks(c)
    c.shutdown()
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
@db_app.command("migrate")
def db_migrate() -> None:
    from fireside_store.db import Database

    cfg = _settings()
    db = Database(cfg.storage.db_path or cfg.home_path / "fireside.db")
    try:
        rep = db.migrate()
    except Exception as exc:  # noqa: BLE001
        typer.echo(f"迁移失败：{exc}", err=True)
        raise typer.Exit(EXIT_MIGRATION) from exc
    _out({"applied": rep.applied, "backup": rep.backup})


@db_app.command("backup")
def db_backup(out: Path | None = typer.Option(None, "--out")) -> None:
    from fireside_store.db import Database

    cfg = _settings()
    db = Database(cfg.storage.db_path or cfg.home_path / "fireside.db")
    target = out or cfg.home_path / "backups" / f"fireside-{time.strftime('%Y%m%d-%H%M%S')}.db"
    target.parent.mkdir(parents=True, exist_ok=True)
    _out({"backup": str(db.backup(target)), "note": "素材在 blobs/ 目录，请一并复制"})


@db_app.command("restore")
def db_restore(file: Path, yes: bool = typer.Option(False, "--yes")) -> None:
    from fireside_store.db import Database

    if not yes:
        typer.echo("恢复会替换当前数据库（会先自动备份）。确认请加 --yes", err=True)
        raise typer.Exit(EXIT_USAGE)
    cfg = _settings()
    Database(cfg.storage.db_path or cfg.home_path / "fireside.db").restore(file)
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


def _export(kind: str, target: dict[str, str], fmt: str, out: Path | None) -> None:
    import fireside_export as exp

    c = _container()
    try:
        with c.uow() as u:
            job = exp.create_export(u, c.artifacts, kind=kind, target=target, format=fmt, registry=c.renderers)
            u.commit()
        if job.status != "ready":
            job = exp.render_export(
                c.uow, c.artifacts, job.id, registry=c.renderers, prose=exp.LlmProseGateway(c.gateway)
            )
        with c.uow(readonly=True) as u:
            d = exp.open_download(u, c.artifacts, job.id)
            data = d.stream.read()
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
        return
    finally:
        c.shutdown()
    if out:
        out.write_bytes(data)
        typer.echo(str(out))
    else:
        sys.stdout.buffer.write(data)


@import_app.command("module")
def import_module(file: Path, into: str | None = typer.Option(None, "--into")) -> None:
    import fireside_import as imp
    from fireside_export.schema import ExchangeSchemaValidator

    c = _container()
    try:
        with c.uow() as u:
            res = imp.load_module(
                u,
                file.read_bytes(),
                schema=ExchangeSchemaValidator(),
                filename=file.name,
                into_world_id=into,
                restorer=c.restorer,
                files=c.import_files,
            )
            u.commit()
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
        return
    finally:
        c.shutdown()
    _out({"world_id": res.world_id, "job_id": res.job.id, "status": res.job.status, "hint": res.hint})


@import_app.command("rulebook")
def import_rulebook(
    file: Path,
    world: str | None = typer.Option(None, "--world"),
    accept_all: bool = typer.Option(False, "--accept-all"),
    allow_pdf: bool = typer.Option(False, "--allow-pdf"),
) -> None:
    import fireside_import as imp

    if allow_pdf:
        typer.echo("提示：仅本次进程允许 PDF 导入。请只导入你有权使用的材料（PRD §12.4）。")
    c = _container(**({"policy": {"import_allow_pdf": True}} if allow_pdf else {}))
    try:
        with c.uow() as u:
            job = imp.start_rulebook_import(
                u,
                file.read_bytes(),
                filename=file.name,
                config=c.config.import_,
                into_world_id=world,
                pdf=c.pdf_extractor,
                files=c.import_files,
            )
            u.commit()
        job = imp.continue_import(c.uow, job.id, c.importers.get("rulebook"))
        if accept_all:
            with c.uow() as u:
                imp.accept_items(u, job.id, None)
                u.commit()
            with c.uow(readonly=True) as u:
                job = imp.get_import(u, job.id).job
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
        return
    finally:
        c.shutdown()
    _out({"job_id": job.id, "status": job.status, "world_id": job.world_id})


# ------------------------------------------------------------------ media / openapi
@media_app.command("gc")
def media_gc(dry_run: bool = typer.Option(True, "--dry-run/--no-dry-run")) -> None:
    import fireside_media as med

    c = _container()
    with c.uow() as u:
        r = med.gc_blobs(u, c.blobs, dry_run=dry_run)
        u.commit()
    c.shutdown()
    _out({"scanned": r.scanned, "orphans": r.orphans, "freed_bytes": r.freed_bytes, "dry_run": r.dry_run})


@media_app.command("check")
def media_check() -> None:
    from dataclasses import asdict

    import fireside_media as med

    c = _container()
    with c.uow() as u:
        checks = med.integrity_check(u, c.blobs)
    c.shutdown()
    _out([asdict(x) for x in checks])


@agents_app.command("list")
def agents_list(channel_id: str) -> None:
    """列出一部剧本里每个 Agent 实例的有效档案。"""
    from fireside_agents.application import profiles as agp

    c = _container()
    try:
        with c.uow(readonly=True) as u:
            profiles = agp.effective_profiles(u, channel_id)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    finally:
        c.shutdown()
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
            for p in profiles
        ]
    )


@agents_app.command("invoke")
def agents_invoke(
    channel_id: str,
    seat: str = typer.Option(..., "--seat", help="角色席位 id"),
    act: str | None = typer.Option(None, "--act", help="缺省 = 正传草稿幕（没有则最新一幕）"),
) -> None:
    """试调用：让该席位的实例在一幕上跑一回合，不落事件，只写调用记录。"""
    from fireside_rehearsal.application.preview import preview_turn
    from fireside_server.routers.agents import _default_act

    c = _container()
    try:
        with c.uow(readonly=True) as u:
            act_id = act or _default_act(u, channel_id)
        p = preview_turn(
            uow_factory=c.uow,
            hydration=c.hydration,
            gateway=c.gateway,
            host=c.agent_host,
            seat_id=seat,
            act_id=act_id,
            config=c.config.rehearsal,
        )
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    finally:
        c.shutdown()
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
    from fireside_agents.application import profiles as agp

    c = _container()
    try:
        with c.uow(readonly=True) as u:
            traces = agp.list_traces(u, channel_id, run_id=run, act_id=act, seat_id=seat, limit=limit)
    finally:
        c.shutdown()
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
            for t in traces
        ]
    )


@agents_app.command("prune")
def agents_prune(days: int | None = typer.Option(None, "--days", help="缺省 = agents.trace_retention_days")) -> None:
    """清掉旧的调用记录（缓存与支撑类，可清空）。"""
    from fireside_agents.application import profiles as agp

    c = _container()
    try:
        with c.uow() as u:
            n = agp.prune_traces(u, days or c.config.agents.trace_retention_days)
            u.commit()
    finally:
        c.shutdown()
    _out({"pruned": n})


@openapi_app.command("export")
def openapi_export(out: Path = typer.Option(Path("openapi.json"), "--out")) -> None:
    from fireside_server import create_app, openapi_document

    cfg = _settings(model="test")
    application = create_app(cfg)
    out.write_text(json.dumps(openapi_document(application), ensure_ascii=False, indent=2), encoding="utf-8")
    application.state.container.shutdown()
    typer.echo(str(out))


# ------------------------------------------------------------------ bench
@bench_app.command("foundation")
def bench_foundation(
    sample: str = typer.Option("gray-harbor", "--sample"),
    acts: int = typer.Option(4, "--acts"),
    fork_at: int = typer.Option(2, "--fork-at"),
    budget_usd: float = typer.Option(5.0, "--budget-usd"),
    out: Path = typer.Option(Path("bench-reports"), "--out"),
    allow_test: bool = typer.Option(False, "--allow-test"),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    """两线各推若干幕并对照：输出逐幕差异条数、早期设定被引用数等观测值（不给结论）。"""
    from fireside_cli.bench import run_foundation

    c = _container()
    if (c.config.llm.model or "") == "test" and not allow_test:
        typer.echo("bench 需要真实模型；流水线自检请加 --allow-test", err=True)
        raise typer.Exit(EXIT_USAGE)
    try:
        report = run_foundation(
            c,
            sample=sample,
            acts=acts,
            fork_at=fork_at,
            budget_usd_micros=int(budget_usd * 1_000_000),
            out_dir=out,
            confirm=yes,
        )
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
        return
    finally:
        c.shutdown()
    _out(report)


if __name__ == "__main__":  # pragma: no cover
    app()
