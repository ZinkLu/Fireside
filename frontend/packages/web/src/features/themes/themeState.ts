import type { StoryTheme } from "@fireside/theme";

/** A late fetch or mutation response must never roll a saved theme back. */
export function latestStoryTheme(previous: StoryTheme | undefined, incoming: StoryTheme): StoryTheme {
  return previous?.channel_id === incoming.channel_id && previous.revision > incoming.revision ? previous : incoming;
}
