// 契约资源的 TypeScript 形态（手写，镜像 design/30-contracts 与 00-foundation/03-domain-model.md）。
// 字段名 snake_case，与后端一致。将来由 OpenAPI 生成物替换（gen:api），短名保持不变。

export type WorldId = string;
export type EntityId = string;
export type FactId = string;
export type ChannelId = string;
export type SeatId = string;
export type SubChannelId = string;
export type EventId = string;
export type ActId = string;
export type BranchId = string;
export type RunId = string;
export type CandidateId = string;
export type ConflictId = string;
export type ReminderId = string;
export type AnnotationId = string;
export type ExportJobId = string;
export type ImportJobId = string;
export type TaskId = string;
export type MediaId = string;
export type BindingId = string;
export type StylePresetId = string;
export type GenerationId = string;
export type PrincipalId = string;
export type AgentProfileId = string;
export type AgentTraceId = string;

export interface Page<T> {
  items: T[];
  next_cursor?: string | null;
}

// ───────── 健康 / 任务 / 示例 ─────────
export interface Health {
  status: string;
  version: string;
}
export interface DoctorReport {
  checks: { name: string; ok: boolean; detail?: string }[];
}
export interface TaskResource {
  id: TaskId;
  task_id: TaskId;
  kind: string;
  status: string;
  ref?: { type: string; id: string } | null;
  progress?: Record<string, unknown> | null;
  result_ref?: string | null;
  error?: { code: string; message?: string } | null;
}
export interface Sample {
  name: string;
  title: string;
  description: string;
  installed: boolean;
  detail?: string;
}
export interface SampleInstallResult {
  world_id: WorldId;
  channel_id: ChannelId;
  branch_id: BranchId;
  act_id: ActId;
}

// ───────── world ─────────
export interface World {
  id: WorldId;
  name: string;
  description?: string | null;
  origin: { kind: "blank" | "sample" | "imported" | "forked"; source_ref?: string | null };
  license_note?: string | null;
  created_at: string;
  updated_at: string;
}
export interface WorldStats {
  characters: number;
  entities: number;
  facts: number;
  channels: number;
}
/** GET /worlds 与 GET /worlds/{id} 都附 stats */
export interface WorldSummary extends World {
  stats?: WorldStats;
}

export type EntityKind = "character" | "place" | "item" | "faction" | "concept";
export interface CharacterProfile {
  entity_id?: EntityId;
  persona?: string;
  voice?: string;
  motivation?: string;
  initial_beliefs?: string[];
  play_notes?: string;
  sheet?: Record<string, unknown> | null;
}
export interface Entity {
  id: EntityId;
  world_id: WorldId;
  kind: EntityKind;
  name: string;
  aliases: string[];
  summary?: string;
  attributes?: Record<string, unknown>;
  avatar_ref?: MediaId | null;
  status: "active" | "archived";
  profile?: CharacterProfile | null;
}

export type Predicate =
  | "located_in" | "status_is" | "owns" | "related_to" | "knows" | "believes" | "wants"
  | "hostile_to" | "allied_with" | "member_of" | "has_trait" | "owes" | "holds";
export interface Triple {
  subject: EntityId;
  predicate: Predicate | (string & {});
  object: EntityId | { literal: string };
  qualifier?: string;
}
export interface Knowledge {
  scope: "common" | "secret";
  known_by: EntityId[];
}
export type Presentation = "boxed" | "gm_notes";
export interface Provenance {
  kind: "import" | "handwritten" | "driver" | "adopted" | "picked" | "promoted" | "revision";
  author_role: "driver" | "seat" | "system" | "importer";
  source_event_ids?: EventId[];
  source_fact_id?: FactId | null;
  source_candidate_id?: CandidateId | null;
  import_job_id?: ImportJobId | null;
}
export interface FactTermination {
  id: string;
  fact_id: FactId;
  act_id?: ActId | null;
  cause: "event" | "resolution" | "revision" | "retract";
  cause_ref?: string | null;
  note?: string | null;
}
export interface Fact {
  /** 角色视图下 presentation / provenance 不出现，knowledge 只有 scope */
  id: FactId;
  world_id: WorldId;
  layer: "world" | "channel";
  channel_id?: ChannelId | null;
  born_act_id?: ActId | null;
  statement: string;
  structured?: Triple | null;
  knowledge: Knowledge;
  presentation: Presentation;
  provenance: Provenance;
  revision_of?: FactId | null;
  tags: string[];
  created_at: string;
  effective?: boolean;
  terminated_at_act?: ActId | null;
  born_depth?: number | null;
}
export interface FactDetail extends Fact {
  /** 仅作者视图 */
  terminations?: FactTermination[];
  revision_chain?: Fact[];
  references?: { last_depth?: number | null; count: number };
}

export interface GraphView {
  nodes: { id: EntityId; name: string; kind: EntityKind; archived?: boolean; avatar_ref?: MediaId | null }[];
  state_edges: {
    fact_id: FactId;
    subject: EntityId;
    predicate: string;
    object: EntityId | { literal: string };
    qualifier?: string | null;
    start?: number | null;
    end?: number | null;
    layer?: "world" | "channel";
    knowledge_scope?: string;
    modality?: "asserted" | "believed";
    own?: boolean | null;
  }[];
  event_edges: { event_id: EventId; subject: EntityId; predicate: string; object: EntityId | { literal: string }; at?: number }[];
  conflicts: Record<string, unknown>[];
  as_entity?: EntityId | null;
}

