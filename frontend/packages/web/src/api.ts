import type {
  Act,
  Branch,
  Channel,
  CharacterProfile,
  Comparison,
  DiagnosisReport,
  Fact,
  FactTermination,
  Message,
  Mode,
  ModuleExport,
  Occupant,
  Reminder,
  ScriptExport,
  Seat,
  World,
} from "./domain";

export interface ModelInfo {
  id: string;
  label: string;
  provider: string;
  key_env: string;
  configured: boolean;
}

export interface ModelsResponse {
  default: string;
  models: ModelInfo[];
}

export interface ActView {
  act: Act;
  /** 作者视图：这一幕全部场景；角色视图：该角色看得见的 */
  messages: Message[];
  /** 挂在这一幕上的子 channel（私下 / 导演提示 / 裁定 / 桌外） */
  channels: Channel[];
  accepted_candidate_ids: string[];
  accepted_termination_ids: string[];
  busy: boolean;
}

export interface TimelineView {
  branch: Branch;
  entries: ActView[];
  draft: ActView | null;
  /** null = 作者视图；否则是角色视图的角色 id */
  viewer: string | null;
}

export interface BranchFactsView {
  /** 在这条线上生效的设定：属于世界的 + 本线上出生的 */
  effective: Fact[];
  /** 只在别的平行线上成立、可以带过来的设定 */
  elsewhere: Fact[];
  /** 在这条线上已经不再成立的设定 */
  terminated: Fact[];
}

export interface ChannelBundle {
  world: World;
  channel: Channel;
  characters: CharacterProfile[];
  seats: Seat[];
  branches: Branch[];
  canon_branch_id: string | null;
  player_personas: Record<string, string>;
}

export interface WorldBundle {
  world: World;
  characters: CharacterProfile[];
  channels: Channel[];
}

export interface RunActBody {
  direction: string;
  model: string;
  rounds: number;
  narrate: boolean;
  director_notes: Record<string, string>;
  auto_direct: boolean;
}

export interface SegmentBody {
  kind: "public" | "private";
  model: string;
  rounds: number;
  member_ids?: string[];
  location?: string;
  setup?: string;
  narration?: string;
  narrate?: boolean;
}

export interface TurnBody {
  character_id: string;
  action: string;
  dialogue: string;
  attempt?: string;
  ooc?: string;
}

export type ExportFormat = "json" | "md" | "html";

