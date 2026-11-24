import type { ClaimOut } from "@fireside/api-client";
import { isApiError } from "@fireside/api-client";
import { Banner, Button, Field, MotionCard, MotionReveal, SurfaceTray, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { useClient, saveGuestSession } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { Icon } from "../shared/ui/Icon";
import "../shared/play.css";

/** An invited guest can choose a name and take a seat without registering. */
export function JoinPage() {
  const { token = "" } = useParams();
  const client = useClient();
  const nav = useNavigate();
  const [name, setName] = useState("");
  const claim = useAction(() => client.POST<ClaimOut>(`/invites/${token}/claim`, { body: { display_name: name.trim() } }), {
    onSuccess: (claimed) => {
      saveGuestSession({ token: claimed.token, principalId: claimed.principal.id, gameId: claimed.game_id, seatId: claimed.seat_id, displayName: name.trim() });
      void nav(`/play/${claimed.game_id}`, { replace: true });
    },
    onError: () => true,
  });
  const invalid = isApiError(claim.error) && claim.error.code === "E_NOT_FOUND";
  return <main className="join-page"><MotionReveal variant="dramatic" className="join-shell"><SurfaceTray><MotionCard interactive={false} className="join-card-surface"><form className="join-card" onSubmit={(event) => { event.preventDefault(); if (name.trim()) claim.mutate(); }}>
    <span className="brand-mark" aria-hidden="true"><Icon name="flame" size={28} /></span>
    <h1>入座</h1>
    <Field label="你的名字"><TextInput autoFocus value={name} onChange={setName} maxLength={60} placeholder="你的名字" disabled={claim.isPending} /></Field>
    {claim.error ? <Banner tone="danger">{invalid ? "这个邀请已经失效了，请向发给你的人要一个新的。" : errorText(claim.error)}</Banner> : null}
    <Button variant="primary" type="submit" disabled={!name.trim()} loading={claim.isPending}>坐下</Button>
  </form></MotionCard></SurfaceTray></MotionReveal></main>;
}