/** Permission-filtered temporal graph. Only explicit relationships are represented. */
export type EventGraphEdgeKind = "chronological" | "participation" | "relation";
export interface EventGraphNode {
  id: string;
  kind: "event" | "entity";
  label: string;
  event_id?: EventId | null;
  act_id?: ActId | null;
  depth?: number | null;
  seq?: number | null;
  event_kind?: EventKind | null;
  text?: string | null;
  entity_kind?: EntityKind | null;
  avatar_ref?: MediaId | null;
}
export interface EventGraphEdge {
  id: string;
  source: string;
  target: string;
  kind: EventGraphEdgeKind;
  label: string;
  event_id?: EventId | null;
  predicate?: string | null;
}
export interface EventGraphView {
  schema_version: 1;
  branch_id: BranchId;
  nodes: EventGraphNode[];
  edges: EventGraphEdge[];
  meta: {
    total_nodes: number;
    total_edges: number;
    returned_nodes: number;
    returned_edges: number;
    truncated: boolean;
    focus: string | null;
    hops: number;
  };
}
export interface EventGraphParams {
  q?: string;
  kind?: string;
  author?: string;
  focus?: string;
  hops?: number;
  direction?: "both" | "incoming" | "outgoing";
  edge_kinds?: EventGraphEdgeKind[];
  from_depth?: number;
  to_depth?: number;
  limit?: number;
}

// ───────── channel ─────────
export type Preset = "screenwriter" | "trpg" | "custom";
export interface PermissionMatrix {
  preset: Preset;
  director_channel: boolean;
  narrator: boolean;
  adjudication: boolean;
  ooc_channel: boolean;
  private_channel: boolean;
  direction_kind: "destination" | "obstacle";
  agent_persona_kind: "character" | "player";
  driver_label: string;
}
export interface ChannelSettings {
  /** null = 继承安装策略 */
  parallel_limit: number | null;
  rounds_default: number;
  quote_before_run: boolean | null;
  cue_level_default?: "none" | "observable_cue";
  semantic_conflicts: boolean;
  cue_on_failure?: string;
  adjudication?: { reveal: string; rules_engine: string };
  insight?: { suspension_threshold: number; dead_fact_threshold: number };
  /** 稿纸配音：auto = 新的旁白、台词与动作落到稿纸后自动配音 */
  voice?: { auto: boolean };
  [k: string]: unknown;
}
export interface Channel {
  id: ChannelId;
  world_id: WorldId;
  title: string;
  permissions: PermissionMatrix;
  status: "active" | "completed" | "archived";
  settings: ChannelSettings;
  created_at: string;
  updated_at: string;
}
/** GET /channels、GET/POST/PATCH /channels/{id} 的形状（角色视图下无 usage / settings） */
export interface ChannelSummary extends Omit<Channel, "settings"> {
  settings?: ChannelSettings;
  canon_branch_id: BranchId | null;
  canon_depth: number;
  branch_count: number;
  active_branch_count: number;
  key_act_count: number;
  usage?: UsageAggregate | null;
}

export type Occupant =
  | { kind: "agent"; persona_kind?: string; player_persona?: unknown }
  | { kind: "human"; principal_id?: PrincipalId }
  | { kind: "vacant" };
export interface Seat {
  /** 角色视图下 occupant 只有 kind */
  id: SeatId;
  channel_id: ChannelId;
  role: "character" | "driver";
  entity_id?: EntityId | null;
  entity?: { id: EntityId; name: string; summary?: string; avatar_ref?: MediaId | null } | null;
  occupant: Occupant;
  sort_order: number;
  created_at?: string;
}

export interface SubChannel {
  can_message?: boolean;
  id: SubChannelId;
  channel_id: ChannelId;
  act_id: ActId;
  kind: "private" | "director" | "adjudication" | "ooc";
  member_seat_ids: SeatId[];
  status: "open" | "closed";
  opened_by: "driver" | "agent_request";
  cue_level: "none" | "observable_cue";
  place_hint?: string | null;
  summary_event_id?: EventId | null;
  events?: Event[];
}

export type EventKind =
  | "narration" | "speech" | "action" | "direction_note" | "degraded_summary"
  | "adjudication_process" | "adjudication_result" | "ooc" | "system" | "request"
  /** 角色的内心独白：受众只有本席位（作者视图看全部） */
  | "inner_monologue";
export interface Event {
  id: EventId;
  channel_id: ChannelId;
  sub_channel_id?: SubChannelId | null;
  sub_channel?: { id: SubChannelId; kind: SubChannel["kind"] } | null;
  act_id: ActId;
  seq: number;
  kind: EventKind;
  author: { seat_id: SeatId } | { role: "driver" } | { role: "system" };
  content: { text: string; structured?: Triple | null };
  audience_seat_ids: SeatId[];
  run_id?: RunId | null;
  created_at: string;
  /** dto 附带：= content.text */
  text?: string;
  structured?: Triple | null;
  sub_channel_kind?: SubChannel["kind"] | null;
}
export interface ScreenBlock {
  act: Act;
  events: Event[];
  /** 仅作者视图 */
  is_key_act?: boolean;
  present_seat_ids?: SeatId[];
}
export interface ScreenView {
  window?: { has_more: boolean; before_depth: number | null; total_acts: number };
  branch_id?: BranchId;
  acts: ScreenBlock[];
}