async function req<T>(url: string, method = "GET", body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = (await res.json()) as { detail?: unknown };
      if (typeof data.detail === "string") detail = data.detail;
      else if (Array.isArray(data.detail)) detail = "填写的内容不完整";
    } catch {
      // 保留 statusText
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

const qs = (params: Record<string, string | undefined>) => {
  const entries = Object.entries(params).filter((e): e is [string, string] => !!e[1]);
  return entries.length ? `?${new URLSearchParams(entries)}` : "";
};

export const api = {
  models: () => req<ModelsResponse>("/api/models"),

  // 世界 / 角色
  worlds: () => req<World[]>("/api/worlds"),
  world: (id: string) => req<WorldBundle>(`/api/worlds/${id}`),
  createWorld: (name: string, description: string) => req<World>("/api/worlds", "POST", { name, description }),
  updateWorld: (id: string, patch: Partial<Pick<World, "name" | "description">>) =>
    req<World>(`/api/worlds/${id}`, "PATCH", patch),
  createCharacter: (worldId: string, name: string, persona: string) =>
    req<CharacterProfile>(`/api/worlds/${worldId}/characters`, "POST", { name, persona }),
  updateCharacter: (id: string, patch: Partial<Pick<CharacterProfile, "name" | "persona">>) =>
    req<CharacterProfile>(`/api/characters/${id}`, "PATCH", patch),
  deleteCharacter: (id: string) => req<{ ok: boolean }>(`/api/characters/${id}`, "DELETE"),

  // 剧本 / 席位
  channels: () => req<ChannelBundle[]>("/api/channels"),
  channel: (id: string) => req<ChannelBundle>(`/api/channels/${id}`),
  createChannel: (worldId: string, name: string, mode: Mode, characterIds: string[]) =>
    req<ChannelBundle>(`/api/worlds/${worldId}/channels`, "POST", { name, mode, character_ids: characterIds }),
  addSeat: (channelId: string, characterId: string) =>
    req<Seat>(`/api/channels/${channelId}/seats`, "POST", { character_id: characterId }),
  updateSeat: (id: string, patch: { occupant?: Occupant; player_persona?: string }) =>
    req<Seat>(`/api/seats/${id}`, "PATCH", patch),
  deleteSeat: (id: string) => req<{ ok: boolean }>(`/api/seats/${id}`, "DELETE"),

  // 平行线
  timeline: (branchId: string, viewer?: string) =>
    req<TimelineView>(`/api/branches/${branchId}/timeline${qs({ viewer })}`),
  createBranch: (channelId: string, fromActId: string | null, name: string) =>
    req<Branch>(`/api/channels/${channelId}/branches`, "POST", { from_act_id: fromActId, name }),
  renameBranch: (branchId: string, name: string) => req<Branch>(`/api/branches/${branchId}`, "PATCH", { name }),
  setCanon: (branchId: string) => req<Branch>(`/api/branches/${branchId}/canon`, "POST"),

  // 推演
  runAct: (branchId: string, body: RunActBody) => req<ActView>(`/api/branches/${branchId}/acts`, "POST", body),
  addSegment: (actId: string, body: SegmentBody) => req<ActView>(`/api/acts/${actId}/segments`, "POST", body),
  addNarration: (actId: string, content: string) =>
    req<ActView>(`/api/acts/${actId}/narration`, "POST", { content }),
  submitTurn: (actId: string, body: TurnBody) => req<ActView>(`/api/acts/${actId}/turn`, "POST", body),
  commitAct: (branchId: string, actId: string) =>
    req<ActView>(`/api/branches/${branchId}/acts/${actId}/commit`, "POST"),
  discardAct: (actId: string) => req<{ ok: boolean }>(`/api/acts/${actId}`, "DELETE"),
  acceptCandidate: (actId: string, candidateId: string) =>
    req<Fact>(`/api/acts/${actId}/candidates/${candidateId}/accept`, "POST"),
  acceptTermination: (actId: string, terminationId: string) =>
    req<FactTermination>(`/api/acts/${actId}/terminations/${terminationId}/accept`, "POST"),
  dismiss: (actId: string, itemId: string) => req<ActView>(`/api/acts/${actId}/dismiss/${itemId}`, "POST"),

  // 设定
  branchFacts: (branchId: string) => req<BranchFactsView>(`/api/branches/${branchId}/facts`),
  createFact: (worldId: string, statement: string, secret: boolean) =>
    req<Fact>(`/api/worlds/${worldId}/facts`, "POST", { statement, secret }),
  updateFact: (factId: string, patch: { statement?: string; secret?: boolean }) =>
    req<Fact>(`/api/facts/${factId}`, "PATCH", patch),
  deleteFact: (factId: string) => req<{ ok: boolean }>(`/api/facts/${factId}`, "DELETE"),
  promoteFact: (factId: string) => req<Fact>(`/api/facts/${factId}/promote`, "POST"),
  cherryPick: (branchId: string, factId: string) =>
    req<Fact>(`/api/branches/${branchId}/facts/${factId}/cherry-pick`, "POST"),

  // 诊断
  diagnosis: (branchId: string) => req<DiagnosisReport>(`/api/branches/${branchId}/diagnosis`),
  reminders: (branchId: string, memberIds: string[] = []) =>
    req<Reminder[]>(`/api/branches/${branchId}/reminders${qs({ members: memberIds.join(",") || undefined })}`),
  compare: (branchId: string, otherBranchId: string, model: string) =>
    req<Comparison>(`/api/branches/${branchId}/compare`, "POST", { other_branch_id: otherBranchId, model }),

  // 导出
  exportModule: (worldId: string) => req<ModuleExport>(`/api/exports/module/${worldId}`),
  exportScript: (branchId: string) => req<ScriptExport>(`/api/exports/script/${branchId}`),
  exportUrl: (kind: "module" | "script", id: string, format: ExportFormat) =>
    `/api/exports/${kind}/${id}${qs({ format: format === "json" ? undefined : format })}`,
};
