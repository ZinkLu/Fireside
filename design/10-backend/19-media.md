# 19 · fireside-media（素材库：图片、音频的存储、生成与绑定）

> 包：`fireside-media` · 层：与 `rehearsal` `export` `import` 同层（依赖 `kernel` `world` `llm` `mediagen`）· 守护：INV-1（素材可见性按绑定目标裁决）、INV-4（素材是附件，不是叙事资产）、INV-6（绑定是元数据，不改定稿内容）、INV-7（缩略图 / 转码是可重算派生）、INV-9 · 里程碑：M4（上传、绑定、BlobStore）、M9（生成、画风、配乐）

## 1. 职责与边界

**一句话**：为一个世界维护一座素材库——人物画像、场景图、封面、配乐、环境音、音效——素材可以上传，也可以按世界的画风从设定生成；素材通过**绑定**挂到世界、人物、地点、剧本、幕上，但**永远不进真值、不进 hydration**。

**负责**

- `MediaAsset` 的生命周期：上传 / 生成 → `active` → `archived`（→ 物理清除，仅当无引用）；内容寻址去重；出处不可变
- `MediaBinding`：素材 ↔ 目标（世界 / 实体 / 剧本 / 幕）× 槽位（封面 / 场景 / 配乐 / 环境音 / 图集）
- `StylePreset`：世界级画风（提示词前后缀、负面描述、钉定模型、参考图），保证同一世界的产出风格一致
- `GenerationJob`：从设定组装描述（`PromptComposer`，纯函数；可选一次文本模型润色）→ 报价 → 调 `mediagen` → 产物落 `BlobStore` → 建资产 → 可选自动绑定
- `VoiceProfile` 与 `VoiceLine`：世界的旁白声线 / 人物声线，以及给稿纸上的旁白、台词、动作配音（§2.7、§2.8、§4.9）
- 素材内容的读取（含缩略图 / 转码等**派生变体**）与角色视图下的可见性裁决
- 引用检查（`E_MEDIA_IN_USE`）、孤儿清理（`gc`）、完整性检查（`doctor`）

**不负责**

- 与提供方对话（`mediagen`）；文件系统 IO（`BlobStore` 端口，`store` 实现）；HTTP 上传解析与流式下载（`server`）
- 人物 / 主体的**头像**字段本身：`Entity.avatar_ref` 归 `world`，`Principal.avatar_ref` 归 `access`；两者的值是一个 `med_` id，由各自的 PATCH 接口写入。本包只提供"该资产是否被引用"的查询
- 任何把素材内容送进模型上下文的行为：素材**不进** `memory.hydrate()`（INV-2 的输入集合不变），Agent 看不见画像

**三条硬规则**

1. **素材不是资产**（INV-4 的延伸）：`media_*` 表归"素材与附件表"类；导出的模组 / 剧本中每条**内容**仍可追溯到 fact / event，素材只是装饰；删掉整座素材库，叙事不缺一个字。
2. **出处不可变**：`provenance.kind ∈ {uploaded, generated, imported, sample}` 与生成时的模型 / 提示词在资产创建后不可改（触发器）；导入时原出处随文件走（`provenance.origin`），"生成"不能通过导出再导入洗成"上传"（PRD §12.2 的社区语境要求这条诚实）。
3. **可见性由知晓范围裁决，与设定同一套语义**：每条绑定带 `knowledge`（common / secret + known_by），规则与 `Fact.knowledge` 逐字相同，缺省值按槽位给；给设定配的插图直接继承那条设定的 `knowledge`。角色视图只看得见"他知道"的绑定；未绑定的素材（库存）只有作者看得见。没有按槽位硬编码的第二套规则（INV-1 的素材版，D-051）。

## 2. 领域模型

在 `03-domain-model.md §9` 基础上展开。

### 2.1 MediaAsset

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `med_…` | |
| `world_id` | `wld_…`? | 空 = 全局素材（仅用于主体头像）|
| `kind` | `image \| audio` | |
| `role` | `portrait \| scene \| cover \| bgm \| ambience \| sfx \| voice \| reference \| other` | 用途标签，与 `mediagen.MediaPurpose` 同名；`reference` = 画风参考图 |
| `blob_ref` | `BlobRef`（sha256 hex）| 内容寻址；同内容同 ref |
| `mime` / `size_bytes` | | |
| `width` / `height` | int? | image |
| `duration_ms` | int? | audio |
| `title` | str | 缺省 = 文件名或提示词前 20 字 |
| `caption` | str? | 作者写的说明 / 替代文本；**不**自动从设定生成（避免泄漏秘密）|
| `tags[]` | str | |
| `provenance` | `MediaProvenance` | 不可变（见下）|
| `status` | `active \| archived` | |
| `created_at` / `updated_at` | | |

`MediaProvenance`：

| 字段 | 取值 | 说明 |
|---|---|---|
| `kind` | `uploaded \| generated \| imported \| sample` | |
| `generation_id` | `gen_…`? | `generated` 时必填 |
| `model` / `provider` | str? | `generated` 时记录 |
| `prompt_snapshot` | `{text, negative?, seed?, style_preset_name?}`? | `generated` 时快照（作者可见；角色视图隐藏）|
| `import_job_id` | `imp_…`? | `imported` |
| `origin` | `MediaProvenance`? | `imported` 时携带来源文档中的原出处（**不可洗白**）|
| `license_note` | str? | 上传素材的授权说明（PRD §12.1）|