// ───────── timeline ─────────
export interface Act {
  id: ActId;
  channel_id: ChannelId;
  parent_act_id?: ActId | null;
  depth: number;
  branch_id: BranchId;
  status: "draft" | "committed" | "discarded";
  title?: string | null;
  scene?: { time?: string; place?: string; setting?: string } | null;
  committed_at?: string | null;
  created_at?: string;
}
export interface Branch {
  id: BranchId;
  channel_id: ChannelId;
  name: string;
  tip_act_id?: ActId | null;
  forked_from_act_id?: ActId | null;
  draft_act_id?: ActId | null;
  status: "active" | "abandoned";
  created_at?: string;
  updated_at?: string;
}
export interface TimelineBranch extends Branch {
  line_kind: "canon" | "parallel" | "aside";
}
export interface TimelineAct extends Act {
  is_key_act: boolean;
  usage?: Usage | null;
  has_draft?: boolean;
  /** 方向文本摘要 */
  direction?: string | null;
}
export interface TimelineView {
  channel_id: ChannelId;
  canon_branch_id: BranchId;
  root_act_id?: ActId | null;
  roots: ActId[];
  branches: TimelineBranch[];
  acts: TimelineAct[];
}

// ───────── local publications ─────────
export type WorkKind = "script" | "module";
export interface Work {
  id: string;
  kind: WorkKind;
  title: string;
  description: string;
  created_at: string;
  updated_at: string;
  versions_count: number;
  latest_version_id: string | null;
  latest_version_number: number | null;
}
export interface WorkVersion {
  id: string;
  work_id: string;
  number: number;
  status: "published" | "withdrawn";
  created_at: string;
  withdrawn_at: string | null;
  world_id: string;
  branch_id: string | null;
  to_act_id: string | null;
  acts_count: number;
}
export interface WorkSource { world_id?: string; branch_id?: string; to_act_id?: string }
export interface WorkDetail { work: Work; versions: WorkVersion[] }
export interface WorkPublication { work: Work; version: WorkVersion }
export interface WorkVersionDetail extends WorkPublication { reading: { format: "markdown"; content: string } }
export interface WorkUseResult { world_id: string; channel_id: string; branch_id: string; act_id: string; source_version_id: string }
export interface RedraftResult {
  branch: Branch;
  draft_act: Act;
  record: ActRecord;
}

// ───────── rehearsal ─────────
export interface Direction {
  text: string;
  granularity: "intent" | "scene";
  kind?: "destination" | "obstacle";
  placeholders?: { function: string; target?: EntityId }[];
  axis?: "information" | "agency" | "life" | "outcome" | "cost" | "none" | null;
  looks_like_dialogue?: boolean;
  hints?: string[];
}
export interface DirectionSuggestions {
  axis: string;
  suggestions: { axis_value: string; text: string }[];
}
export interface ActPlan {
  phases: { scope: "main" | (SubChannelId & {}); rounds: number; seat_order: SeatId[] }[];
  turn_policy: "round_robin" | "director_picks";
  pause_each_round: boolean;
  rounds_default: number;
  options?: Record<string, boolean>;
}
export interface Usage {
  calls?: number;
  tokens_in?: number;
  tokens_out?: number;
  cost_usd_micros: number;
}
export interface Summary {
  achievement: { goal: string; status: "achieved" | "partial" | "missed"; evidence_event_ids: EventId[] }[];
  deviations: {
    kind: "within_direction" | "outside_direction";
    text: string;
    evidence_event_ids: EventId[];
    disposition?: "keep_as_thread" | "redo" | null;
  }[];
  candidates?: unknown[];
  facts_invoked?: FactId[];
  model?: string;
  usage?: Usage | null;
}
export interface ActRecord {
  act_id: ActId;
  direction: Direction | null;
  present_seat_ids: SeatId[];
  kind: "rehearsal" | "tidy";
  plan?: ActPlan | null;
  summary?: Summary | null;
  usage?: Usage | null;
  is_key_act: boolean;
}
export type RunStatus = "queued" | "running" | "awaiting_human" | "succeeded" | "failed" | "cancelled";
export interface Run {
  id: RunId;
  act_id: ActId;
  channel_id: ChannelId;
  branch_id: BranchId;
  status: RunStatus;
  plan?: ActPlan;
  cursor?: { phase_index: number; round: number; seat_id: SeatId } | null;
  awaiting?: { seat_id: SeatId; since: string; options: ("skip" | "let_agent")[] } | null;
  first_seq?: number | null;
  last_seq?: number | null;
  usage?: Usage | null;
  error?: { code: string; message?: string; stage?: "perform" | "summary" } | null;
  started_at?: string | null;
  ended_at?: string | null;
}
export interface FactCandidate {
  id: CandidateId;
  act_id: ActId;
  statement: string;
  structured?: Triple | null;
  gate1_reason?: string;
  source_event_ids: EventId[];
  author_role: "driver" | "seat" | "importer";
  default_layer: "world" | "channel";
  default_known_by: EntityId[];
  status: "pending" | "adopted" | "discarded" | "conflicted";
  conflict_ids: ConflictId[];
  duplicate_of_fact_id?: FactId | null;
}
export interface Conflict {
  id: ConflictId;
  channel_id: ChannelId;
  act_id: ActId;
  candidate_id: CandidateId;
  existing_fact_id: FactId;
  kind: "structural" | "semantic";
  status: "open" | "resolved";
  resolution?: { choice: ConflictChoice; resolved_at: string } | null;
  note?: string | null;
  /** GET /channels/{id}/conflicts 附带 */
  existing_fact?: Fact | null;
  candidate?: FactCandidate | null;
  existing_born_depth?: number | null;
}
export interface DecisionResult {
  draft_act_id?: ActId | null;
  draft_opened?: boolean;
}
export type AdoptResult = FactCandidate & DecisionResult;
export interface ResolveResult extends DecisionResult {
  conflict: Conflict;
  candidate: FactCandidate;
}
export type PickResult = Fact & DecisionResult;
export type ConflictChoice = "keep_existing" | "take_new" | "both_as_claim" | "both_hold";
export interface Reminder {
  id: ReminderId;
  channel_id: ChannelId;
  act_id: ActId;
  timing: "pre" | "post";
  kind: "co_presence_relation" | "suspended_item" | "open_thread" | "related_history";
  text: string;
  fact_ids: FactId[];
  entity_ids: EntityId[];
  annotation_id?: AnnotationId | null;
  status: "shown" | "dismissed" | "used";
}
export interface Annotation {
  id: AnnotationId;
  channel_id: ChannelId;
  act_id: ActId;
  kind: "thread" | "note";
  text: string;
  refs: { event_ids: EventId[]; fact_ids: FactId[] };
  status: "open" | "resolved";
  resolved_act_id?: ActId | null;
}
export interface Quote {
  calls: { purpose: string; model: string; count?: number; est_tokens_in: number; est_tokens_out: number; est_usd_micros: number; cost_unknown?: boolean }[];
  total_usd_micros: number;
  basis: "history" | "default";
  parallel_factor: 1 | 2;
  cost_unknown?: boolean;
}
export interface ActDetail {
  act: Act;
  record: ActRecord;
  runs: Run[];
  candidates: FactCandidate[];
  conflicts: Conflict[];
  reminders: Reminder[];
  quote?: Quote | null;
  capabilities: { can_run: boolean; can_commit: boolean; can_redo: boolean; blockers: string[] };
}
export interface SummaryTask {
  task_id: TaskId;
  run_id: RunId;
}
/** as_seat 下的 GET /acts/{id}（01-rest-api §12）。 */
export interface ActDetailRestricted {
  act: Act;
  record: { present_seat_ids: SeatId[]; kind: ActRecord["kind"] };
  runs: Run[];
  awaiting?: { seat_id: SeatId } | null;
}
export type AnyActDetail = ActDetail | ActDetailRestricted;
export const isFullActDetail = (d: AnyActDetail): d is ActDetail => "capabilities" in d;

