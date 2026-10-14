import { Button } from "@fireside/ui";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Me, Seat } from "@fireside/api-client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useShellSlots, StorySidebarSlotsContext } from "../shared/view/shellSlots";
import { StorySidebar } from "../widgets/StorySidebar";
import { Navigate, Outlet, useLocation, useParams } from "react-router";
import { mediaCache } from "../shared/api/mediaCache";
import { ownsRestoredSeat } from "../shared/view/seatAccess";
import { saveStoryRoute } from "../shared/view/lastRoute";
import { StoryThemeBinding } from "../features/themes/StoryThemeBinding";
import { ClientProvider } from "../shared/api/ClientProvider";
import { authorClient, useGuestSession, type GuestIdentity } from "../shared/api/client";
import { useChannelStream } from "../shared/api/realtime";
import { useNotices } from "../shared/ui/notice";
import { ChannelScopeContext, scopeOf, useChannelScope } from "../shared/view/channelScope";
import { useViewMode, viewStore } from "../shared/view/viewStore";

/** Validate a restored guest with the server before rendering any cached story content. */
function GuestAccessGuard({ channelId, children }: { channelId: string; children: ReactNode }) {
  const guest = useGuestSession();
  const qc = useQueryClient();
  const identity = useQuery({
    queryKey: ["guestIdentity", guest?.principalId ?? "none"],
    queryFn: () => authorClient.GET<GuestIdentity>("/me"),
    enabled: Boolean(guest?.channelId),
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: true,
  });
  const revoked = Boolean(guest && !identity.isFetching && (identity.isError || identity.data && (!identity.data.is_guest || identity.data.channel_id !== guest.channelId || identity.data.seat_id !== guest.seatId)));
  useEffect(() => {
    if (revoked) { mediaCache.clear(); void qc.cancelQueries({ predicate: (query) => query.queryKey[0] !== "guestIdentity" }).then(() => { qc.removeQueries({ predicate: (query) => query.queryKey[0] !== "guestIdentity" }); }); }
  }, [revoked, qc]);
  if (!guest) return <>{children}</>;
  if (!guest.channelId) return <Navigate replace to="/join/resume" />;
  if (channelId !== guest.channelId) return <Navigate replace to={`/theatre/${guest.channelId}`} />;
  if (identity.isPending || identity.isFetching) return <main className="creative-page"><p role="status">正在确认你的角色席位…</p></main>;
  const allowed = identity.data?.is_guest && identity.data.channel_id === channelId && identity.data.seat_id === guest.seatId;
  if (identity.isError || !allowed) return <main className="creative-page"><section className="panel empty-state"><h1>暂时无法进入这个席位</h1><p>会话可能已经过期，或邀请人调整了角色安排。请联系邀请人确认，也可以重新检查连接。</p><Button loading={identity.isFetching} onClick={() => { void identity.refetch(); }}>重新检查</Button></section></main>;
  return <>{children}</>;
}

/** Restored owner views are checked before any previous seat's data is rendered. */
function OwnerSeatGuard({ channelId, children }: { channelId: string; children: ReactNode }) {
  const mode = useViewMode(channelId);
  const guest = useGuestSession();
  const qc = useQueryClient();
  const check = useQuery({
    queryKey: ["ownerSeatIdentity", channelId, mode.kind === "seat" ? mode.seatId : "author"],
    queryFn: async () => {
      const [me, seats] = await Promise.all([authorClient.GET<Me>("/me"), authorClient.GET<Seat[]>(`/channels/${channelId}/seats`)]);
      return mode.kind === "seat" && ownsRestoredSeat(seats, mode.seatId, me.principal.id);
    },
    enabled: !guest && mode.kind === "seat",
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: true,
  });
  useEffect(() => {
    if (!guest && mode.kind === "seat" && !check.isFetching && (check.isError || check.data === false)) {
      void qc.cancelQueries().then(() => { viewStore.exitSeat(channelId); mediaCache.clear(); qc.clear(); });
    }
  }, [guest, mode, check.isFetching, check.isError, check.data, channelId, qc]);
  if (guest || mode.kind !== "seat") return <>{children}</>;
  if (check.isFetching || !check.data) return <p role="status">正在确认你的角色席位…</p>;
  return <>{children}</>;
}

/** /channels/:id/* 与 /theatre/:id 共用：按视图派生客户端 + 挂流。 */
export function ChannelScopeProvider({ children }: { children: ReactNode }) {
  const { channelId = "" } = useParams();
  const viewMode = useViewMode(channelId);
  const scope = scopeOf(channelId, viewMode);
  return (
    <GuestAccessGuard channelId={channelId}><OwnerSeatGuard channelId={channelId}>
      <ClientProvider asSeat={viewMode.kind === "seat" ? viewMode.seatId : undefined}>
        <ChannelScopeContext.Provider value={scope}>
          <StoryRouteRecorder />
          <StoryThemeBinding key={`${channelId}:${scope.asSeat}`} />
          <StreamBinder />
          {children}
        </ChannelScopeContext.Provider>
      </ClientProvider>
    </OwnerSeatGuard></GuestAccessGuard>
  );
}

function StoryRouteRecorder() {
  const { channelId, asSeat } = useChannelScope();
  const location = useLocation();
  useEffect(() => { saveStoryRoute(sessionStorage, channelId, asSeat, `${location.pathname}${location.search}`); }, [channelId, asSeat, location.pathname, location.search]);
  return null;
}

function StreamBinder() {
  const { channelId, asSeat, viewMode } = useChannelScope();
  const guest = useGuestSession();
  const qc = useQueryClient();
  const { notify, dismiss } = useNotices();
  const shown = useRef(false);
  const state = useChannelStream(channelId, asSeat, {
    onSeatLost: () => {
      if (viewMode.kind === "seat" && viewMode.locked) {
        void qc.invalidateQueries({ queryKey: ["guestIdentity", guest?.principalId ?? "none"] });
        notify("这个席位的安排已经改变，请联系邀请人确认。", "danger");
        return;
      }
      void qc.invalidateQueries({ queryKey: ["ownerSeatIdentity", channelId] });
      notify("席位安排已改变，正在重新确认身份");
    },
    onRunFailed: () => { notify("推演失败，本次内容已回滚", "danger"); },
  });
  useEffect(() => {
    if (state === "reconnecting") {
      const timer = setTimeout(() => {
        shown.current = true;
        notify("连接中断，正在重连…", "warning", { key: "connection", duration: "sticky" });
      }, 1500);
      return () => { clearTimeout(timer); };
    }
    if (state === "open" && shown.current) {
      shown.current = false;
      notify("已重新连接", "success", { key: "connection", duration: 2000 });
    }
    if (state === "closed" && guest) notify("故事连接已停止。若席位或会话发生变化，请刷新并联系邀请人。", "danger", {
      key: "connection", duration: "sticky", action: { label: "刷新页面", onClick: () => { window.location.reload(); } },
    });
  }, [state, guest, notify]);
  useEffect(() => () => { shown.current = false; dismiss("connection"); }, [channelId, asSeat, dismiss]);
  return null;
}

function StoryFrame() {
  const { sidebarBody } = useShellSlots();
  const [indexSlot, setIndexSlot] = useState<HTMLDivElement | null>(null);
  return <StorySidebarSlotsContext value={indexSlot}>
    {sidebarBody ? createPortal(<StorySidebar indexRef={setIndexSlot} />, sidebarBody) : null}
    <Outlet />
  </StorySidebarSlotsContext>;
}

export function ChannelLayout() {
  return <ChannelScopeProvider><StoryFrame /></ChannelScopeProvider>;
}