### 2.2 MediaBinding

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `bnd_…` | |
| `asset_id` | `med_…` | |
| `target` | `{kind: world \| entity \| channel \| act \| fact, id}` | 跨上下文 id 引用（A5）|
| `slot` | `cover \| scene \| bgm \| ambience \| gallery \| illustration` | 见槽位表 |
| `knowledge` | `{scope: common \| secret, known_by: ent_id[]}`? | **谁看得见这条绑定**，语义 = `Fact.knowledge`（`03-domain-model.md §3.3`）。`target.kind = fact` 时必须为空（继承那条 fact 的 knowledge，随它改、随它终止）；其余目标缺省按槽位：`cover / scene / bgm / ambience / gallery → common`，作者可改为 secret 并列 known_by |
| `sort_order` | int | `gallery` 用 |
| `created_at` | | |

槽位与目标的合法组合及多重性：

| slot | world | entity | channel | act | fact | 多重 |
|---|---|---|---|---|---|---|
| `cover` | ✓ | | ✓ | | | 单 |
| `scene` | | ✓（place）| | ✓ | | 单 |
| `bgm` | | | ✓ | ✓ | | 单 |
| `ambience` | | ✓（place）| | ✓ | | 单 |
| `gallery` | ✓ | ✓ | ✓ | ✓ | | 多 |
| `illustration` | | | | | ✓ | 多 |

- **插图**（`fact` 目标）是"图片是对设定的描述"的直接形态：一把钥匙的图、一张地图、一份名单的照片。它没有自己的 `knowledge`，可见性、层归属、终止全部跟着那条 fact；fact 被修订时插图不自动迁移（作者在新版本上重挂），fact 在某条线上终止后插图在那条线上也"不再作数"（导出与角色视图都不带）。

- 人物**画像**不是槽位：它是 `Entity.avatar_ref`（单值，归 `world`）。前端"设为画像" = `PATCH /entities/{id} {avatar_ref}`。画像永远 common（`13-access.md §4.2`：其他角色可见 `name / summary / avatar`）。
- 绑定到已定稿的幕**允许**：绑定是素材上下文的元数据（与 `Annotation` 同理，D-012），不触碰 `acts` / `events` 的任何列，INV-6 不受影响；导出剧本时它落在装饰层。
- 幕的 `scene` / `bgm` 优先于剧本级同槽位；剧本级优先于世界级（前端解析顺序，见 §4.7 `resolve_slot`）。

### 2.3 StylePreset（世界画风）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `sty_…` | |
| `world_id` | | |
| `name` | str | "水墨" / "胶片剧照" |
| `prompt_prefix` / `prompt_suffix` | str | 拼进每次生成的描述 |
| `negative` | str? | |
| `model` | str? | 钉定模型 id（→ `MediaCallContext.model_override`）|
| `options` | dict | 缺省参数（尺寸 / 质量 / 时长）|
| `reference_asset_ids[]` | `med_…` | `role=reference` 的参考图；模型有 `image_to_image` 能力时作为 style 参考送入 |
| `is_default` | bool | 每世界至多一个 |
| `created_at` / `updated_at` | | |

### 2.4 GenerationJob

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `gen_…` | |
| `world_id` | | |
| `purpose` | `MediaPurpose` | |
| `prompt` | `{text, negative?, seed?}` | 最终发出的描述（已含画风前后缀）|
| `draft` | `PromptDraft`? | 组装记录：`sources{entity_ids, fact_ids, act_id?}`、`polished: bool`、`user_edited: bool` |
| `style_preset_id` | `sty_…`? | |
| `model` | str? | 用户显式选择；空 = 路由 |
| `options` / `count` | | |
| `bind_to` | `{target, slot}`? | 成功后自动绑定；`portrait` 时为 `{entity_id}` → 写 `avatar_ref` 需用户在结果里点选，**不自动覆盖**已有画像 |
| `status` | `queued \| running \| succeeded \| failed \| cancelled` | |
| `progress` | `{stage, done, total}` | |
| `output_asset_ids[]` | | |
| `usage` | `MediaUsage`? | |
| `quote` | `MediaQuote` | 下单时的报价快照 |
| `error` | `{code, reason?, message}`? | |
| `created_at` / `started_at` / `ended_at` | | |

状态机：`queued → running → succeeded | failed | cancelled`；进程重启时 `queued / running → failed(E_INTERRUPTED)`（`14-store.md §4.11`）。

`GenerationJob` 另有两个可选字段：`channel_id`（账本按剧本归因，稿纸配音时填）与 `origin: manual | voice_line`（`voice_line` = 稿纸配音建的作业：不进素材面板的生成记录列表，也不占世界的活动作业上限，见 §4.9）。

### 2.5 PromptDraft（值对象，不持久化除非进入 job）

`PromptDraft { text, negative, sources: {entity_ids[], fact_ids[], act_id?}, style_preset_id?, polished: bool, llm_calls: int }`

### 2.6 BlobStore（端口，定义在 `fireside_kernel.blobs`）

二进制内容的**内容寻址**存储；`media` 与（经 `ArtifactStore`）`export` 共用一个实现。

