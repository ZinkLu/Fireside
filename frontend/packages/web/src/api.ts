import type {
  Act,
  Branch,
  CharacterProfile,
  Channel,
  Fact,
  Message,
  ModuleExport,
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
  messages: Message[];
}

export interface TimelineView {
  branch: Branch;
  entries: ActView[];
  draft: ActView | null;
}

export interface ChannelBundle {
  world: World;
  channel: Channel;
  characters: CharacterProfile[];
  seats: Seat[];
  branches: Branch[];
  canon_branch_id: string | null;
}

async function req<T>(url: string, method = "GET", body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = (await res.json()) as { detail?: string };
      if (data.detail) detail = data.detail;
    } catch {
      // 保留 statusText
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const api = {
  models: () => req<ModelsResponse>("/api/models"),
  channels: () => req<ChannelBundle[]>("/api/channels"),
  channel: (id: string) => req<ChannelBundle>(`/api/channels/${id}`),
  timeline: (branchId: string) => req<TimelineView>(`/api/branches/${branchId}/timeline`),
  runAct: (branchId: string, direction: string, model: string, rounds: number) =>
    req<ActView>(`/api/branches/${branchId}/acts`, "POST", { direction, model, rounds }),
  commitAct: (branchId: string, actId: string) =>
    req<ActView>(`/api/branches/${branchId}/acts/${actId}/commit`, "POST"),
  discardAct: (actId: string) => req<{ ok: boolean }>(`/api/acts/${actId}`, "DELETE"),
  createBranch: (channelId: string, fromActId: string | null, name: string) =>
    req<Branch>(`/api/channels/${channelId}/branches`, "POST", { from_act_id: fromActId, name }),
  setCanon: (branchId: string) => req<Branch>(`/api/branches/${branchId}/canon`, "POST"),
  facts: (worldId: string) => req<Fact[]>(`/api/worlds/${worldId}/facts`),
  acceptFact: (actId: string, factId: string) =>
    req<Fact>(`/api/acts/${actId}/facts/${factId}/accept`, "POST"),
  promoteFact: (factId: string) => req<Fact>(`/api/facts/${factId}/promote`, "POST"),
  exportModule: (worldId: string) => req<ModuleExport>(`/api/exports/module/${worldId}`),
  exportScript: (branchId: string) => req<ScriptExport>(`/api/exports/script/${branchId}`),
};
