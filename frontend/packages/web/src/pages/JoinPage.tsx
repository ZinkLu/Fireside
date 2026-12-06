import type { ApiError, ClaimOut } from "@fireside/api-client";
import { isApiError } from "@fireside/api-client";
import { seatInitial } from "@fireside/domain";
import { Avatar, Banner, Button, Field, Icon, MotionCard, MotionReveal, SurfaceTray, Tag, TextInput } from "@fireside/ui";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { useInvitePreview } from "../entities/play";
import { saveGuestSession, useClient } from "../shared/api/client";
import { faceImageUrl } from "../shared/api/mediaImage";
import { useAction } from "../shared/api/useAction";
import { errorText } from "../shared/i18n/errors";
import { useLaunchTransition } from "../shared/ui/launchTransition";
import { claimErrorMessage, resolveJoinPreview, type JoinRequestError, type JoinValidView } from "../entities/invitePreview";
import "../shared/play.css";

function apiErrorToJoinError(error: ApiError): JoinRequestError {
  return { status: error.status, code: error.code, message: errorText(error) };
}

function InvitePreviewCard({ view }: { view: JoinValidView }) {
  const heading = view.gameTitle || view.moduleTitle || "加入对局";
  const showModuleSubtitle = Boolean(view.moduleTitle && view.moduleTitle !== heading);
  const seatLabel = view.seatName || "受邀角色";

  return (
    <section className="join-preview" aria-label="对局邀请预览">
      <div className="join-preview__header">
        <span className="join-preview__kicker">加入对局</span>
        <h1>{heading}</h1>
        {showModuleSubtitle ? <p className="join-preview__module">模组 · {view.moduleTitle}</p> : null}
        <div className="join-preview__meta">
          <Tag tone="accent">{view.hostingLabel}</Tag>
          <Tag tone="outline">{view.seatedLabel}</Tag>
        </div>
      </div>
      <SurfaceTray className="join-preview-seat">
        <Avatar
          name={seatLabel}
          src={view.seatPortrait ? faceImageUrl(view.seatPortrait) : null}
          initial={seatInitial(seatLabel)}
          size="lg"
          tone={seatLabel === "GM" ? "gm" : "seat"}
        />
        <div className="join-preview-seat__body">
          <span className="join-preview-seat__label">受邀座位</span>
          <strong className="join-preview-seat__name">{seatLabel}</strong>
          {view.seatSummary ? <p className="join-preview-seat__summary">{view.seatSummary}</p> : null}
        </div>
      </SurfaceTray>
    </section>
  );
}

/** An invited guest previews public game and seat details before choosing a name to join. */
export function JoinPage() {
  const { token = "" } = useParams();
  const client = useClient();
  const nav = useNavigate();
  const launchTransition = useLaunchTransition();
  const [name, setName] = useState("");
  const preview = useInvitePreview(token);

  const claim = useAction(
    () => client.POST<ClaimOut>(`/invites/${encodeURIComponent(token)}/claim`, { body: { display_name: name.trim() } }),
    {
      onSuccess: (claimed) => {
        saveGuestSession({
          token: claimed.token,
          principalId: claimed.principal.id,
          gameId: claimed.game_id,
          seatId: claimed.seat_id,
          displayName: name.trim(),
        });
        launchTransition.complete(() => { void nav(`/play/${claimed.game_id}`, { replace: true }); });
      },
      onError: (cause) => {
        launchTransition.cancel();

        if (isApiError(cause) && (cause.code === "E_NOT_FOUND" || cause.code === "E_SEAT_IN_USE")) {
          void preview.refetch();
        }

        return true;
      },
    },
  );

  const previewError = preview.error
    ? (isApiError(preview.error) ? apiErrorToJoinError(preview.error) : { message: errorText(preview.error) })
    : null;

  const view = resolveJoinPreview(token, {
    isPending: preview.isPending,
    data: preview.data,
    error: previewError,
  });

  const claimError = claim.error
    ? (isApiError(claim.error) ? apiErrorToJoinError(claim.error) : { message: errorText(claim.error) })
    : null;

  return (
    <main className="join-page">
      <MotionReveal variant="dramatic" className="join-shell">
        <MotionCard interactive={false} className="join-card-surface">
          {view.kind === "loading" ? (
            <div className="join-card join-loading" role="status" aria-busy="true">
              <span className="brand-mark" aria-hidden="true"><Icon name="flame" size={28} /></span>
              <h1>加入对局</h1>
              <div className="loading-line" />
              <div className="loading-line" />
              <p>正在读取邀请信息…</p>
            </div>
          ) : view.kind === "valid" ? (
            <div className="join-card">
              <span className="brand-mark" aria-hidden="true"><Icon name="flame" size={28} /></span>
              <InvitePreviewCard view={view} />
              <form className="join-form" onSubmit={(event) => {
                event.preventDefault();

                if (name.trim()) {
                  launchTransition.begin();
                  claim.mutate();
                }
              }}>
                <Field label="你的名字">
                  <TextInput autoFocus value={name} onChange={setName} maxLength={60} placeholder="输入你的称呼" disabled={claim.isPending} />
                </Field>
                {claimError ? <Banner tone="danger">{claimErrorMessage(claimError)}</Banner> : null}
                <Button variant="primary" size="lg" type="submit" disabled={!name.trim()} loading={claim.isPending}>加入对局</Button>
              </form>
            </div>
          ) : (
            <div className="join-card join-terminal" role={view.tone === "danger" ? "alert" : "status"}>
              <span className="brand-mark" aria-hidden="true"><Icon name="flame" size={28} /></span>
              <h1>{view.title}</h1>
              <Banner tone={view.tone}>{view.message}</Banner>
              {view.retryable ? (
                <Button variant="primary" size="lg" type="button" onClick={() => { void preview.refetch(); }}>
                  重新加载
                </Button>
              ) : null}
            </div>
          )}
        </MotionCard>
      </MotionReveal>
    </main>
  );
}
