"""fireside-samples：示例世界（交换文档）、首幕脚本、离线回放脚本。

设计：design/10-backend/16-cli-and-samples.md §2.2 / §4.6。

数据包，只依赖 kernel：
- ``await list_samples() -> list[SampleManifest]``：包内 ``data/*/manifest.json`` ∪ entry point 组
  ``fireside.samples``（同名以包内为准）；
- ``await load(name) -> SampleBundle``：解析全部数据文件（读盘在线程里）；损坏 / 形状不对 → ``E_IMPORT_INVALID``
  （附文件与 JSON 路径）；首幕 / 回放 / 方向集是有类型的 Pydantic 模型（``fireside_samples.models``）；
- ``validate(bundle, validator=None) -> list[str]``：schema（经注入的校验器，通常是
  ``fireside_export.validate_exchange``）、
  ``entity_ref`` 可解析、结构要求表（``structural_problems``）。
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from importlib import resources
from importlib.metadata import entry_points
from importlib.resources.abc import Traversable
from typing import Any, Protocol, TypeVar, cast

from fireside_kernel.errors import DomainError, ErrorCode, NotFound
from pydantic import BaseModel, ValidationError

from fireside_samples.models import (
    BenchDirection,
    BenchDirections,
    FirstAct,
    PrerecordedRun,
    PrerecordedTurn,
    SampleAct,
    SampleChannel,
    SampleDirection,
    SampleSeat,
    TurnOutput,
)

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "fireside.samples"
SUPPORTED_EXCHANGE_MAJOR = 1


@dataclass(frozen=True, kw_only=True)
class SampleManifest:
    name: str
    title: str
    description: str = ""
    version: str = "1.0.0"
    min_app_version: str = "0.1.0"
    exchange_file: str = "world.exchange.json"
    first_act_file: str = "first_act.json"
    prerecorded_run_file: str | None = None
    bench_directions_file: str | None = None
    source: str = "builtin"  # builtin | entry_point:<name>


@dataclass(frozen=True, kw_only=True)
class SampleBundle:
    manifest: SampleManifest
    exchange: dict[str, Any]  # 交换文档：线上格式（30-contracts/03），按 JSON schema 校验
    first_act: FirstAct
    prerecorded_run: PrerecordedRun | None = None
    bench_directions: BenchDirections | None = None


M = TypeVar("M", bound=BaseModel)


# ====================================================================== 发现
def _builtin_root() -> Traversable:
    return resources.files("fireside_samples") / "data"


def _read_json(path: Traversable, *, sample: str) -> Any:  # noqa: ANN401 - JSON 值
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise DomainError(
            ErrorCode.E_IMPORT_INVALID, f"示例「{sample}」缺少文件 {path.name}", {"sample": sample, "file": path.name}
        ) from exc
    except json.JSONDecodeError as exc:
        logger.error("sample %s file %s is not valid JSON: %s", sample, path.name, exc)
        raise DomainError(
            ErrorCode.E_IMPORT_INVALID,
            f"示例「{sample}」的文件 {path.name} 已损坏",
            {"sample": sample, "file": path.name, "line": exc.lineno, "column": exc.colno},
        ) from exc


def _read_model(path: Traversable, model: type[M], *, sample: str) -> M:
    data = _read_json(path, sample=sample)
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = "/".join(str(p) for p in first["loc"])
        logger.error("sample %s file %s has wrong shape at /%s: %s", sample, path.name, loc, first["msg"])
        raise DomainError(
            ErrorCode.E_IMPORT_INVALID,
            f"示例「{sample}」的文件 {path.name} 格式不对",
            {"sample": sample, "file": path.name, "path": f"/{loc}", "message": first["msg"]},
        ) from exc


def _manifest_from(data: Mapping[str, Any], source: str) -> SampleManifest:
    known = set(SampleManifest.__dataclass_fields__) - {"source"}
    return SampleManifest(**{k: v for k, v in data.items() if k in known}, source=source)


def _scan(root: Traversable, source: str) -> dict[str, tuple[SampleManifest, Traversable]]:
    out: dict[str, tuple[SampleManifest, Traversable]] = {}
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir(), key=lambda x: x.name):
        mf = d / "manifest.json"
        if not d.is_dir() or not mf.is_file():
            continue
        try:
            m = _manifest_from(_read_json(mf, sample=d.name), source)
        except (DomainError, TypeError) as exc:
            logger.warning("skipping sample dir %s (%s): %s", d.name, source, exc)
            continue
        out[m.name] = (m, d)
    return out


def _discover() -> dict[str, tuple[SampleManifest, Traversable]]:
    found = _scan(_builtin_root(), "builtin")
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        try:
            obj = ep.load()
            root = resources.files(obj) / "data" if not isinstance(obj, Traversable) else obj
        except Exception:  # noqa: BLE001 - 第三方示例坏了不影响内建示例
            logger.exception("failed to load sample entry point %s", ep.name)
            continue
        for name, item in _scan(root, f"entry_point:{ep.name}").items():
            if name in found:
                logger.warning("sample %s from entry point %s shadowed by builtin", name, ep.name)
                continue
            found[name] = item
    return found


def _list_samples() -> list[SampleManifest]:
    out = [m for m, _ in _discover().values()]
    logger.debug("samples available: %s", [m.name for m in out])
    return out


async def list_samples() -> list[SampleManifest]:
    """扫描包内与 entry point 的示例（读盘在线程里）。"""
    return await asyncio.to_thread(_list_samples)


async def load(name: str) -> SampleBundle:
    """读取并解析一个示例的全部数据文件（读盘与解析在线程里）。"""
    return await asyncio.to_thread(_load, name)


def _load(name: str) -> SampleBundle:
    found = _discover()
    if name not in found:
        raise NotFound("sample", name, f"没有名为「{name}」的示例")
    m, d = found[name]
    raw_exchange: object = _read_json(d / m.exchange_file, sample=name)
    if not isinstance(raw_exchange, dict):
        raise DomainError(
            ErrorCode.E_IMPORT_INVALID,
            f"示例「{name}」的交换文档必须是 JSON 对象",
            {"sample": name, "file": m.exchange_file},
        )
    exchange = cast("dict[str, Any]", raw_exchange)
    ver = str(exchange.get("fireside_exchange", ""))
    try:
        major = int(ver.split(".", 1)[0])
    except ValueError:
        major = -1
    if major != SUPPORTED_EXCHANGE_MAJOR:
        raise DomainError(
            ErrorCode.E_IMPORT_INVALID,
            f"示例「{name}」的数据版本 {ver or '未知'} 与当前程序不兼容，需要 {m.min_app_version} 以上的版本",
            {"sample": name, "fireside_exchange": ver, "min_app_version": m.min_app_version},
        )
    bundle = SampleBundle(
        manifest=m,
        exchange=exchange,
        first_act=_read_model(d / m.first_act_file, FirstAct, sample=name),
        prerecorded_run=_read_model(d / m.prerecorded_run_file, PrerecordedRun, sample=name)
        if m.prerecorded_run_file
        else None,
        bench_directions=_read_model(d / m.bench_directions_file, BenchDirections, sample=name)
        if m.bench_directions_file
        else None,
    )
    logger.info(
        "sample loaded name=%s version=%s entities=%d facts=%d",
        name,
        m.version,
        len(exchange.get("entities") or []),
        len(exchange.get("facts") or []),
    )
    return bundle


# ====================================================================== 校验
def _entity_refs(bundle: SampleBundle) -> list[tuple[str, str | None]]:
    refs: list[tuple[str, str | None]] = []
    fa = bundle.first_act
    for i, s in enumerate(fa.channel.seats):
        refs.append((f"first_act/channel/seats/{i}/entity_ref", s.entity_ref))
    for i, r in enumerate(fa.act.present):
        refs.append((f"first_act/act/present/{i}", r))
    for i, p in enumerate(fa.act.direction.placeholders):
        if p.target is not None:
            refs.append((f"first_act/act/direction/placeholders/{i}/target", p.target))
    pr = bundle.prerecorded_run
    if pr is not None:
        for i, t in enumerate(pr.turns):
            refs.append((f"prerecorded_run/turns/{i}/entity_ref", t.entity_ref))
        for i, di in enumerate(pr.director_instructions):
            refs.append((f"prerecorded_run/director_instructions/{i}/entity_ref", di.entity_ref))
    return refs


def reference_problems(bundle: SampleBundle) -> list[str]:
    """first_act / prerecorded_run 的 entity_ref 与交换文档内部引用都可解析。"""
    ex = bundle.exchange
    ids = {e["id"]: e for e in ex.get("entities") or ()}
    out = [f"{path}: 无法解析的实体 {ref!r}" for path, ref in _entity_refs(bundle) if ref not in ids]
    for i, f in enumerate(ex.get("facts") or ()):
        st = f.get("structured") or {}
        for key in ("subject", "object"):
            v = st.get(key)
            if isinstance(v, str) and v not in ids:
                out.append(f"world/facts/{i}/structured/{key}: 无法解析的实体 {v!r}")
        for j, k in enumerate((f.get("knowledge") or {}).get("known_by") or ()):
            if k not in ids:
                out.append(f"world/facts/{i}/knowledge/known_by/{j}: 无法解析的实体 {k!r}")
    seat_refs = {s.entity_ref for s in bundle.first_act.channel.seats}
    for r in bundle.first_act.act.present:
        if r not in seat_refs:
            out.append(f"first_act/act/present: {r!r} 没有席位")
    return out


def _character_problems(chars: Sequence[Mapping[str, Any]]) -> list[str]:
    out: list[str] = []
    if not 3 <= len(chars) <= 4:
        out.append(f"人物应为 3–4 个，实际 {len(chars)}")
    for c in chars:
        prof = c.get("profile") or {}
        miss = [k for k in ("persona", "voice", "motivation") if not prof.get(k)]
        if miss:
            out.append(f"人物 {c['name']} 缺少档案字段 {miss}")
    if not any((c.get("profile") or {}).get("initial_beliefs") for c in chars):
        out.append("至少一个人物需要开局信念（其中应有与世界设定相悖的一条）")
    return out


def _fact_pair(f: Mapping[str, Any]) -> tuple[str | None, tuple[object, object]]:
    st = f.get("structured") or {}
    return st.get("predicate"), (st.get("subject"), st.get("object"))


def _world_fact_problems(world_facts: Sequence[Mapping[str, Any]], present: set[str]) -> list[str]:
    out: list[str] = []
    if len(world_facts) < 4 or sum(1 for f in world_facts if f.get("structured")) < 1:
        out.append("至少 4 条世界层设定，且含结构化三元组")
    if not any(
        f["knowledge"]["scope"] == "secret"
        and len(f["knowledge"].get("known_by") or ()) == 1
        and f.get("presentation") == "gm_notes"
        for f in world_facts
    ):
        out.append("至少一条秘密设定：恰一人知晓、排在 GM 备注层")
    if not any(p in ("hostile_to", "owes") and {so[0], so[1]} <= present for p, so in map(_fact_pair, world_facts)):
        out.append("首幕在场角色之间需要一对敌对（或亏欠）关系")
    return out


def _owned_item_problems(
    world_facts: Sequence[Mapping[str, Any]],
    ents: Mapping[str, Mapping[str, Any]],
    present: set[str],
    direction_text: str,
) -> list[str]:
    owned: list[str] = [
        so[1]
        for p, so in map(_fact_pair, world_facts)
        if p == "owns" and so[0] in present and isinstance(so[1], str) and ents.get(so[1], {}).get("kind") == "item"
    ]
    if not owned:
        return ["需要一件被首幕在场角色拥有的物件"]
    if all(
        ents[o]["name"] in direction_text or any(a and a in direction_text for a in ents[o].get("aliases") or ())
        for o in owned
    ):
        return ["首幕方向不应提到被拥有的物件"]
    return []


def _first_act_problems(fa: FirstAct, ents: Mapping[str, Mapping[str, Any]]) -> list[str]:
    act = fa.act
    out: list[str] = []
    place = act.scene.place if act.scene else None
    places = {e["name"] for e in ents.values() if e["kind"] == "place"} | {
        e["id"] for e in ents.values() if e["kind"] == "place"
    }
    if not place or place not in places:
        out.append("首幕场次地点应是一个地点实体")
    d = act.direction
    if d.granularity != "intent" or not d.placeholders:
        out.append("首幕方向应为意图粒度且含占位")
    if act.is_key_act is not False:
        out.append("首幕不应标为关键幕")
    if fa.channel.preset != "screenwriter":
        out.append("示例写法应为编剧（screenwriter）")
    if any(s.occupant != "agent" for s in fa.channel.seats):
        out.append("示例席位应全部由 Agent 占据")
    return out


def structural_problems(bundle: SampleBundle) -> list[str]:
    """16-cli-and-samples.md §4.6 的结构要求表，逐条检查。"""
    ex, fa = bundle.exchange, bundle.first_act
    ents: dict[str, dict[str, Any]] = {e["id"]: e for e in ex.get("entities") or ()}
    chars = [e for e in ents.values() if e["kind"] == "character"]
    facts: list[dict[str, Any]] = list(ex.get("facts") or ())
    world_facts = [f for f in facts if f.get("layer") == "world"]
    present = set(fa.act.present)
    return [
        *_character_problems(chars),
        *_world_fact_problems(world_facts, present),
        *_owned_item_problems(world_facts, ents, present, fa.act.direction.text),
        *_first_act_problems(fa, ents),
    ]


def _schema_messages(errors: Iterable[object]) -> list[str]:
    out: list[str] = []
    for e in errors:
        if isinstance(e, str):
            out.append(e)
        else:
            out.append(f"{getattr(e, 'json_path', '/')}: {getattr(e, 'message', e)}")
    return out


class ExchangeValidator(Protocol):
    def validate(self, doc: Mapping[str, Any]) -> Sequence[object]: ...


def validate(
    bundle: SampleBundle,
    validator: Callable[[Mapping[str, Any]], Sequence[object]] | ExchangeValidator | None = None,
) -> list[str]:
    """纯 CPU 校验。``validator`` 可为 ``validate_exchange`` 这样的可调用对象，或带 ``validate(doc)`` 方法的端口。"""
    problems: list[str] = []
    if validator is not None:
        fn = validator.validate if not callable(validator) else validator
        problems += [f"schema {m}" for m in _schema_messages(fn(bundle.exchange))]
    if bundle.exchange.get("kind") != "module":
        problems.append("示例交换文档必须是模组（kind=module）")
    problems += reference_problems(bundle)
    problems += structural_problems(bundle)
    if problems:
        logger.warning("sample %s has %d problem(s): %s", bundle.manifest.name, len(problems), problems[:5])
    return problems


__all__ = [
    "BenchDirection",
    "BenchDirections",
    "ExchangeValidator",
    "FirstAct",
    "PrerecordedRun",
    "PrerecordedTurn",
    "SampleAct",
    "SampleBundle",
    "SampleChannel",
    "SampleDirection",
    "SampleManifest",
    "SampleSeat",
    "TurnOutput",
    "list_samples",
    "load",
    "reference_problems",
    "structural_problems",
    "validate",
]