```python
BlobRef = NewType("BlobRef", str)                        # sha256 hex（64 字符）

@dataclass(frozen=True)
class BlobInfo: ref: BlobRef; size_bytes: int; mime: str

class BlobStore(Protocol):
    async def put(self, data: bytes | BinaryIO, *, mime: str) -> BlobInfo: ...   # 幂等：已存在直接返回
    def open(self, ref: BlobRef) -> BinaryIO: ...                                # 不存在 → E_MEDIA_CONTENT_MISSING
    def exists(self, ref: BlobRef) -> bool: ...
    def stat(self, ref: BlobRef) -> BlobInfo: ...
    def local_path(self, ref: BlobRef) -> Path | None: ...                       # 本地实现给路径供零拷贝发送；远端实现返回 None
    def delete(self, ref: BlobRef) -> None: ...                                  # 只由 gc 调用
    def iter_refs(self) -> Iterator[BlobRef]: ...                                # gc / doctor
    # 派生变体（缩略图 / 转码）：可清空重建（INV-7）
    def put_derived(self, ref: BlobRef, variant: str, data: bytes, mime: str) -> None: ...
    def open_derived(self, ref: BlobRef, variant: str) -> BinaryIO | None: ...
    def clear_derived(self) -> None: ...
```

为什么内容寻址（D-043）：同一张图上传两次只存一份；导出 / 导入靠 sha256 判重；`doctor` 能校验完整性；引用计数不需要存，扫表即可。

### 2.7 VoiceProfile（声线）

一个声音的设定：世界的**旁白**（`entity_id = null`）或一个**人物**（`kind = character`）。每个世界每个目标至多一条（`UNIQUE(world_id, target_key)`，`target_key = entity_id ?? 'narrator'`）。

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `vox_…` | |
| `world_id` | | |
| `entity_id` | `ent_…`? | 空 = 旁白 |
| `model` | str? | 用哪个来配（`MediaCallContext.model_override`）；空 = 按 `voice` 用途的路由 |
| `options` | dict | 模型参数：`voice` / `voice_id` / `speed` / `instructions`……键与取值域由模型目录的 `OptionSpec` 声明，配音时由网关 `validate_options` 校验（裁掉不支持的键、越界报错）|
| `sample_text` | str | 试听台词 |
| `sample_asset_id` | `med_…`? | 采用的试听音频（`role = voice`）；素材被清除时置空 |
| `created_at` / `updated_at` | | |

试听不另建实体：就是一次普通生成作业（`purpose = voice`，`bind_to = {entity_id}`，标题"试听 · 名字"），出现在生成记录里、产物进素材库。"采用"= 把那次的 `model / options / sample_text` 与产物 id 写回声线。

### 2.8 VoiceLine（一条记录的配音）

1:1 稿纸记录（`events.id`，记录随草稿回滚被删时级联删除）。

| 字段 | 类型 | 说明 |
|---|---|---|
| `event_id` | `evt_…` | 主键 |
| `world_id` / `channel_id` / `act_id` | | |
| `speaker_entity_id` | `ent_…`? | 谁念；空 = 旁白 |
| `status` | `idle \| queued \| running \| failed` | 最近一次配音作业的状态；`idle` 不代表有配音 |
| `asset_id` | `med_…`? | 当前可播放的配音（`role = voice`）；重配期间旧配音仍可播放；素材被清除时置空 |
| `duration_ms` | int? | |
| `signature` | str? | 当前配音的设定摘要 `sha256(model, options, 念的文本)` |
| `pending_signature` | str? | 正在渲染的设定摘要（成功后转为 `signature`）|
| `generation_id` | `gen_…`? | 最近一次作业 |
| `error` | `{code, reason?, message}`? | `failed` 时 |

**过期**：记录不可变，所以"这句的声音还对不对"只取决于声线：`signature ≠` 按现在的声线算出的摘要 → 过期（界面"声线改过"）。不存过期标记，每次读取现算。

## 3. 端口

### 3.1 依赖端口（本包 domain 声明，外部实现）

```python
class MediaAssetRepository(Protocol):
    def add(self, a: MediaAsset) -> None: ...
    def get(self, id: MediaAssetId) -> MediaAsset: ...
    def find_by_blob(self, world_id: WorldId | None, ref: BlobRef) -> MediaAsset | None: ...   # 去重
    def update_meta(self, id, *, title=None, caption=None, tags=None, role=None, status=None) -> None: ...
    def list(self, world_id: WorldId | None, *, kind=None, role=None, status="active",
             bound_to: Target | None = None, q: str | None = None, cursor=None, limit=50) -> Page[MediaAsset]: ...

class MediaBindingRepository(Protocol):
    def add(self, b: MediaBinding) -> None: ...        # 单槽位冲突 → 替换（返回被替换者）
    def remove(self, id: BindingId) -> None: ...
    def for_target(self, target: Target) -> Sequence[MediaBinding]: ...
    def for_asset(self, asset_id: MediaAssetId) -> Sequence[MediaBinding]: ...

class StylePresetRepository(Protocol): add / get / update / delete / list(world_id) / set_default(world_id, id)

class GenerationJobRepository(Protocol): add / get / update / list(world_id, status?) / active_count(world_id)

class MediaReferenceQuery(Protocol):                   # store 实现：跨上下文扫描引用（A5）
    def references(self, asset_id: MediaAssetId) -> References: ...
    # References { entity_avatar_ids[], principal_ids[], binding_ids[], style_preset_ids[] }

class MediaVisibilityQuery(Protocol):                  # store 实现；INV-1 的素材版（§4.6 的 SQL 形态）
    def visible_asset_ids(self, world_id: WorldId, *, entity_id: EntityId,
                          channel_id: ChannelId | None, lineage: Sequence[ActId]) -> frozenset[MediaAssetId]: ...
    # 输入是 entity 而非 seat：知晓范围是角色的属性，与席位无关（facts_known 同理）

class EntityQuery(Protocol): ...                        # world 数据（已存在，03-world.md）；组装描述用
class FactsKnownQuery(Protocol): ...                    # world 数据（已存在）；组装描述只取 knowledge.scope=common 的 fact，除非作者勾选
class ActSceneQuery(Protocol):                          # rehearsal 数据，store 实现：act.scene + present entities + direction 摘要（作者侧）
    def scene_context(self, act_id: ActId) -> SceneContext: ...

class BlobStore(Protocol): ...                          # kernel 定义，store 实现
class ImageProbe(Protocol):                             # store 实现（Pillow）：探测尺寸、生成缩略图、去 EXIF
    def probe(self, data: bytes) -> tuple[str, int, int]: ...          # (mime, w, h)
    def thumbnail(self, data: bytes, max_px: int) -> tuple[bytes, str]: ...
    def strip_metadata(self, data: bytes) -> bytes: ...
class AudioProbe(Protocol):                             # store 实现：探测时长 / mime；转码可选
    def probe(self, data: bytes) -> tuple[str, int | None]: ...        # (mime, duration_ms)，无法确定时长时为 None

class MediaGateway / MediaQuoteEstimator / MediaModelCatalog   # 18-mediagen.md §3.2
class Gateway                                           # llm；仅 polish=true 时调用，purpose=media_prompt
class Clock / EventCollector                            # kernel
```

