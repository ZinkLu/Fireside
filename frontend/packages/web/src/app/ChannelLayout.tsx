import { Banner } from "@fireside/ui";
import type { ReactNode } from "react";
import { Outlet, useParams } from "react-router";
import { ChannelTopBar } from "../widgets/ChannelTopBar";
import { ViewBanner } from "../widgets/ViewBanner";
import { useSwitchView } from "../features/switchView";
import { ClientProvider } from "../shared/api/ClientProvider";
import { useChannelStream } from "../shared/api/realtime";
import { useNotify } from "../shared/ui/notice";
import { ChannelScopeContext, scopeOf, useChannelScope } from "../shared/view/channelScope";
import { useViewMode } from "../shared/view/viewStore";

/** /channels/:id/* 与 /theatre/:id 共用：按视图派生客户端 + 挂流。 */
export function ChannelScopeProvider({ children }: { children: ReactNode }) {
  const { channelId = "" } = useParams();
  const viewMode = useViewMode(channelId);
  const scope = scopeOf(channelId, viewMode);
  return (
    <ClientProvider asSeat={viewMode.kind === "seat" ? viewMode.seatId : undefined}>
      <ChannelScopeContext.Provider value={scope}>
        <StreamBinder />
        {children}
      </ChannelScopeContext.Provider>
    </ClientProvider>
  );
}

function StreamBinder() {
  const { channelId, asSeat } = useChannelScope();
  const notify = useNotify();
  const { exit } = useSwitchView(channelId);
  const state = useChannelStream(channelId, asSeat, {
    onSeatLost: () => {
      void exit();
      notify("这个席位已经不由你来演了，你回到了作者视图");
    },
    onRunFailed: () => { notify("这一幕没跑成，已回到开跑前", "danger"); },
  });
  if (state === "reconnecting") return <Banner tone="muted">连接中断，正在重连…</Banner>;
  return null;
}

export function ChannelLayout() {
  return (
    <ChannelScopeProvider>
      <ChannelTopBar />
      <ViewBanner />
      <hr />
      <Outlet />
    </ChannelScopeProvider>
  );
}
