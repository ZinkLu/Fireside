# 03 · 可交换层 JSON（Fireside Exchange）

PRD §7.4.6 三层格式中的**可交换层**：模组与剧本共用一个文档结构，靠 `kind` 与包含的段区分。Markdown / HTML / PDF / Foundry 都是它的渲染（原则："导出是查询，不是生成"）。

## 1. 顶层

```json
{
  "fireside_exchange": "1.1",
  "kind": "module | script",
  "id": "exp_…",
  "generated_at": "2026-09-30T12:00:00Z",
  "generator": { "app": "fireside", "version": "x.y.z" },
  "world": { "id": "wld_…", "name": "…", "description": "…", "license_note": "…", "cover": "med_…"? },
  "entities": [ Entity ],
  "assets": [ Asset ]?,      // 1.1 起；素材清单（§7）。字节只在 bundle（zip）里
  "facts": [ Fact ],
  "channel": Channel?,        // script only
  "branch": Branch?,          // script only
  "seats": [ Seat ]?,         // script only
  "acts": [ Act ]?,           // script only
  "annotations": [ Annotation ]?,  // script only, 作者备注层
  "provenance_note": "导出内容全部为查询结果；LLM 未参与结构决策。prose_polish=false"
}
```

版本规则：读取端接受同主版本的任何次版本；未知字段忽略；缺失可选段视为空。

## 2. Entity

```json
{ "id": "ent_…", "kind": "character|place|item|faction|concept",
  "name": "张三", "aliases": ["张师傅"], "summary": "铁匠 · 寡言，认死理",
  "attributes": {}, "avatar": "med_…"?,
  "profile": { "persona": "…", "voice": "…", "motivation": "…",
               "initial_beliefs": ["兄长死于矿难"], "play_notes": "…", "sheet": {} }   // 仅 character；play_notes 与 sheet 渲染到 gm_notes 层
}
```

模组导出中 `profile.play_notes` 与 `sheet` 归 GM notes 层（`presentation` 见下）。

## 3. Fact

```json
{ "id": "fct_…",
  "statement": "周衡与李四是宿敌",
  "structured": { "subject": "ent_zhou", "predicate": "hostile_to", "object": "ent_li", "qualifier": null },
  "layer": "world | channel",
  "knowledge": { "scope": "common | secret", "known_by": ["ent_zhou", "ent_li"] },
  "presentation": "boxed | gm_notes",
  "provenance": { "kind": "driver", "author_role": "driver", "born": { "act_depth": 7, "branch_name": "正传" } },
  "tags": [] }
```

- **模组**：只含 `layer = world` 且按出生值（`03-domain-model.md §11.3`）；`presentation` 决定渲染到 boxed text 还是 GM notes。
- **剧本**：含世界层 + 该分支血统上生效过的 channel 层 fact；附 `terminated_at_depth?`（在该线上第几幕不再作数）。

## 4. Script 段

```json
"channel": { "id": "chn_…", "title": "长夜的信", "preset": "screenwriter",
             "permissions": { ...PermissionMatrix } },
"branch":  { "id": "brn_…", "name": "对质", "is_canon": true },
"seats":   [ { "id": "seat_…", "entity_id": "ent_…", "occupant_kind": "agent|human|driver" } ],
"acts": [
  { "id": "act_…", "depth": 12, "title": "档案房的邻居",
    "scene": { "time": "夜", "setting": "int", "place": "城南酒馆", "image": "med_…"?, "bgm": "med_…"? },
    "cast": ["seat_…"],
    "direction": { "text": "…", "granularity": "intent" },          // 作者备注层
    "events": [
      { "id": "evt_…", "seq": 3,
        "scope": "main | private | director | adjudication | ooc",
        "sub_channel_id": null,
        "audience": ["ent_zhang", "ent_zhou"],                       // 角色实体 id（席位已解析）；驱动席不列——作者恒全知
        "author": { "kind": "seat", "entity_id": "ent_zhou" } ,     // 或 {"kind":"driver"} / {"kind":"system"}
        "kind": "speech", "text": "「张师傅深夜喝茶，倒是稀客。」",
        "structured": null }
    ],
    "summary": { "achievement": [...], "deviations": [...], "candidates_adopted": ["fct_…"] },  // 作者备注层
    "usage": { "tokens_in": 0, "tokens_out": 0, "cost_usd_micros": 0 }
  }
]
```

