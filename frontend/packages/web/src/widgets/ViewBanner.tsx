import { terms } from "@fireside/domain";
import { Banner, Button } from "@fireside/ui";
import { useSwitchView } from "../features/switchView";
import { useChannelScope } from "../shared/view/channelScope";

export function ViewBanner() {
  const { channelId, viewMode } = useChannelScope();
  const { exit, busy } = useSwitchView(channelId);
  if (viewMode.kind !== "seat") return null;
  const name = viewMode.displayName;
  return (
    <div className="role-view-banner"><Banner
      tone="muted"
      action={viewMode.locked ? undefined : <Button loading={busy} onClick={() => void exit()}>{terms.backToAuthor}</Button>}
    >
      <b>{name}</b> 的角色视图。仅显示该角色可见的内容，隐藏未参与的私下对话、其他故事线和作者方向。
    </Banner></div>
  );
}