export interface NewActBody {
  direction: Pick<Direction, "text" | "granularity" | "placeholders" | "axis">;
  present_seat_ids: SeatId[];
  title?: string;
  scene?: Act["scene"];
  is_key_act?: boolean;
}

// ───────── insight ─────────
export interface BranchHead {
  branch_id: BranchId;
  name: string;
  tip_act_id?: ActId | null;
  depth: number;
}
export interface FactBrief {
  fact_id: FactId;
  statement: string;
}
export interface Comparison {
  channel_id: ChannelId;
  fork_act_id: ActId | null;
  fork_depth: number;
  a: BranchHead;
  b: BranchHead;
  per_depth_diff: { depth: number; count: number }[];
  terminal_diffs: { entity_id: EntityId | null; a_facts: FactBrief[]; b_facts: FactBrief[] }[];
  exclusive_events: { branch_id: BranchId; act_id: ActId; act_depth: number; event_id: EventId; fact_ids: FactId[] }[];
  fates: { entity_id: EntityId; a_status: string | null; b_status: string | null }[];
  note?: string | null;
}
export interface Suspension {
  subject_kind: "entity" | "fact";
  subject_id: string;
  label: string;
  introduced_act_id: ActId | null;
  introduced_depth: number;
  last_referenced_act_id?: ActId | null;
  last_referenced_depth: number;
  suspended_for: number;
}
export interface OocSignal {
  event_id: EventId;
  tag: "stuck" | "bored" | "confused" | "meta";
  quote: string;
}
export interface Diagnostics {
  channel_id: ChannelId;
  branch_id: BranchId;
  tip_act_id: ActId | null;
  computed_at: string;
  decay: { fork_act_id: ActId | null; fork_depth: number; branch_id: BranchId; other_branch_id: BranchId; per_depth_diff: { depth: number; count: number }[] }[];
  suspensions: Suspension[];
  dead_facts: Suspension[];
  dead_facts_excluded?: number;
  open_conflicts: { count: number; conflict_ids: ConflictId[] };
  ooc_signals: OocSignal[];
  ooc_unclassified?: number;
  thresholds?: { suspension: number; dead_fact: number };
  note?: string | null;
}