### 3.2 提供（application）

| 用例 | 说明 |
|---|---|
| `UploadAsset(world_id?, data, mime, filename, role?, title?, license_note?)` | 校验 mime 白名单与大小 → `strip_metadata`（去 EXIF / GPS）→ `probe` → `blob.put` → `find_by_blob` 去重（命中 → 返回既有资产，`created=false`）→ 建 `MediaAsset(provenance=uploaded)` → `MediaAssetCreated` |
| `GetAsset(id, view)` / `ListAssets(world_id, filters, view)` | 角色视图：按 `MediaVisibilityQuery` 过滤；返回 `MediaAssetRestricted`（无 `provenance.prompt_snapshot` / `generation_id` / 用量）|
| `OpenContent(id, variant?, view) -> (stream \| path, mime, size, etag)` | 可见性同上；`variant ∈ {thumb(256), medium(1024)}` 图像派生；音频无变体 |
| `UpdateAssetMeta(id, patch)` | 只允许 `title / caption / tags / role`；改 `provenance` → `E_IMMUTABLE` |
| `ArchiveAsset(id)` / `PurgeAsset(id)` | purge 前置：`references()` 全空，否则 `E_MEDIA_IN_USE(details=references)`；purge 删行，不删 blob（gc 负责）|
| `Bind(asset_id, target, slot, knowledge?, sort_order?)` / `Unbind(binding_id)` / `PatchBindingKnowledge(binding_id, knowledge)` / `BindingsFor(target)` | 组合校验（§2.2 表）；`knowledge` 校验与 `world.PatchKnowledge` 同规则（common ⇒ known_by 空；secret ⇒ 皆为本世界 character）；`fact` 目标禁止携带 `knowledge`；单槽位替换 → `MediaBindingChanged(target, slot, old?, new)` |
| `ResolveSlots(channel_id, act_id?) -> SlotView` | 一次取全舞台需要的：`cover`、`scene`、`bgm`、`ambience`（幕 > 剧本 > 世界）|
| `StylePresetService` | CRUD + `set_default` |
| `ComposePrompt(purpose, source, style_preset_id?, polish=false) -> PromptDraft` | §4.4；`polish=false` 时 0 次模型调用（AC-MED-06）|
| `QuoteGeneration(purpose, options, count, style_preset_id?, model?) -> MediaQuote` | 透传 `mediagen.quote`，解析画风的模型钉定与缺省参数 |
| `CreateGeneration(cmd) -> GenerationJob(queued)` | 校验 `policy.media_generation_enabled`（否则 `E_MEDIA_POLICY`）、同世界活动作业数 ≤ `media.max_active_generations`（缺省 2）→ 报价快照 → 建 job → 交给 server 的 `TaskRunner`（`kind=generation`）|
| `RunGeneration(job_id)`（后台）| §4.5 |
| `CancelGeneration(job_id)` | 取消任务；`cancelled` |
| `GcBlobs(dry_run) -> GcReport` | §4.8 |
| `IntegrityCheck() -> list[DoctorCheck]` | 抽样校验 sha256、缺失文件计数、孤儿计数 |
| `VoiceProfileService` | `list / save（按目标覆盖）/ delete`；人物须是本世界的 `character`，试听音频须是本世界的音频 |
| `VoiceLineService.list_lines(channel_id, act_ids, as_seat?)` | 这些幕里每条可配音记录的状态（`none / idle / queued / running / failed`、有无配音、是否过期、字数）；角色视图只含受众里有自己的记录 |
| `VoiceLineService.quote_lines / enqueue(channel_id, event_ids? , act_ids?, mode)` | `mode ∈ {missing, stale, all}`：只配没配过的 / 另加过期的 / 全部重配；排队中与生成中的不重复排。报价零模型调用；排队校验 `generation_enabled` |
| `VoiceLineService.run_next(channel_id)`（后台）| §4.9：一次配一条 |
| `VoiceLineService.cancel_queued / recover_interrupted / audio_for` | 撤下排队；启动时 `queued / running → failed(E_INTERRUPTED)`；取一条配音的素材（角色视图须在受众里）|

## 4. 内部结构与算法

