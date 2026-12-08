/** Shared Story Table seating roster layout and friend-invite link popup dialog. */
import type { ReactNode } from "react";
import { Button } from "./Button";
import { Collapsible } from "./Collapsible";
import { Dialog } from "./Dialog";
import { Icon } from "./Icon";
import { PanelSection } from "./PanelSection";
import { SeatList } from "./SeatCard";
import { TextInput } from "./TextInput";

export interface SeatsRosterLayoutProps {
  gmRow?: ReactNode;
  /** Optional section right below the host seat, such as how the GM speaks. */
  gmDetail?: ReactNode;
  playerCount: number;
  playerRows?: ReactNode;
  npcCount: number;
  npcRows?: ReactNode;
  npcDefaultOpen?: boolean;
  children?: ReactNode;
}

/** Grouped seating dialog layout separating the host seat, player seats, and collapsible NPC seats. */
export function SeatsRosterLayout({
  gmRow,
  gmDetail,
  playerCount,
  playerRows,
  npcCount,
  npcRows,
  npcDefaultOpen = false,
  children,
}: SeatsRosterLayoutProps) {
  return (
    <div className="fs-seats-panel">
      {gmRow ? (
        <PanelSection title="主持">
          <SeatList aria-label="主持座位" className="fs-seats-group">
            {gmRow}
          </SeatList>
        </PanelSection>
      ) : null}

      {gmDetail}

      {playerCount > 0 ? (
        <PanelSection title="玩家" meta={playerCount}>
          <SeatList aria-label="座位列表" className="fs-seats-group">
            {playerRows}
          </SeatList>
        </PanelSection>
      ) : null}

      {npcCount > 0 ? (
        <Collapsible summary={`其他 NPC（${String(npcCount)}）`} defaultOpen={npcDefaultOpen}>
          <div className="fs-seats-panel__npcs">
            <SeatList aria-label="其他 NPC 座位" className="fs-seats-group">
              {npcRows}
            </SeatList>
          </div>
        </Collapsible>
      ) : null}

      {children}
    </div>
  );
}

export interface InviteLinkDialogProps {
  open: boolean;
  seatName: string;
  inviteUrl: string;
  loadingText?: string;
  copied: boolean;
  expiryLabel: string;
  regenerating?: boolean;
  revoking?: boolean;
  canRevoke?: boolean;
  error?: ReactNode;
  onCopy: () => void;
  onRegenerate: () => void;
  onRevoke?: () => void;
  onClose: () => void;
}

/** Modal dialog presenting a one-time friend seat invite link with copy, regenerate, and revoke actions. */
export function InviteLinkDialog({
  open,
  seatName,
  inviteUrl,
  loadingText = "正在获取邀请链接…",
  copied,
  expiryLabel,
  regenerating = false,
  revoking = false,
  canRevoke = true,
  error,
  onCopy,
  onRegenerate,
  onRevoke,
  onClose,
}: InviteLinkDialogProps) {
  return (
    <Dialog open={open} onClose={onClose} title={`邀请朋友 · ${seatName}`}>
      <div className="fs-invite-popup">
        {inviteUrl ? (
          <>
            <div className="fs-invite-popup__row">
              <TextInput aria-label="邀请链接" value={inviteUrl} readOnly onChange={() => undefined} />
              <Button variant="primary" onClick={onCopy}>
                <Icon name={copied ? "check" : "copy"} size={14} />
                <span>{copied ? "已复制" : "复制链接"}</span>
              </Button>
            </div>
            <div className="fs-invite-popup__meta">
              <span>{expiryLabel}</span>
              <span className="fs-invite-popup__links">
                <Button
                  size="sm"
                  variant="ghost"
                  className="fs-invite-popup__text-btn"
                  loading={regenerating}
                  onClick={onRegenerate}
                >
                  重新生成
                </Button>
                {canRevoke && onRevoke ? (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="fs-invite-popup__text-btn"
                    loading={revoking}
                    onClick={onRevoke}
                  >
                    撤销
                  </Button>
                ) : null}
              </span>
            </div>
          </>
        ) : (
          <p className="fs-invite-popup__lead">{loadingText}</p>
        )}
        {error}
      </div>
    </Dialog>
  );
}
