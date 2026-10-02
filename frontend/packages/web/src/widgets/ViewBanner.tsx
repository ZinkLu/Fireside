import { terms } from "@fireside/domain";
import { Banner, Button } from "@fireside/ui";
import { useSwitchView } from "../features/switchView";
import { useChannelScope } from "../shared/view/channelScope";

export function ViewBanner() {
  const { channelId, viewMode } = useChannelScope();
  const { exit } = useSwitchView(channelId);
  if (viewMode.kind !== "seat") return null;
  const name = viewMode.displayName;
  return (
    <Banner
      tone="muted"
      action={viewMode.locked ? <span>你是 {name}</span> : <Button onClick={() => void exit()}>{terms.backToAuthor}</Button>}
    >
      你现在坐在 <b>{name}</b> 的席位上——只看得见{name}看得见的。你不在场的私下交谈、其他线、驱动席的方向，都不在这张纸上。
    </Banner>
  );
}
