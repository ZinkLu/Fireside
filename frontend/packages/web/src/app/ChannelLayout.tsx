import { Banner, Button } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Navigate, Outlet, useParams } from "react-router";
import { ChannelTopBar } from "../widgets/ChannelTopBar";
import { ViewBanner } from "../widgets/ViewBanner";
import { useSwitchView } from "../features/switchView";
import { StoryThemeBinding } from "../features/themes/StoryThemeBinding";
import { ClientProvider } from "../shared/api/ClientProvider";
import { authorClient, useGuestSession, type GuestIdentity } from "../shared/api/client";
import { useChannelStream } from "../shared/api/realtime";
import { useNotify } from "../shared/ui/notice";
import { ChannelScopeContext, scopeOf, useChannelScope } from "../shared/view/channelScope";
import { useViewMode } from "../shared/view/viewStore";

/** Validate a restored guest with the server before rendering any cached story content. */
function GuestAccessGuard({ channelId, children }: { channelId: string; children: ReactNode }) {
  const guest = useGuestSession();
  const identity = useQuery({
    queryKey: ["guestIdentity", guest?.principalId ?? "none"],
    queryFn: () => authorClient.GET<GuestIdentity>("/me"),
    enabled: Boolean(guest?.channelId),
    staleTime: 0,
    retry: false,
  });
  if (!guest) return <>{children}</>;
  if (!guest.channelId) return <Navigate replace to="/join/resume" />;
  if (channelId !== guest.channelId) return <Navigate replace to={`/theatre/${guest.channelId}`} />;
  if (identity.isPending) return <main className="creative-page"><p role="status">正在确认你的角色席位…</p></main>;
  const allowed = identity.data?.is_guest && identity.data.channel_id === channelId && identity.data.seat_id === guest.seatId;
  if (identity.isError || !allowed) return <main className="creative-page"><section className="panel empty-state"><h1>暂时无法进入这个席位</h1><p>会话可能已经过期，或邀请人调整了角色安排。请联系邀请人确认，也可以重新检查连接。</p><Button loading={identity.isFetching} onClick={() => { void identity.refetch(); }}>重新检查</Button></section></main>;
  return <>{children}</>;
}

/** /channels/:id/* 与 /theatre/:id 共用：按视图派生客户端 + 挂流。 */
export function ChannelScopeProvider({ children }: { children: ReactNode }) {
  const { channelId = "" } = useParams();
  const viewMode = useViewMode(channelId);
  const scope = scopeOf(channelId, viewMode);
  return (
    <GuestAccessGuard channelId={channelId}>
      <ClientProvider asSeat={viewMode.kind === "seat" ? viewMode.seatId : undefined}>
        <ChannelScopeContext.Provider value={scope}>
          <StoryThemeBinding />
          <StreamBinder />
          {children}
        </ChannelScopeContext.Provider>
      </ClientProvider>
    </GuestAccessGuard>
  );
}

function StreamBinder() {
  const { channelId, asSeat, viewMode } = useChannelScope();
  const guest = useGuestSession();
  const qc = useQueryClient();
  const notify = useNotify();
  const { exit } = useSwitchView(channelId);
  const state = useChannelStream(channelId, asSeat, {
    onSeatLost: () => {
      if (viewMode.kind === "seat" && viewMode.locked) {
        void qc.invalidateQueries({ queryKey: ["guestIdentity", guest?.principalId ?? "none"] });
        notify("这个席位的安排已经改变，请联系邀请人确认。", "danger");
        return;
      }
      void exit();
      notify("这个席位已经不由你来演了，你回到了作者视图");
    },
    onRunFailed: () => { notify("这一幕没跑成，已回到开跑前", "danger"); },
  });
  if (state === "reconnecting") return <Banner tone="muted">连接中断，正在重连…</Banner>;
  if (state === "closed" && guest) return <Banner tone="muted">故事连接已停止。若席位或会话发生变化，请刷新并联系邀请人。</Banner>;
  return null;
}

export function ChannelLayout() {
  return (
    <ChannelScopeProvider>
      <ChannelTopBar />
      <ViewBanner />
      <Outlet />
    </ChannelScopeProvider>
  );
}