// ───────── agents（Agent 实例档案 / 试调用 / trace，作者专用）─────────
export type AgentRole = "actor" | "director" | "narrator" | "summarizer" | "direction_assistant" | "driver" | "authoring_assistant";
export type AgentLoopName = "pydantic_ai" | "claude_sdk" | "codex" | "kimi_code" | "opencode";
export type MonologueMode = "off" | "on_demand" | "every_turn";
export interface MonologuePolicy {
  mode: MonologueMode;
  /** 40..2000，缺省 240 */
  max_chars: number;
}
export interface AgentProfile {
  id: AgentProfileId;
  channel_id: ChannelId;
  role: AgentRole;
  seat_id?: SeatId | null;
  worldview: string;
  style: string;
  instructions: string;
  /** 档案里写的工具；空 = 角色缺省 */
  tools: string[];
  /** 实际会提供给实例的工具 */
  effective_tools: string[];
  monologue: MonologuePolicy;
  max_tool_calls: number;
  /** 本剧本覆盖的模型；null = 跟角色模板 */
  model?: string | null;
  /** 本剧本覆盖的命门幕模型；null = 跟角色模板 */
  key_act_model?: string | null;
  /** 平常实际用的模型；null = 设置页的缺省模型 */
  effective_model?: string | null;
  /** 最终系统提示词（基础指令 → 角色模板 → 本档案） */
  effective_system_prompt: string;
  version: number;
  /** false = 缺省档案，尚未写库 */
  persisted: boolean;
  updated_at?: string | null;
}
export interface AgentProfileIn {
  role: AgentRole;
  seat_id?: SeatId | null;
  worldview?: string | null;
  style?: string | null;
  instructions?: string | null;
  tools?: string[] | null;
  monologue?: MonologuePolicy | null;
  /** 0..16 */
  max_tool_calls?: number | null;
  /** 覆盖模板的模型；空串 = 回到跟模板 */
  model?: string | null;
  /** 覆盖模板的命门幕模型；空串 = 回到跟模板 */
  key_act_model?: string | null;
}
/** pydantic-ai-harness 的能力开关（缺省全开）。 */
export interface HarnessSettings {
  /** 按需加载的技能（SKILL.md） */
  skills: boolean;
  /** 只开放这些技能；null = 角色能用的全部 */
  skill_names?: string[] | null;
  /** 超长的工具结果外溢 */
  spill: boolean;
  /** 500..200000，缺省 8000 */
  spill_over_chars: number;
  /** 100..20000，缺省 1000 */
  spill_preview_chars: number;
  /** 上下文逼近窗口时自动压缩 */
  compact: boolean;
  /** (0.1, 1)，缺省 0.75 */
  compact_target_fraction: number;
  /** 0..50，缺省 3 */
  compact_keep_tool_pairs: number;
  /** 2..100，缺省 8 */
  compact_keep_messages: number;
}
/** 部分更新：只改传了的项。 */
export interface HarnessSettingsIn {
  skills?: boolean | null;
  skill_names?: string[] | null;
  spill?: boolean | null;
  spill_over_chars?: number | null;
  spill_preview_chars?: number | null;
  compact?: boolean | null;
  compact_target_fraction?: number | null;
  compact_keep_tool_pairs?: number | null;
  compact_keep_messages?: number | null;
}
export interface SkillDto {
  name: string;
  description: string;
  /** builtin = 随 Fireside 发布；否则是技能根目录的路径 */
  source: string;
}
/** GET /agent-loops、PUT /settings/agent-loop：可选的运行引擎、安装与登录状态、是否为全局引擎 */
export interface AgentLoopDto {
  name: AgentLoopName;
  title: string;
  description: string;
  /** 内置恒真；SDK 实现取决于可选依赖是否已安装，命令行实现取决于本机能否找到对应的命令行 */
  available: boolean;
  extra?: string | null;
  /** 驱动的本机命令行（如 kimi、opencode）；null = 不需要 */
  command?: string | null;
  /** Agent 模板里给这个引擎指定模型时的格式提示 */
  model_format?: string | null;
  /** 此刻能不能跑：内置看文本服务，SDK 实现看本机登录 / API 密钥，命令行实现看版本与本机登录 / 存的密钥；null = 探测不出 */
  ready?: boolean | null;
  /** 凭据来源：gateway = 经文本服务；api_key = 已配置的 API 密钥；login = 本机命令行登录 */
  auth?: "gateway" | "api_key" | "login" | null;
  /** 给界面的一句状态说明 */
  detail: string;
  /** 是否为全局运行引擎 */
  active: boolean;
}
/** GET /agent-templates：每个角色一份全局模板 */
export interface AgentTemplateDto {
  role: AgentRole;
  model: string | null;
  key_act_model: string | null;
  system_prompt: string;
  /** 缺省工具；空 = 内置缺省 */
  tools: string[];
  /** null = 跟随服务的全局配置 */
  loop: AgentLoopName | null;
  /** 没有档案覆盖时实际提供的工具 */
  effective_tools: string[];
  harness: HarnessSettings;
  /** 这个角色能用的技能（内置 + $FIRESIDE_HOME/skills） */
  skills_available: SkillDto[];
  version: number;
  updated_at?: string | null;
}
/** PUT /agent-templates/{role}：部分更新；model / key_act_model 传空串 = 回到缺省 */
export interface AgentTemplateIn {
  model?: string | null;
  key_act_model?: string | null;
  /** 最多 8000 字 */
  system_prompt?: string | null;
  tools?: string[] | null;
  /** 空串 / null = 跟随服务的全局配置 */
  loop?: AgentLoopName | "" | null;
  harness?: HarnessSettingsIn | null;
}
export interface ToolCall {
  name: string;
  args?: Record<string, unknown>;
  result_preview?: string;
  ms?: number;
  error?: string | null;
}
export interface AgentTraceSummary {
  id: AgentTraceId;
  role: AgentRole;
  purpose: string;
  outcome: "ok" | "failed" | "cancelled";
  seat_id?: SeatId | null;
  run_id?: RunId | null;
  act_id?: ActId | null;
  profile_id?: AgentProfileId | null;
  profile_version?: number | null;
  dry_run?: boolean;
  tool_calls: ToolCall[];
  inner_monologues: string[];
  requests?: number;
  tokens_in?: number;
  tokens_out?: number;
  cost_usd_micros?: number;
  error?: string | null;
  started_at: string;
  ended_at: string;
}
export interface AgentTrace extends AgentTraceSummary {
  output?: Record<string, unknown> | null;
  /** 这次调用所用的上下文构建记录（区块、检索与缓存统计）；未记录时为 null */
  context?: TraceContext | null;
  /** 当前运行引擎的消息转录（思考片段按 agents.keep_thinking 保留）；未保存时为 null */
  messages?: Record<string, unknown>[] | null;
}
/** 上下文构建的一个区块：标题、全文与可得的 token 估算。 */
export interface TraceContextSection {
  title: string;
  text: string;
  tokens?: number;
  note?: string;
}
/** 上下文构建记录：区块顺序与发给模型的上下文文本一致。 */
export interface TraceContext {
  sections: TraceContextSection[];
  retrieval?: string;
  cache_hits?: number;
  cache_misses?: number;
  llm_calls?: number;
  truncated?: string[];
  notes?: string[];
}
export interface AgentTraceQuery {
  run_id?: RunId;
  act_id?: ActId;
  seat_id?: SeatId;
  /** 1..500，缺省 50 */
  limit?: number;
}
export interface InvokeIn {
  seat_id: SeatId;
  /** 缺省 = 正传上的草稿幕（没有草稿则用正传最新一幕） */
  act_id?: ActId | null;
}
export interface InvokeOut {
  seat_id: SeatId;
  act_id: ActId;
  output: { speech?: string | null; action?: string | null };
  inner_monologues: string[];
  context_tokens: number;
  trace: AgentTraceSummary;
}

