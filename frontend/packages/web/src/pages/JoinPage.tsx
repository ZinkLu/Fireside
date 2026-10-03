import type { Principal } from "@fireside/api-client";
import { isApiError } from "@fireside/api-client";
import { Button, Field, TextInput } from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Navigate, useNavigate, useParams } from "react-router";
import { authorClient, ensureGuestStorage, readGuestSession, saveGuestSession, useGuestSession, type GuestIdentity } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import "../widgets/stage/creative.css";

interface ClaimedInvite {
  token: string;
  principal: Principal;
  session: { bound_seat_id: string | null; expires_at: string };
}

/** A one-use invitation is only consumed by an explicit, named join action. */
export function JoinPage() {
  const { token = "" } = useParams();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const guest = useGuestSession();
  const [name, setName] = useState("");
  const join = useAction(async () => {
    ensureGuestStorage();
    if (!readGuestSession()) {
      const claimed = await authorClient.POST<ClaimedInvite>(`/invites/${encodeURIComponent(token)}/claim`, { body: { display_name: name.trim() } });
      if (!claimed.session.bound_seat_id || !claimed.token || claimed.principal.kind !== "guest") throw new Error("邀请已接受，但服务没有返回可用的角色席位。请联系邀请人。");
      await qc.cancelQueries();
      saveGuestSession({ token: claimed.token, principalId: claimed.principal.id, seatId: claimed.session.bound_seat_id, channelId: null, entityId: null, displayName: claimed.principal.display_name, expiresAt: claimed.session.expires_at });
      qc.clear();
    }
    const identity = await authorClient.GET<GuestIdentity>("/me");
    const session = readGuestSession();
    if (!session || !identity.is_guest || !identity.channel_id || identity.seat_id !== session.seatId) throw new Error("还没能定位你的故事席位，请重试或联系邀请人。");
    saveGuestSession({ ...session, channelId: identity.channel_id, entityId: identity.entity_id, displayName: identity.principal.display_name });
    qc.setQueryData(["guestIdentity", session.principalId], identity);
    return identity.channel_id;
  }, { onSuccess: (channelId) => { void navigate(`/theatre/${channelId}`, { replace: true }); } });

  if (guest?.channelId) return <Navigate replace to={`/theatre/${guest.channelId}`} />;
  const message = join.error ? isApiError(join.error) && join.error.code === "E_NOT_FOUND" ? "这个邀请已过期、已被使用或已撤回。请邀请人重新发一份。" : join.error instanceof Error && !isApiError(join.error) ? join.error.message : errorText(join.error) : null;
  return <main className="creative-page theatre-page">
    <header className="page-header"><div><h1>接受邀请</h1><p className="page-description">加入指定角色席位，以该角色的视角参与剧本。</p></div></header>
    <section className="panel"><div className="section-heading"><div><h2>{guest ? "邀请已接受" : "填写昵称"}</h2></div></div>
      <form onSubmit={(event) => { event.preventDefault(); if (guest || name.trim()) join.mutate(); }}>
        {guest ? <p>昵称：{guest.displayName}。访客身份保存在当前标签页，刷新后可继续使用。</p> : <Field label="你的昵称" hint="最多 40 个字，可以和角色名字不同。"><TextInput value={name} onChange={setName} autoComplete="nickname" maxLength={40} autoFocus placeholder="输入昵称" required /></Field>}
        {message ? <p role="alert">{message}</p> : null}
        <Button type="submit" className="button-primary" loading={join.isPending} disabled={!guest && (!name.trim() || !token)}>{guest ? "进入剧场" : "接受邀请并进入剧场"}</Button>
      </form>
      <p className="muted">入场后，你只会使用受邀的角色席位。这个标签页中的访客身份，不会影响其他标签页里的作者身份。</p>
    </section>
  </main>;
}
