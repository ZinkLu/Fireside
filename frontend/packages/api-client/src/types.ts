// Prefer aliases to generated response schemas.
// Handwritten types describe resources exposed through open dictionaries in the contract.
import type { components } from "./generated";

type Schemas = components["schemas"];

export type WorldId = string;

export type EntityId = string;

export type ModuleId = string;

export type ModuleVersionId = string;

export type GameId = string;

export type SeatId = string;

export type MediaId = string;

/** HTTP header map for a single request; fetch normalizes header names. */
export type HeaderMap = Record<string, string>;

// Worlds and documents
export type WorldSource = Schemas["WorldSource"];

export type LibraryEntry = Schemas["LibraryEntry"];

export type SourceDocument = Schemas["SourceDocumentOut"];

export type World = Schemas["World"];

export type WorldWorkspace = Schemas["WorldWorkspaceOut"];

export type WorldDetail = Schemas["WorldDetail"];

export type WorldStats = Schemas["WorldStats"];

export type TreeNode = Schemas["TreeNode"];

export type Entity = Schemas["EntityOut"];

export type DocumentDirectoryEntry = Schemas["DocumentDirectoryEntry"];

export type DocumentSearchHit = Schemas["DocumentSearchHit"];

export type EntityInput = Schemas["EntityIn"];

export type EntityPatch = Schemas["EntityPatch"];

export type CharacterMeta = Schemas["CharacterMeta"];

export type KnowledgePage = Schemas["KnowledgePageOut"];

export type MarkdownImportPreview = Schemas["MarkdownImportPreviewOut"];

export type MarkdownImportResult = Schemas["MarkdownImportOut"];

export type MarkdownFile = Schemas["MarkdownFileIn"];

// Modules
export type Module = Schemas["Module"];

export type ModuleWorkspace = Schemas["ModuleWorkspaceOut"];

export type ModulePatch = Schemas["ModulePatch"];

export type ModuleListItem = Schemas["ModuleListItem"];

export interface DocProperty { key: string; value: string }

export type EditorDocType = string;

export type PropertySchema = Schemas["PropertySchema"];

export type PropertyKind = PropertySchema["kind"];

export type DocumentTypeSchema = Schemas["DocumentTypeSchema"];

export type RuleDocumentSchema = Schemas["RuleDocumentSchema"];

export type RuleSystem = Schemas["Rule"];

export type RuleCalcIn = Schemas["RuleCalcIn"];

export type RuleCalcOut = Schemas["RuleCalcOut"];

export type RuleAiTestIn = Schemas["RuleAiTestIn"];

export type RuleAiTestOut = Schemas["RuleAiTestOut"];

export type RuleText = Schemas["RuleTextOut"];

export type ModuleVersion = Schemas["ModuleVersionOut"];

export type ModuleFrontPage = Schemas["ModuleFrontPageOut"];

export type ModuleBook = Schemas["ModuleBookOut"];

export type ModuleBookEntry = Schemas["BookEntryOut"];

// Games
export type Library = Schemas["LibraryOut"];

export type ModuleCard = Schemas["ModuleCardOut"];

export type GameSummary = Schemas["GameSummary"];

export type GamePage = Schemas["GamePage"];

export type Sample = Schemas["SampleOut"];

export type Lobby = Schemas["LobbyOut"];

export type LobbySeat = Schemas["LobbySeatOut"];

export type SeatPlan = Schemas["SeatPlanIn"];

export type SeatRole = LobbySeat["role"];

export type SeatOccupant = NonNullable<SeatPlan["occupant"]>;

export type GameDetail = Schemas["GameDetail"];

export type GamePace = GameDetail["pace"];

export type GameEvent = Schemas["GameEvent"];

export type GameEventKind = GameEvent["kind"];

export type EventPage = Schemas["EventPage"];

export type ReadingProgress = Schemas["ReadingProgress"];

export type GameRecap = Schemas["GameRecap"];

export type RecapClue = Schemas["RecapClue"];

export type RecapLine = Schemas["RecapLine"];

export type SeatPublic = Schemas["SeatPublic"];

export type SeatDetail = Schemas["SeatDetail"];

export type StateItem = Schemas["StateItem"];

export type GmDesk = Schemas["GmDesk"];

export type WhisperThread = Schemas["WhisperThread"];

export type DocumentState = Schemas["DocumentState"];

export type WorkingPhase = NonNullable<GameDetail["working_phase"]>;

export type InviteOut = Schemas["InviteOut"];

export type InviteStatus = Schemas["InviteStatusOut"];

export type InvitePreview = Schemas["InvitePreviewOut"];

export type InvitePreviewStatus = InvitePreview["status"];

export type ClaimOut = Schemas["ClaimOut"];

export type Principal = Schemas["Principal"];

export type Me = Schemas["MeOut"];

// Authoring
export type AuthoringSession = Schemas["AuthoringSession"];

export type AuthoringMessage = Schemas["AuthoringMessage"];

export type AuthoringTarget = Schemas["AuthoringTarget"];

export type Citation = Schemas["Citation"];

export type Proposal = Schemas["Proposal"];

export type ProposalOperation = Schemas["Operation"];

export type ProposalConflict = Schemas["OperationConflict"];

export type ProposalResolution = Schemas["OperationResolution"];

export type ProposalBefore = Schemas["BeforeState"];

export type AuthoringCapabilities = Schemas["Capabilities"];