// ───────── export / import ─────────
export type ExportFormat = "json" | "bundle" | "markdown" | "html" | "pdf" | "foundry";
export interface ExportJob {
  id: ExportJobId;
  kind: "module" | "script";
  target: { world_id?: WorldId; branch_id?: BranchId };
  format: ExportFormat;
  options?: Record<string, unknown>;
  status: "queued" | "rendering" | "ready" | "failed";
  artifact_ref?: string | null;
  error?: { code: string; message?: string } | null;
}
export interface ImportItem {
  id: string;
  job_id: ImportJobId;
  kind: "entity" | "fact";
  payload: { name?: string; kind?: string; statement?: string; summary?: string; [k: string]: unknown };
  chunk_index?: number | null;
  source_excerpt?: string | null;
  status: "proposed" | "accepted" | "rejected" | "conflicted";
  reason?: string | null;
  conflict?: { existing_fact_id: FactId; kind: string } | null;
}
export interface ImportJob {
  id: ImportJobId;
  kind: "module" | "rulebook" | "script";
  mode?: "new_world" | "merge";
  status: "uploaded" | "parsing" | "proposed" | "accepting" | "done" | "failed";
  world_id?: WorldId | null;
  stats?: Partial<Record<
    | "chunks_total" | "chunks_done" | "chunks_failed" | "items_proposed" | "items_accepted"
    | "items_rejected" | "items_conflicted" | "entities_created" | "facts_created",
    number
  >>;
  items?: ImportItem[];
  next_cursor?: string | null;
  counts?: Record<string, number>;
  /** POST /imports/module 附带 */
  hint?: string | null;
  error?: { code: string; message?: string } | null;
}