```
fireside_media/
├── domain/
│   ├── asset.py         MediaAsset、MediaProvenance、MediaKind、MediaRole
│   ├── binding.py       MediaBinding、Target、Slot、SLOT_RULES（§2.2 表）
│   ├── style.py         StylePreset
│   ├── generation.py    GenerationJob 状态机、PromptDraft
│   ├── prompt.py        PromptComposer（纯函数）
│   ├── visibility.py    可见性规则（纯函数，输入由 MediaVisibilityQuery 提供）
│   ├── ports.py         §3.1 全部 Protocol
│   └── events.py        MediaAssetCreated / MediaAssetArchived / MediaBindingChanged / GenerationProgressed / GenerationSucceeded / GenerationFailed
├── application/
│   ├── upload.py  read.py  bindings.py  style.py  compose.py  generate.py  gc.py
│   └── policy.py        MediaPolicy（mime 白名单、大小、活动作业数、generation_enabled）
└── templates/zh-CN/     描述模板（§4.4）；术语与前端 i18n 共用
```

### 4.1 mime 白名单与大小

| kind | mime | 上限 |
|---|---|---|
| image | `image/png` `image/jpeg` `image/webp` | `media.max_upload_mb`（缺省 50）|
| audio | `audio/mpeg` `audio/ogg` `audio/wav` `audio/flac` | 同上 |

mime 由**魔数**判定，不信任上传声明；不在表内 → `E_MEDIA_UNSUPPORTED`。SVG 明确不收（脚本注入面）。图像入库前去除 EXIF / XMP（含 GPS）；音频保留标签。

### 4.2 内容寻址与去重

`blob.put` 先流式算 sha256 写到 `blobs/tmp/<uuid>`，完成后 `rename` 到 `blobs/sha256/<ab>/<cd>/<hex>`（原子；已存在则删临时文件）。`find_by_blob(world_id, ref)` 命中 → 返回既有资产并 `200`（而非 `201`）；跨世界同内容 → 各世界各一条资产记录、同一个 blob。

### 4.3 派生变体（INV-7）

`thumb`（最长边 256，WebP）、`medium`（最长边 1024，WebP）按需生成，`put_derived` 缓存；`clear_derived()` 随 `fireside db clear-caches` 一起清空。音频不做变体（浏览器直接播放白名单格式）。

### 4.4 描述组装（`PromptComposer`，零模型调用）

```
compose(purpose, source, style, opts):
  parts = []
  match purpose:
    portrait:   e = entities.get(source.entity_id)
                parts += [e.name, kind_word(e.kind), e.summary]
                parts += appearance_attributes(e.attributes)             # 键白名单：appearance / age / gender / build / clothing / hair / eyes / species
                parts += [render(f) for f in facts_known(e) if f.predicate in {has_trait, member_of, status_is} and f.knowledge.scope == common]
    scene:      ctx = scene_context(source.act_id)                        # place / time / setting / 在场实体名 / 方向的一句话（作者侧）
                parts += [ctx.place, ctx.time, ctx.setting] + [名字 × 在场] + [ctx.direction_gist]
    cover:      w = world; parts += [w.name, w.description]
    bgm / ambience: parts += [ctx.place, ctx.time, mood_words(ctx)]        # 音乐描述模板：情绪词表 × 场景
    sfx / voice: parts += [source.text]                                   # 用户直接给
  text = join(style.prompt_prefix, parts, style.prompt_suffix)
  return PromptDraft(text, negative=style.negative, sources={entity_ids, fact_ids, act_id}, polished=False, llm_calls=0)
```

- **秘密不进描述**：只取 `knowledge.scope = common` 的 fact；作者可在界面上显式勾选某条 `secret` fact 加入（记进 `draft.sources.fact_ids`，作者自负）。
- `polish=true`：把 `text` 交给 `llm.Gateway.call(purpose=media_prompt, output_schema=PolishedPrompt)`，要求"改写为面向图像 / 音乐模型的描述，不新增设定"；`llm_calls=1`；账本归因 `world_id` / `job_id`。缺省关（成本旋钮，与 Q-007 同类）。
- 用户随后可以任意编辑 `text`（`draft.user_edited=true`）；`sources` 仍保留作为出处。

### 4.5 生成作业（`RunGeneration`）

```
run(job_id):
  job.status = running（事务 1）；collect(GenerationProgressed(queued→running))
  style = presets.get(job.style_preset_id) or default(world)
  refs  = [blob.open(a.blob_ref) for a in style.reference_asset_ids if model has image_to_image]
  req   = GenerationRequest(purpose, prompt, options=style.options ⊕ job.options, count, references=refs,
                            ctx=MediaCallContext(world_id, job_id, act_id?, entity_id?, model_override=job.model or style.model))
  try:
      res = await gateway.generate(req, on_progress=lambda p: 节流 1s → collect(GenerationProgressed(p)))
  except DomainError as e:
      job.status = failed; job.error = {code, reason}; collect(GenerationFailed)（事务 2）; return
  except CancelledError:
      job.status = cancelled（事务 2）; raise
  stored = []
  for out in res.outputs:                                          （事务外，阻塞探测/文件 IO 在线程里执行）
      data = strip_metadata(out.data) if image else out.data
      info = await blob.put(data, mime=out.mime)
      duration_ms = out.duration_ms
      if audio and duration_ms is None:
          duration_ms = best_effort_audio_probe(data)               # 失败保持 None；不重发生成请求
      stored.append((out, info, duration_ms))
  for i, (out, info, duration_ms) in enumerate(stored):              （事务 3，一次提交全部产物）
      asset = MediaAsset(world_id, kind=modality, role=purpose, blob_ref=info.ref, …,
                         duration_ms=duration_ms,
                         title=f"{job.title_hint} · {i+1}",
                         provenance=MediaProvenance(kind=generated, generation_id, model, provider, prompt_snapshot))
      assets.add(asset); collect(MediaAssetCreated)
  若 job.bind_to ∧ len(outputs) == 1 ∧ slot != portrait: Bind(asset, target, slot)   # 多张 → 让用户挑，不自动绑
  job.status = succeeded; job.output_asset_ids; job.usage = res.usage; collect(GenerationSucceeded)
```

