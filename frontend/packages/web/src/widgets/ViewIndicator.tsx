import { terms } from "@fireside/domain";
import { Button } from "@fireside/ui";
import { useSwitchView } from "../features/switchView";
import { useViewMode } from "../shared/view/viewStore";

export function ViewIndicator({ channelId }: { channelId: string }) {
  const view = useViewMode(channelId);
  const { exit, busy } = useSwitchView(channelId);
  if (view.kind !== "seat") return null;
  return <div className="view-indicator"><span>{view.displayName} · 角色视图</span>
    {!view.locked ? <Button loading={busy} onClick={() => void exit()}>{terms.backToAuthor}</Button> : null}
  </div>;
}