// ───────── models / usage / settings ─────────
export interface ModelSpec {
  id: string;
  provider: string;
  tier: "strong" | "standard" | "cheap" | "local";
  context_window?: number;
  /** 每 1M token 的 USD 微单位；null = 价格未知。 */
  price_in?: number | null;
  price_out?: number | null;
  capabilities?: string[];
  max_output_tokens?: number;
  local?: boolean;
  /** 空槽位自动挑选时是否考虑（精选目录 / 本地发现）；false = models.dev 补齐的模型，点名才用。 */
  auto?: boolean;
  /** models.dev 的模型资料；目录外或本地发现的模型为 null。 */
  info?: ModelInfo | null;
  availability?: Availability | null;
}
export interface ModelInfo {
  name: string;
  family: string;
  release_date: string;
  knowledge: string;
  reasoning: boolean;
  tool_call: boolean;
  structured_output: boolean;
  open_weights: boolean;
  input_modalities: string[];
  output_modalities: string[];
  price_cache_read: number | null;
  price_cache_write: number | null;
  /** "" | alpha | beta | deprecated */
  status: string;
  /** models.dev 里的提供方 id */
  source: string;
}
export interface Availability {
  ok: boolean;
  latency_ms?: number | null;
  detail?: string | null;
  checked_at?: string;
}
export interface UsageAggregate {
  calls: number;
  tokens_in: number;
  tokens_out: number;
  cost_usd_micros: number;
  cost_unknown?: boolean;
  by_purpose?: { purpose: string; calls: number; tokens_in?: number; tokens_out?: number; cost_usd_micros: number }[];
  by_modality?: { modality: string; calls?: number; cost_usd_micros: number }[];
  records?: Record<string, unknown>[];
}
export interface ProviderView {
  name: string;
  kind?: string;
  key_source?: string | null;
  base_url?: string | null;
  key_masked?: string | null;
  has_key: boolean;
  kinds?: ("text" | "media")[];
  availability?: Availability | null;
}
export interface ProvidersView {
  providers: ProviderView[];
}
export interface ProviderInput {
  name: string;
  base_url?: string;
  api_key?: string;
  kinds?: ("text" | "media")[];
}
export interface ProviderTestResult {
  ok: boolean;
  latency_ms?: number;
  detail?: string;
  kinds_tested?: string[];
  results?: Partial<Record<"text" | "media", Availability>>;
}
/** 设置页的缺省模型（D-057）。空串 = 自动：从有钥匙的提供方里挑一个。 */
export interface ModelDefaults {
  /** 没有 Agent 指定模型时的缺省模型 */
  default: string;
  /** 分类、提炼等轻活用的模型 */
  cheap: string;
  /** 向量检索用的嵌入模型 */
  embed: string;
}
/** GET / PUT /settings/model-defaults */
export interface ModelDefaultsOut {
  /** 设置页里存的（空 = 自动） */
  configured: ModelDefaults;
  /** 此刻实际会用的（空 = 没有可用的） */
  effective: ModelDefaults;
  /** 开发 / CI 强制的模型；设了就压过一切 */
  forced?: string | null;
}
export interface Preferences {
  theme?: string;
  avatar_ref?: MediaId | null;
  currency: string;
  fx_rate?: number | null;
  language?: string;
  display_name?: string;
}
export type Policy = Record<string, unknown>;
export interface Principal {
  id: PrincipalId;
  kind: "owner" | "guest";
  display_name: string;
  avatar_ref?: MediaId | null;
  created_at?: string;
}
/** GET /me */
export interface Me {
  principal: Principal;
  channel_id: ChannelId | null;
  view: "author" | "seat";
  seat_id: SeatId | null;
  entity_id: EntityId | null;
  is_guest: boolean;
  capabilities: string[];
}
export interface Invite {
  id: string;
  channel_id: ChannelId;
  seat_id: SeatId;
  expires_at?: string | null;
  claimed_by?: PrincipalId | null;
}
export interface InviteCreated {
  invite: Invite;
  url: string;
}

// ───────── media ─────────
export type MediaRole = "portrait" | "scene" | "cover" | "bgm" | "ambience" | "sfx" | "voice" | "reference" | "other";
export interface MediaAsset {
  id: MediaId;
  world_id: WorldId | null;
  kind: "image" | "audio";
  role: MediaRole;
  mime: string;
  size_bytes: number;
  width?: number;
  height?: number;
  duration_ms?: number;
  title: string;
  caption?: string;
  tags: string[];
  provenance: {
    kind: "uploaded" | "generated" | "imported" | "sample";
    generation_id?: GenerationId;
    model?: string;
    provider?: string;
    prompt_snapshot?: { text: string; negative?: string; seed?: number; style_preset_name?: string };
    import_job_id?: ImportJobId;
    license_note?: string;
  };
  status: "active" | "archived";
  created_at: string;
  updated_at: string;
  content_url: string;
  thumb_url?: string;
  created?: boolean;
}
export interface MediaBinding {
  id: BindingId;
  world_id?: WorldId;
  asset_id: MediaId;
  target: { kind: "world" | "entity" | "channel" | "act" | "fact"; id: string };
  slot: "cover" | "scene" | "bgm" | "ambience" | "gallery" | "illustration";
  knowledge?: Knowledge | null;
  sort_order?: number;
}
export interface ResolvedSlot {
  slot?: string;
  asset_id: MediaId;
  binding_id: BindingId;
  source_kind: "act" | "entity" | "channel" | "world";
  source_id: string;
}
export interface SlotView {
  cover?: ResolvedSlot | null;
  scene?: ResolvedSlot | null;
  bgm?: ResolvedSlot | null;
  ambience?: ResolvedSlot | null;
}
export type MediaPurpose = "portrait" | "scene" | "cover" | "bgm" | "ambience" | "sfx" | "voice";
export interface StylePreset {
  id: StylePresetId;
  world_id: WorldId;
  name: string;
  prompt_prefix: string;
  prompt_suffix: string;
  negative?: string | null;
  model?: string | null;
  options: Record<string, unknown>;
  reference_asset_ids: MediaId[];
  is_default: boolean;
}
export interface PromptDraft {
  text: string;
  negative?: string | null;
  sources: { entity_ids: EntityId[]; fact_ids: FactId[]; act_id?: ActId | null };
  style_preset_id?: StylePresetId | null;
  polished: boolean;
  user_edited?: boolean;
  llm_calls: number;
}
export interface MediaQuote {
  lines: { purpose: string; model: string; count: number; unit: string; units: number; est_usd_micros: number; cost_unknown: boolean }[];
  total_usd_micros: number;
  cost_unknown: boolean;
}
export interface GenerationJob {
  id: GenerationId;
  world_id: WorldId;
  purpose: MediaPurpose;
  prompt: { text: string; negative?: string | null; seed?: number | null };
  style_preset_id?: StylePresetId | null;
  model?: string | null;
  count: number;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  progress: { stage: string; done: number; total: number };
  output_asset_ids: MediaId[];
  usage?: Record<string, unknown> | null;
  quote?: MediaQuote | null;
  error?: { code: string; reason?: string; message?: string } | null;
  title_hint?: string;
  channel_id?: ChannelId | null;
  /** voice_line = 稿纸配音的作业（不出现在素材面板的生成记录里） */
  origin?: "manual" | "voice_line";
  created_at: string;
}