渲染规则（可读层）：
- `scope = main` → 正文；`private` → "私下"场次（读者可见，PRD §6.5）；`director` → 作者备注（缩排、灰）；`adjudication` → GM notes；`ooc` → 缺省不导出，可选"设计者备注"。
- `degraded_summary` 事件渲染为舞台提示 `〔…〕`。

## 5. 往返（round-trip）规则

| 操作 | 规则 |
|---|---|
| 加载模组为新世界 | 所有 `id` 重新分配，保留 `source_id` 于 `provenance.import.source_id`；`World.origin = {imported, source_ref: exchange.id}` |
| 加载模组到既有世界 | 按 `(kind, name)` 匹配实体；fact 逐条进入导入审阅（重复 → 跳过；单值谓词冲突 → `conflicted`）|
| 加载剧本 | P2；`acts` 重建为一条新 channel 的血统，`audience` 重建成员资格，`initial_beliefs` 与 `believes` 三元组重建信念层 |
| 幂等 | 同一交换文档重复加载到同一世界不产生重复 fact（以 `source_id` 判重）；素材以 `sha256` 判重 |
| 素材还原 | bundle 内有字节 → 还原为 `provenance.kind = imported`、`origin = 文档中的原出处`（生成的仍标生成）；只有清单没字节 → 记 `assets_missing`，不阻塞 |

## 6. JSON Schema

当前已发布 JSON Schema 2020-12：[`fireside_export/schemas/exchange-1.1.schema.json`](../../backend/libs/fireside-export/src/fireside_export/schemas/exchange-1.1.schema.json)。唯一加载与校验入口是 [`fireside_export/schema.py`](../../backend/libs/fireside-export/src/fireside_export/schema.py)：`schema_text()` 读取包资源，`load_schema()` 加载并检查 Schema，`validate_exchange(doc)` 返回带 JSON Pointer 的 `SchemaError[]`（空列表表示通过）。导入端通过注入的 `ExchangeSchemaValidator` 使用同一份 Schema。

版本兼容目标仍为同主版本内忽略未知字段、缺失可选段视为空；主版本检查与语义约束由导入流程承担，Schema 验证通过不表示跨实体引用、受众、素材字节或完整往返行为全部通过。

**现行校验**：导出投影 / Schema、导入往返和非法文档拒绝、示例世界校验已由 pytest 覆盖，并纳入 `.github/workflows/verify.yml` 的全量后端测试；浏览器回归另覆盖模组导出再导入开桌。独立 golden 文件与专用更新命令仍是测试策略目标。工作流已配置，远端执行结果须单独核实。

## 7. 素材（1.1 新增）

```json
"assets": [
  { "id": "med_…", "kind": "image | audio",
    "role": "portrait | scene | cover | bgm | ambience | sfx | voice | reference | other",
    "mime": "image/webp", "sha256": "…64 hex…", "size_bytes": 123456, "width": 1024, "height": 1024, "duration_ms": null,
    "filename": "assets/<sha256>.webp",            // bundle 内相对路径；纯 json 时仍写但文件不存在
    "title": "张三 · 画像", "caption": null, "tags": [],
    "provenance": { "kind": "uploaded | generated | imported | sample",
                    "model": "…", "provider": "…", "prompt_snapshot": { "text": "…", "negative": null, "seed": 7 },
                    "origin": Provenance?, "license_note": "…" },
    "bindings": [ { "target_kind": "act | world | entity | channel | fact", "target_id": "act_…", "slot": "scene",
                    "knowledge": { "scope": "common | secret", "known_by": [] },   // fact 目标无此字段（继承）
                    "sort_order": 0 } ] }
]
```

- **格式**：`json` 只带清单（`filename` 指向不存在的文件，读取端视为"缺字节"）；`bundle` 是 zip：`document.json` + `assets/<sha256>.<ext>`；同一 sha256 只打一份。
- **选择**：`include_media = none | uploaded_only | all`；`foundry` 缺省 `uploaded_only`（PRD §12.3、D-046）。
- **出处随文件走**：`provenance` 原样导出、原样还原到 `origin`；不能通过导出再导入把"生成"变成"上传"。金额（账本）**不**出现在清单里。
- **引用字段**：`world.cover`、`entities[].avatar`、`acts[].scene.image / bgm` 引用 `assets[].id`；清单中不存在的引用由读取端忽略。
- **内容层不变**：去掉 `assets[]` 与上述引用字段后，文档与 `include_media=none` 的导出逐字节一致（V-4c）。
