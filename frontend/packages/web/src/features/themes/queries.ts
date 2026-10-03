import type { StoryTheme, ThemeTemplate } from "@fireside/theme";
import { useQuery } from "@tanstack/react-query";
import { useClient, useGuestSession } from "../../shared/api/client";
import { latestStoryTheme } from "./themeState";

export const storyThemeKey = (channelId: string) => ["storyTheme", channelId] as const;
export const themeTemplatesKey = ["themeTemplates"] as const;

export function useStoryTheme(channelId: string) {
  const client = useClient();
  const guest = useGuestSession();
  return useQuery({
    queryKey: [...storyThemeKey(channelId), guest?.principalId ?? "author", client.options.asSeat ?? "author"],
    queryFn: ({ signal }) => client.GET<StoryTheme>(`/channels/${channelId}/theme`, { signal }),
    enabled: Boolean(channelId),
    refetchOnWindowFocus: true,
    structuralSharing: (previous, incoming) => latestStoryTheme(previous as StoryTheme | undefined, incoming as StoryTheme),
  });
}

export function useThemeTemplates(enabled = true) {
  const client = useClient();
  const guest = useGuestSession();
  return useQuery({
    queryKey: themeTemplatesKey,
    queryFn: ({ signal }) => client.GET<ThemeTemplate[]>("/themes/templates", { signal }),
    enabled: enabled && !guest,
    staleTime: 60_000,
    refetchOnWindowFocus: true,
  });
}