- 产物写入与 job 成功在**同一事务**：不会出现"资产存在但 job 失败"或反之；blob 文件先于事务写入，失败时成为孤儿由 gc 回收（可接受）。
- 每世界活动作业上限缺省 2；提供方并发由网关限流。
- 幂等：`RunGeneration` 对 `status ≠ queued` 的 job 直接返回。
- 音频时长优先保留提供方值；缺失时使用与上传相同的 `AudioProbe` 补资产元数据。探测失败不丢弃已交付音频，不改变生成用量或账本。既有资产不在此流程中批量回填。
- MP3 时长按完整 MPEG Layer III 音频帧统计，支持 MPEG-1/2/2.5、可变码率及拼接流，跳过 Xing/Info/VBRI 信息帧；不再用首帧码率推算整文件。它是编码帧时长，未精确扣除编码延迟或尾部填充，可能与解码/浏览器播放时长略有不同；无法可靠解析时保持空值。此探测不依赖运行环境安装 FFmpeg。正式回归为 `fireside-store/tests/test_audio_probes.py`、`fireside-media/tests/test_audio_duration.py` 和 `backend/tests/test_audio_duration_api.py`；真实中文 MP3 的离线回放已验证时长保存与重启读取，人工听感另行验收。

### 4.6 可见性（角色视图，INV-1）

规则只有一条，和 `facts_known` 一样：**知道的才看得见**。

```
known(k, entity) = k.scope == common or entity ∈ k.known_by                 # 03-domain-model §11.10 的同一个谓词

visible_asset_ids(world, entity, channel?, lineage):
  V  = { avatar_ref of every active entity in world }                        # 画像恒 common（13-access §4.2）
  for b in bindings(world) where b.target.kind ∈ {world, entity, channel, act}:
      if b.target.kind == channel and b.target.id != channel: continue         # 别的剧本的绑定不相干
      if b.target.kind == act and b.target.id ∉ lineage: continue              # 别条线上的幕不相干
      if known(b.knowledge, entity): V ∪= {b.asset_id}
  for b in bindings(world) where b.target.kind == fact:
      f = fact(b.target.id)
      if f ∈ facts_known(effective_facts(world, channel, tip(lineage)), entity): V ∪= {b.asset_id}   # 继承：知道且在这条线上生效
  return V
```

- 没有"在场"判断：作者想让没在场的人看不见某幕的场景图，就把那条绑定标 secret 并列 known_by。缺省 common 是因为幕的存在本身在角色视图里可见，场景图不比幕标题泄露更多。
- `knowledge` 改动立即生效、不版本化（与 `world.PatchKnowledge` 同），因此可见集合不缓存，每次现算。
- `GET /media/{id}/content` 在角色视图下对 `id ∉ V` 返回 `403 E_VISIBILITY_DENIED`；列表接口只返回 `V`；`MediaAssetRestricted` 去掉描述快照。客人（P2）的 `effective_entity` 由 `access` 强制（D-015）。
- 属性测试 V-1e 与 V-1a 共用同一个随机 `knowledge` 生成器：随机绑定 × 随机 scope / known_by，断言 `V == {b.asset_id | known(b.knowledge, entity)} ∪ 画像 ∪ 插图(facts_known)`。

### 4.7 槽位解析（前端与导出共用的服务端函数）

`resolve_slot(slot, world, channel?, act?, as_entity?) = act 绑定 ?? channel 绑定 ?? world 绑定 ?? None`，其中 `scene` 的回退链多一步：`act` → `act.scene.place` 对应的 place 实体 → `channel` → `world`。给定 `as_entity` 时链上每一级先过 `known()`，不知道的跳过（而不是返回空）。

### 4.8 孤儿清理（`gc`）

```
gc(dry_run):
  live = { a.blob_ref for a in media_assets (active ∪ archived) } ∪ { export artifacts 不在此处（独立目录）}
  for ref in blob.iter_refs(): if ref ∉ live: 若非 dry_run: blob.delete(ref)
  return GcReport{scanned, orphans, freed_bytes}
```

不自动跑；`fireside media gc` 手动，或全局设置"数据在哪"里的按钮。`doctor` 只报数不删。

### 4.9 稿纸配音

**念什么、谁念**（纯函数 `line_text`）：

| 记录 | 谁念 | 念的文本 |
|---|---|---|
| `narration` | 旁白声线 | 原文 |
| `speech` | 说话席位上的人物的声线 | 去掉首尾引号与括号里的舞台提示（"「（低声）你来了。」" → "你来了。"）|
| `action` | 旁白声线 | 主语省略时补上行动者的名字（"推开门。" → "周衡推开门。"）|
| 其余（内心独白、幕前指令、裁定、桌外、系统、降级摘要）| — | 不配音 |

`director / adjudication / ooc` 子 channel 里的记录一律不配；私聊里的台词照配，可见性跟受众走。没有声线的目标用模型缺省声音；单句上限 2000 字。

**执行**：每个剧本至多一个配音任务（组合根 `Container.submit_voice_lines`；任务在跑时新排队的由它接着配，不丢）。一次 `run_next`：

