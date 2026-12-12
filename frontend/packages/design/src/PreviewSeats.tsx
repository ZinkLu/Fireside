import {
  Avatar,
  Dialog,
  Icon,
  Segmented,
  Tag,
} from "@fireside/ui";
import {
  GM_OCCUPANT_OPTIONS,
  InviteLinkDialog,
  SEAT_OCCUPANT_OPTIONS,
  SeatCard,
  SeatsRosterLayout,
  type TableSeatOccupant,
} from "@fireside/play-ui";
import {
  MOCK_SEATS,
} from "./tablePreviewData";
import type { TablePreviewState } from "./useTablePreview";

export function PreviewSeats({
  seatsOpen, setSeatsOpen, seatModes, setSeatModes, previewInviteSeatId,
  setPreviewInviteSeatId, previewInvites, setPreviewInvites, inviteCopied, setInviteCopied,
  flashToast, handleRoleChange,
}: TablePreviewState["seats"]) {
  const gmSeat = MOCK_SEATS.find((seat) => seat.role === "gm");
  const playerSeats = MOCK_SEATS.filter((seat) => seat.role === "player");
  const npcSeats = MOCK_SEATS.filter((seat) => seat.role === "npc");

  const renderPreviewSeatRow = (seat: (typeof MOCK_SEATS)[number]) => {
    const mode = seatModes[seat.id] ?? "ai";
    const mine = mode === "me";
    const hasInvite = Boolean(previewInvites[seat.id]);

    const openInvite = () => {
      if (!previewInvites[seat.id]) {
        setPreviewInvites((prev) => ({
          ...prev,
          [seat.id]: `https://fireside.local/join/inv_${seat.id}_${String(Date.now()).slice(-4)}`,
        }));
      }

      setInviteCopied(false);
      setPreviewInviteSeatId(seat.id);
    };

    const assignSeat = (next: TableSeatOccupant) => {
      if (next === "open" && mode === "open") {
        openInvite();

        return;
      }

      setSeatModes((prev) => {
        const updated = { ...prev };

        if (next === "me") {
          for (const key of Object.keys(updated)) {
            if (updated[key] === "me") updated[key] = "ai";
          }
        }

        updated[seat.id] = next;

        return updated;
      });

      if (next === "open") {
        openInvite();
      } else if (next === "me") {
        if (seat.role === "gm") handleRoleChange("gm");
        else handleRoleChange("player");
      } else if (mine) {
        handleRoleChange("spectator");
      }
    };

    return (
      <SeatCard
        key={seat.id}
        compact
        className="table-seat"
        seatColor={seat.seatColor}
        highlight={mine}
        avatar={<Avatar name={seat.name} initial={seat.initial} tone={seat.role === "gm" ? "gm" : "seat"} seatColor={seat.seatColor} />}
        name={seat.name}
        badge={mine ? <Tag tone="you">你</Tag> : hasInvite ? (
          <span className="fs-seat-invite-badge" role="img" title="已发邀请" aria-label="已发邀请">
            <Icon name="link" size={12} />
          </span>
        ) : null}
        control={(
          <Segmented<TableSeatOccupant>
            block
            className="fs-seat-seg"
            aria-label={`${seat.name}由谁来`}
            value={mode}
            options={seat.role === "gm" ? GM_OCCUPANT_OPTIONS : SEAT_OCCUPANT_OPTIONS}
            onChange={assignSeat}
          />
        )}
      />
    );
  };

  const inviteSeat = previewInviteSeatId ? MOCK_SEATS.find((seat) => seat.id === previewInviteSeatId) ?? null : null;

  return (<>
        {seatsOpen ? (
          <Dialog open title="座位与邀请" onClose={() => { setSeatsOpen(false); setPreviewInviteSeatId(null); }} wide>
            <SeatsRosterLayout
              gmRow={gmSeat ? renderPreviewSeatRow(gmSeat) : undefined}
              playerCount={playerSeats.length}
              playerRows={playerSeats.map(renderPreviewSeatRow)}
              npcCount={npcSeats.length}
              npcRows={npcSeats.map(renderPreviewSeatRow)}
            />
          </Dialog>
        ) : null}

        {inviteSeat ? (
          <InviteLinkDialog
            open
            seatName={inviteSeat.name}
            inviteUrl={previewInvites[inviteSeat.id] ?? `https://fireside.local/join/inv_${inviteSeat.id}`}
            copied={inviteCopied}
            expiryLabel="一次性有效 · 有效期 7 天"
            onCopy={() => {
              setInviteCopied(true);
              flashToast("已复制邀请链接");
            }}
            onRegenerate={() => {
              setPreviewInvites((prev) => ({
                ...prev,
                [inviteSeat.id]: `https://fireside.local/join/inv_${inviteSeat.id}_${String(Date.now()).slice(-4)}`,
              }));
              setInviteCopied(false);
              flashToast("已重新生成邀请链接");
            }}
            onRevoke={() => {
              setPreviewInvites((prev) => Object.fromEntries(
                Object.entries(prev).filter(([key]) => key !== inviteSeat.id),
              ));
              setPreviewInviteSeatId(null);
              flashToast("已撤销邀请");
            }}
            onClose={() => { setPreviewInviteSeatId(null); }}
          />
        ) : null}

  </>);
}