// ───────── Agent ─────────
export type AgentLoop = Schemas["AgentLoopDto"];

export type AgentLoopName = AgentLoop["name"];

export type AgentRole = Schemas["AgentTemplateDto"]["role"];

export type AgentTemplate = Schemas["AgentTemplateDto"];

export type AgentTemplateInput = Schemas["AgentTemplateIn"];

export type AgentTrace = Schemas["AgentTraceDto"];

export type AgentTraceSummary = Schemas["AgentTraceSummaryDto"];

export type HarnessSettings = Schemas["HarnessSettings"];

export type HarnessSettingsInput = Schemas["HarnessSettingsIn"];

export type ToolCall = Schemas["ToolCallDto"];

// Settings
export type ModelDefaults = Schemas["ModelDefaults"];

export type ModelDefaultsOut = Schemas["ModelDefaultsOut"];

export type ModelCatalog = Schemas["ModelCatalogOut"];

export type Preferences = Schemas["PreferencesConfig"];

export type Policy = Schemas["PolicyOut"];

export type GcReport = Schemas["GcReport"];

export type MediaReferences = Schemas["References"];

export interface Health {
  status: string;
  version?: string;
}

export interface DoctorCheck {
  name: string;
  ok: boolean;
  detail: string;
  fix_hint?: string | null;
}

export interface DoctorReport {
  checks: DoctorCheck[];
}

export interface Availability {
  ok: boolean;
  latency_ms?: number | null;
  detail?: string | null;
  checked_at?: string;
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
  /** Provider ID in the models.dev catalog. */
  source: string;
}

export interface ModelSpec {
  id: string;
  provider: string;
  tier: "strong" | "standard" | "cheap" | "local";
  context_window?: number;
  /** USD micros per million tokens. A null price is unknown. */
  price_in?: number | null;
  price_out?: number | null;
  capabilities?: string[];
  max_output_tokens?: number;
  local?: boolean;
  /** Include in automatic model selection. Catalog-only models can always be selected by name. */
  auto?: boolean;
  /** Catalog metadata is absent for locally discovered or unlisted models. */
  info?: ModelInfo | null;
  availability?: Availability | null;
}

export interface ProviderView {
  name: string;
  kind?: string;
  key_source?: string | null;
  base_url?: string | null;
  key_masked?: string | null;
  has_key: boolean;
  availability?: Availability | null;
}

export interface ProvidersView {
  providers: ProviderView[];
}

export interface ProviderInput {
  name: string;
  base_url?: string;
  api_key?: string;
  clear_key?: boolean;
}

export interface ProviderTestResult {
  ok: boolean;
  latency_ms?: number | null;
  detail?: string | null;
}

export interface UsageRecord {
  id: string;
  game_id?: string | null;
  seat_id?: string | null;
  purpose: string;
  model?: string | null;
  tokens_in?: number;
  tokens_out?: number;
  cost_usd_micros?: number;
  cost_unknown?: boolean;
  created_at?: string;
}

export interface UsageAggregate {
  calls: number;
  tokens_in: number;
  tokens_out: number;
  cost_usd_micros: number;
  cost_unknown?: boolean;
  by_purpose?: { purpose: string; calls: number; tokens_in?: number; tokens_out?: number; cost_usd_micros: number }[];
  by_modality?: { modality: string; calls?: number; cost_usd_micros: number }[];
  records?: UsageRecord[];
}

// Media
export type ImageView = Schemas["ImageView"];

export type StageFrame = Schemas["StageFrame"];

export type FaceFocus = Schemas["FaceFocus"];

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
  provenance: { kind: "uploaded" | "generated" | "imported" | "sample"; license_note?: string | null };
  status: "active" | "archived";
  created_at: string;
  updated_at: string;
  /** SHA-256 digest of the stored original; image addresses are built from it. */
  key: string;
  /** The face box the author set; null means the server's default box. */
  focus: FaceFocus | null;
  stage_frame?: StageFrame | null;
  /** How payloads describe the image; null for audio. */
  image: ImageView | null;
  created?: boolean;
}

export interface Page<T> {
  items: T[];
  next_cursor?: string | null;
}

// Realtime frames
/** What a live draft shows: GM narration, or the speech or action of an AI seat or of a figure the GM voices. */
export type GameDraftField = "narration" | "speech" | "action";

export interface GameDraft {
  seat_id: string;
  field: GameDraftField;
  /** The first reading beat of the reply the seat is writing, as clean Markdown; never a tag or a later beat. */
  text: string;
  /** The unseated figure an AI GM is voicing in this line, under the GM's seat; absent for a seat's own turn. */
  voice?: string;
  /** The module character that figure is, whose portrait shows with the line; null for an improvised figure. */
  doc?: string | null;
}

export interface GameWorking {
  busy: boolean;
  seat_id: string | null;
  error: string | null;
  /** What the AI is doing; older servers omit it. */
  phase?: WorkingPhase | null;
}

/** Frame payloads depend on the topic. Frames without IDs are transient. */
export interface FrameData {
  id?: string;
  game_id?: string;
  world_id?: string;
  payload?: unknown;
  reason?: string;
}

export type GameFrameType = "game.event" | "game.updated" | "seat.changed" | "usage.updated" | "game.draft" | "game.working" | "stream.resync";

export interface GameFrame {
  type: GameFrameType;
  id?: string;
  data: FrameData;
}

export interface WorldFrame {
  type: string;
  id?: string;
  data: FrameData;
}
