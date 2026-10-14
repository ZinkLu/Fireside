import { useLayoutEffect, useState } from "react";
import { useChannel } from "../../entities/channel";
import { useWorld } from "../../entities/world";
import { useChannelScope } from "../../shared/view/channelScope";
import { claimActiveStory, publishActiveStory, releaseActiveStory } from "./activeTheme";
import { useStoryTheme } from "./queries";

/** Identity and palette start together, after access validation, with an 800ms fallback. */
export function StoryThemeBinding() {
  const { channelId } = useChannelScope();
  const theme = useStoryTheme(channelId);
  const channel = useChannel(channelId);
  const world = useWorld(channel.data?.world_id);
  const [owner] = useState(() => Symbol("story"));
  const [expired, setExpired] = useState(false);
  useLayoutEffect(() => {
    claimActiveStory(owner);
    const timer = setTimeout(() => { setExpired(true); }, 800);
    return () => { clearTimeout(timer); releaseActiveStory(owner); };
  }, [owner]);
  const ready = expired || (!theme.isPending && !channel.isPending && (!world.isPending || channel.isError));
  useLayoutEffect(() => {
    if (!ready) return;
    publishActiveStory({ owner, channelId, spec: theme.data?.spec ?? null, ready: true,
      identity: channel.data ? { title: channel.data.title, worldId: channel.data.world_id, worldName: world.data?.name ?? channel.data.title } : null,
    });
  }, [ready, owner, channelId, theme.data, channel.data, world.data]);
  return null;
}