```
短写事务：取本剧本最早排队的一条（幕、幕内顺序）→ 按事件现算念的文本与声线
          → GenerationService.create_voice_line_job（purpose=voice、origin=voice_line、channel_id、不占世界活动作业上限、报价快照）
          → 该行 queued → running，记 pending_signature
事务外  ：GenerationService.run_generation（§4.5：调模型、落 blob、建资产、记账本）
短写事务：成功 → asset_id / duration_ms / signature；失败 → failed + error
          失败码为 E_PROVIDER_UNAVAILABLE / E_MEDIA_POLICY，或 reason ∈ {auth, missing_key} → 本剧本其余排队的一并失败（不逐条撞墙）
```

**自动配音**：剧本设置 `ChannelSettings.voice.auto`（缺省关）。组合根订阅 `EventAppended`（已提交；事件带 `kind`，不配音的类型直接跳过），同剧本的新记录攒成一批 `enqueue(mode=missing)` 后启动配音任务。

**可见性（INV-1）**：配音素材不挂绑定（库存素材，`/media/{id}/content` 只有作者看得见）；角色视图经 `GET /channels/{id}/voice-lines/{event_id}/audio` 取，按那条记录的**受众快照**裁决——与稿纸完全一致；不在受众里一律 404（不暴露存在与否）。配音不进 `memory.hydrate()`。

**账本（INV-9）**：每条配音是一次生成作业，`UsageRecord` 带 `job_id`、`world_id`、`channel_id`、`act_id`；顶栏"累计"因此包含本剧本的配音花费。

## 5. 关键流程

### 5.1 为人物生成画像

```mermaid
sequenceDiagram
  autonumber
  participant UI as 世界页 · 人物抽屉
  participant API as server
  participant M as media
  participant W as world(EntityQuery/FactsKnownQuery)
  participant MG as mediagen
  participant B as BlobStore
  participant T as TaskRunner
  UI->>API: POST /worlds/{w}/media/prompt-draft {purpose: portrait, entity_id}
  API->>M: ComposePrompt
  M->>W: entity + facts_known(common)
  M-->>UI: PromptDraft {text, sources, llm_calls: 0}
  UI->>API: POST /worlds/{w}/media/generations {dry_run: true, …}
  API->>MG: quote
  MG-->>UI: MediaQuote（写到按钮"画两张 · 约 ¥0.30"）
  UI->>API: POST /worlds/{w}/media/generations {purpose, prompt, count: 2, style_preset_id}
  API->>M: CreateGeneration → job(queued)
  API->>T: submit(kind=generation)
  API-->>UI: 202 GenerationJob
  T->>M: RunGeneration
  M->>MG: generate(req, on_progress)
  MG-->>API: GenerationProgressed → SSE generation.progress（世界流）
  MG-->>M: outputs×2, usage
  M->>B: put ×2
  M-->>API: GenerationSucceeded → SSE generation.succeeded
  UI->>API: PATCH /entities/{e} {avatar_ref: med_…}（用户在两张里点选）
```

### 5.2 上传并绑定为幕的场景图

```
POST /worlds/{w}/media (multipart)  → 魔数校验 → 去 EXIF → sha256 → 已存在? → 200 既有 : 201 新资产
POST /worlds/{w}/media/bindings {asset_id, target: {kind: act, id}, slot: scene}
  → SLOT_RULES 校验 → 单槽位替换 → MediaBindingChanged → SSE binding.changed（世界流）
舞台：ResolveSlots(channel, act) → ScenePlate 显示
```

### 5.3 导出模组带素材

`export` 通过端口 `AssetQuery`（`store` 实现）取 `assets[]` 清单与绑定，按 `include_media` 选项决定是否把字节打进 `bundle`（`10-export.md §4.10`、`30-contracts/03 §7`）；本包不参与导出流程。

## 6. 失败与边界情况

| 情况 | 处理 |
|---|---|
| 上传声明 `image/png` 但魔数是 SVG / HTML | `E_MEDIA_UNSUPPORTED`；不落盘 |
| 超过 `max_upload_mb` | `server` 中间件 `413 E_PAYLOAD_TOO_LARGE`（媒体上限独立于导入上限）|
| 同内容重复上传 | 返回既有资产，`created=false`；不产生第二条记录 |
| 磁盘满 | `blob.put` 抛 `E_INTERNAL(disk_full)`；`doctor` 检查 `blobs/` 所在分区可用空间 |
| blob 文件被人手工删了 | `OpenContent` → `404 E_MEDIA_CONTENT_MISSING`；`doctor` 报 `blobs_missing: n`；资产记录保留（出处仍可查）|
| 删除被引用的资产 | `E_MEDIA_IN_USE(details={entity_avatar_ids, principal_ids, binding_ids, style_preset_ids})`；界面列出"谁在用" |
| 归档资产仍被绑定 | 允许（归档只是从库里隐藏）；解析槽位时仍返回 |
| 插图所属 fact 被修订 / 撤回 | 绑定保留在旧版本上；旧版本在各线终止后插图随之不可见；作者在新版本上重挂（世界页 FactRow 提示"上一版有 1 张插图"）|
| 绑定 `knowledge.known_by` 指向他世界实体 | `E_VALIDATION`（与 `PatchKnowledge` 同）|
| 生成被内容策略拒绝 | job `failed(E_PROVIDER_REJECTED, reason=content_policy)`；描述保留可改 |
| 部分产出 | 有几张建几张；`job.error = null`，`progress.total` 校正；界面提示"对方过滤掉了 1 张" |
| 进程重启 | `queued / running` 作业 → `failed(E_INTERRUPTED)`；已写入的 blob 成为孤儿等 gc |
| 世界删除 | 前置"无 channel"已存在（`E_WORLD_IN_USE`）；世界删除级联删资产记录与绑定，blob 留给 gc |
| 实体归档 | 画像与绑定保留（归档实体仍可能被导出到 GM notes）|
| 画风引用的参考图被清除 | `PurgeAsset` 前置检查含 `style_preset_ids` → `E_MEDIA_IN_USE` |
| 全局素材（头像）被世界级接口访问 | `world_id` 不匹配 → `E_NOT_FOUND` |
| `generation_enabled=false` | `CreateGeneration` → `403 E_MEDIA_POLICY`；上传与绑定不受影响；前端隐藏"生成"入口（`GET /settings/policy`）|
| 配音中的记录随草稿回滚被删 | 配音行级联删除；已生成的音频留在素材库（库存，作者可清理）；费用照记 |
| 配音时没有钥匙 / 服务不通 | 该句 `failed(E_PROVIDER_UNAVAILABLE)`，本剧本其余排队的一并失败；作者接好服务后"补齐配音" |
| 声线改了 | 已配的句子不自动重配，标"声线改过"；作者按幕选"补齐，并重配声线改过的" |
| 配音素材被清除 | 配音行 `asset_id` 置空 → 显示为没配过；声线的试听同理 |
| 进程重启 | 排队中 / 生成中的配音 → `failed(E_INTERRUPTED)`（不自动续跑，免得重启后悄悄花钱）|

