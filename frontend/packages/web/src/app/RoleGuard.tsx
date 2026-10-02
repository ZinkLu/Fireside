import { canSee, type Feature } from "@fireside/domain";
import { useEffect, type ReactNode } from "react";
import { Navigate } from "react-router";
import { useNotify } from "../shared/ui/notice";
import { useChannelScope } from "../shared/view/channelScope";

/** 角色视图下不可达的页面重定向回舞台。 */
export function RoleGuard({ feature, children }: { feature: Feature; children: ReactNode }) {
  const { channelId, viewMode } = useChannelScope();
  const notify = useNotify();
  const allowed = canSee(viewMode, feature);
  useEffect(() => {
    if (!allowed) notify("坐在席位上时看不见这些——回到作者视图再看");
  }, [allowed, notify]);
  if (!allowed) return <Navigate replace to={`/channels/${channelId}`} />;
  return <>{children}</>;
}
