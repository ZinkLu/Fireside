import { useLayoutEffect } from "react";
import { useChannelScope } from "../../shared/view/channelScope";
import { activateStoryTheme } from "./activeTheme";
import { useStoryTheme } from "./queries";

/** Placed after access validation, shared by the writing workspace and theatre. */
export function StoryThemeBinding() {
  const { channelId } = useChannelScope();
  const theme = useStoryTheme(channelId);
  useLayoutEffect(() => {
    if (theme.data) return activateStoryTheme(theme.data.spec);
  }, [theme.data]);
  return null;
}