## 7. 验收与测试

守护的不变式：**INV-1**（V-1e：角色视图素材集合 == `known()` 为真的绑定，与 fact 同一谓词）、**INV-4**（V-4a：`media_*` 归"素材与附件表"；V-4c：删空素材表后模组 / 剧本导出的内容层 golden 不变）、**INV-6**（绑定不改 `acts` / `events`）、**INV-7**（V-7a 含 `clear_derived`）、**INV-9**（生成必记账本）。

| 验收 | 测试 |
|---|---|
| AC-MED-01 | `T-MED-01` 上传 PNG → 201；同文件再传 → 200 同 id；`blobs/` 只有一份；EXIF 已去除 |
| AC-MED-02 | `T-MED-02` 声明 png 实为 svg → `E_MEDIA_UNSUPPORTED`；超限 → 413 |
| AC-MED-03 | `T-MED-03` 绑定组合表：非法 `(target, slot)` → `E_VALIDATION`；`fact` 目标带 `knowledge` → `E_VALIDATION`；单槽位第二次绑定替换前者并发 `MediaBindingChanged(old, new)`；缺省 `knowledge` 按槽位填 |
| AC-MED-04 | `T-MED-04` 角色视图（属性测试，与 V-1a 共用 knowledge 生成器）：可见集合 == 画像 ∪ `known()` 为真的绑定 ∪ 所属 fact 在 `facts_known` 内的插图；secret 且 known_by 不含他的绑定与未绑定资产：列表不含、`/content` 403；被终止 fact 的插图在那条线上不可见 |
| AC-MED-05 | `T-MED-05` 删除被 `avatar_ref` / 绑定 / 画风引用的资产 → `E_MEDIA_IN_USE` 且 details 列全；解除后 purge 成功；gc 回收 blob |
| AC-MED-06 | `T-MED-06` `ComposePrompt(polish=false)` 在 `forbid_all_calls()` 下成功且不含任何 `secret` fact 文本；`polish=true` 恰 1 次 `media_prompt` 调用 |
| AC-MED-07 | `T-MED-07` test 提供方生成 2 张 → job `succeeded`、2 条资产 `provenance.kind=generated` 含 `prompt_snapshot`；账本 1 条 `job_id` 匹配；`PATCH provenance` → `E_IMMUTABLE` |
| AC-MED-08 | `T-MED-08` 造 running job → `recover_on_startup` → `failed(E_INTERRUPTED)`；孤儿 blob 被 `gc` 报告并删除 |
| AC-MED-09 | `T-MED-09` 绑定到已定稿的幕成功；`acts` / `events` 行未变（触发器未触发）|
| — | `T-MED-10` `resolve_slot`：幕 > 地点 > 剧本 > 世界 的回退链 |
| — | `T-MED-11` 缩略图：首次生成、二次命中、`clear_derived` 后重算字节一致 |
| — | `T-MED-12` `generation_enabled=false` → `E_MEDIA_POLICY`；上传照常 |
| AC-MED-10 | `test_voice_lines.py`：念的文本（台词去引号与舞台提示、动作补主语、独白不配）；台词用说话人声线、旁白与动作用旁白声线；作业 `origin=voice_line` 不进生成记录；账本带 `channel_id / act_id` |
| AC-MED-11 | 同上：改声线后只有那人的句子过期；`mode=stale` 只排过期的；排队中的不重复排 |
| AC-MED-12 | `test_voice_lines.py` / `test_voice_api.py`：角色视图的配音列表与音频只含受众里有自己的记录（私聊外的人 404）|
| AC-MED-13 | 服务不可用时同剧本排队的一并失败、只发 1 次请求；撤下排队；重启标记中断；草稿回滚级联删除配音行；`test_voice_api.py`：自动配音只配打开开关之后的新记录 |
| 架构 | `fireside_media` 不 import `fireside_store` / `httpx` / `PIL`（探测经端口）；AST 分层检查 |