// ───────── 声线与配音（19-media.md §4.9）─────────
export type VoiceProfileId = string;
export interface VoiceProfile {
  id: VoiceProfileId;
  world_id: WorldId;
  /** null = 旁白 */
  entity_id: EntityId | null;
  model: string | null;
  /** 模型参数：voice / speed / instructions …（键随模型而变） */
  options: Record<string, unknown>;
  sample_text: string;
  sample_asset_id: MediaId | null;
  created_at: string;
  updated_at: string;
}
export type VoiceMode = "missing" | "stale" | "all";
export interface VoiceLine {
  event_id: EventId;
  act_id: ActId;
  /** null = 旁白念（旁白与动作） */
  speaker_entity_id: EntityId | null;
  status: "none" | "idle" | "queued" | "running" | "failed";
  has_audio: boolean;
  asset_id: MediaId | null;
  duration_ms: number | null;
  /** 有配音，但声线改过了 */
  stale: boolean;
  characters: number;
  error?: { code: string; message?: string; reason?: string | null } | null;
}
export interface VoiceQuote {
  lines: number;
  characters: number;
  total_usd_micros: number;
  cost_unknown: boolean;
  skipped: number;
}
export interface VoiceEnqueueResult {
  queued: EventId[];
  quote: VoiceQuote;
}

// ───────── 实时事件（30-contracts/02-realtime.md） ─────────
/** 事件信封；``id`` 是续传游标（不进缓冲的帧没有）。 */
export interface Envelope<T> {
  id?: string;
  ts: string;
  channel_id?: ChannelId;
  world_id?: WorldId;
  branch_id?: BranchId;
  act_id?: ActId;
  run_id?: RunId;
  payload: T;
}
export type StreamEvent =
  | { type: "act.opened" | "act.committed" | "act.discarded"; data: Envelope<Record<string, unknown>> }
  | { type: "run.started" | "run.succeeded" | "run.failed" | "run.cancelled"; data: Envelope<Run> }
  | { type: "run.progress"; data: Envelope<{ cursor: unknown; phase_scope: string; round: number; seat_id: SeatId | null }> }
  | { type: "run.awaiting_human"; data: Envelope<{ seat_id: SeatId; options: ("skip" | "let_agent")[] }> }
  | { type: "event.appended"; data: Envelope<Event> }
  | { type: "block.draft"; data: Envelope<BlockDraft> }
  | { type: "subchannel.opened"; data: Envelope<SubChannel> }
  | { type: "subchannel.closed"; data: Envelope<{ sub_channel?: SubChannel; summary_event?: Event | null }> }
  | { type: "summary.ready"; data: Envelope<Summary> }
  | { type: "candidate.decided" | "conflict.resolved" | "reminder.raised"; data: Envelope<Record<string, unknown>> }
  | { type: "fact.created" | "fact.terminated"; data: Envelope<Record<string, unknown>> }
  | { type: "branch.created" | "branch.updated" | "canon.changed"; data: Envelope<Record<string, unknown>> }
  | { type: "usage.updated"; data: Envelope<{ act_id?: ActId | null; branch_id?: BranchId | null; cost_usd_micros?: number }> }
  | { type: "seat.changed"; data: Envelope<Partial<Seat> & { seat_id?: SeatId }> }
  | { type: "export.ready"; data: Envelope<Record<string, unknown>> }
  | { type: "media.created" | "media.updated" | "media.archived" | "binding.changed"; data: Envelope<Record<string, unknown>> }
  | { type: "generation.progress" | "generation.succeeded" | "generation.failed" | "generation.cancelled"; data: Envelope<Record<string, unknown>> }
  | { type: "voice.changed"; data: Envelope<{ event_ids: EventId[] }> }
  | StreamResync;

/** 模型正在写的稿纸块（累计全文，不是增量）：落库后就是一条同 kind 的事件。只供显示，事件到达后作废。 */
export interface BlockDraft {
  /** 一次模型调用产出的一组块：一个演员回合、一段旁白或一条幕前指令。 */
  unit_id: string;
  /** 组内位置：inner:0、inner:1…、speech、action、narration、direction_note。 */
  block_id: string;
  kind: "speech" | "action" | "inner_monologue" | "narration" | "direction_note";
  author: { seat_id: SeatId } | { role: "driver" };
  /** 幕前指令写给谁。 */
  recipient_seat_id: SeatId | null;
  sub_channel_id: SubChannelId | null;
  /** 还没开出来的子场次的种类（幕前指令为 director）。 */
  sub_kind: string | null;
  text: string;
}

/** 游标已不在服务端缓冲里（过期或重启）：客户端合成的事件，收到后须重新读取。 */
export interface StreamResync { type: "stream.resync"; data: { reason: "evicted" | "restarted" } & Partial<Envelope<never>> }

export type WorldStreamEvent =
  | { type: "import.progress"; data: Envelope<{ job_id: ImportJobId; done: number; total: number; stage: string }> }
  | { type: "fact.created"; data: Envelope<Fact> }
  | { type: "fact.terminated"; data: Envelope<FactTermination> }
  | { type: "media.created" | "media.updated" | "media.archived" | "binding.changed"; data: Envelope<Record<string, unknown>> }
  | { type: "generation.progress" | "generation.succeeded" | "generation.failed" | "generation.cancelled"; data: Envelope<Record<string, unknown>> }
  | StreamResync;
