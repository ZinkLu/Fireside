// 声线与稿纸配音的查询（19-media.md §4.9）。角色视图由 client 自带 as_seat，服务端按受众裁决。
import type { VoiceLine, VoiceProfile } from "@fireside/api-client";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";

export const voiceKeys = {
  profiles: (worldId: string) => ["voiceProfiles", worldId] as const,
  lines: (channelId: string) => ["voiceLines", channelId] as const,
};

export function useVoiceProfiles(worldId: string | undefined) {
  const c = useClient();
  return useQuery({
    queryKey: voiceKeys.profiles(worldId ?? ""),
    queryFn: () => c.GET<VoiceProfile[]>(`/worlds/${worldId ?? ""}/voice-profiles`),
    enabled: Boolean(worldId),
  });
}

/** 这些幕里每条可配音记录的状态；有排队或生成中的配音时每 1.5 秒刷新一次。``revision`` 变了（稿纸来了新记录）就重取。 */
export function useVoiceLines(channelId: string, actIds: readonly string[], revision: string) {
  const c = useClient();
  return useQuery({
    queryKey: [...voiceKeys.lines(channelId), c.options.asSeat ?? "author", actIds.join(","), revision],
    queryFn: () => c.GET<VoiceLine[]>(`/channels/${channelId}/voice-lines`, { query: { act_ids: [...actIds] } }),
    enabled: actIds.length > 0,
    placeholderData: keepPreviousData,
    refetchInterval: (query) => query.state.data?.some((line) => line.status === "queued" || line.status === "running") ? 1500 : false,
  });
}

export interface SpeechOptionSpec {
  kind: "enum" | "int" | "float" | "str";
  values?: (string | number)[] | null;
  min?: number | null;
  max?: number | null;
  default?: unknown;
}
export interface SpeechModel {
  id: string;
  provider: string;
  capabilities: string[];
  options: Record<string, SpeechOptionSpec>;
  local: boolean;
  availability?: { ok: boolean; detail?: string | null } | null;
}

const hasVoiceChoice = (m: SpeechModel) => "voice" in m.options || "voice_id" in m.options;

/** 能配音的服务（有 text_to_speech 能力的音频模型）与它们可调的参数；能选声音的排在前面。 */
export function useSpeechModels() {
  const c = useClient();
  return useQuery({
    queryKey: ["mediaModels", "speech"],
    queryFn: async () => (await c.GET<(SpeechModel & { modality: string })[]>("/media/models", { query: { modality: "audio" } }))
      .filter((m) => m.capabilities.includes("text_to_speech"))
      .sort((a, b) => Number(hasVoiceChoice(b)) - Number(hasVoiceChoice(a))),
  });
}
