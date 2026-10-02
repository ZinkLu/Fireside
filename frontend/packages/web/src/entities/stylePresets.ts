import type { StylePreset } from "@fireside/api-client";
import { useQuery } from "@tanstack/react-query";
import { useClient } from "../shared/api/client";

export function useStylePresets(worldId: string) {
  const c = useClient();
  return useQuery({ queryKey: ["stylePresets", worldId], queryFn: () => c.GET<StylePreset[]>(`/worlds/${worldId}/style-presets`) });
}
