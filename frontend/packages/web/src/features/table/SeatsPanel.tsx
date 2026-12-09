import type { GameDetail, InviteOut, InviteStatus, SeatOccupant, SeatPublic } from "@fireside/api-client";
import { humanOccupantLabel, isString, type JsonObject, type JsonValue } from "@fireside/domain";
import {
  Banner,
  GM_OCCUPANT_OPTIONS,
  Icon,
  InviteLinkDialog,
  SEAT_OCCUPANT_OPTIONS,
  SeatCard,
  SeatsRosterLayout,
  Segmented,
  Tag,
} from "@fireside/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import { useGameInvites } from "../../entities/play";
import { useClient } from "../../shared/api/client";
import { qk } from "../../shared/api/qk";
import { useAction } from "../../shared/api/useAction";
import { errorText } from "../../shared/i18n/errors";
import { useNotify } from "../../shared/ui/notice";
import { SeatAvatar } from "./CastList";
import { GmPersonaSection } from "./GmPanel";
import { seatColorOf } from "./seatColor";

const INVITE_STORAGE_PREFIX = "fireside:seat-invite:";

function inviteStorageKey(gameId: string, seatId: string): string {
  return `${INVITE_STORAGE_PREFIX}${gameId}:${seatId}`;
}

function isJsonObject(value: JsonValue): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readStoredInvite(gameId: string, seatId: string): InviteOut | null {
  if (typeof window === "undefined") return null;

  try {
    const raw = window.localStorage.getItem(inviteStorageKey(gameId, seatId));

    if (!raw) return null;
    // SAFETY: localStorage stores JSON written by writeStoredInvite; fields are validated below.
    const parsed = JSON.parse(raw) as JsonValue;

    if (!isJsonObject(parsed)) return null;

    if (
      !isString(parsed.id)
      || !isString(parsed.game_id)
      || !isString(parsed.seat_id)
      || !isString(parsed.url)
      || !isString(parsed.expires_at)
    ) return null;

    return {
      id: parsed.id,
      game_id: parsed.game_id,
      seat_id: parsed.seat_id,
      url: parsed.url,
      expires_at: parsed.expires_at,
    };
  } catch {
    return null;
  }
}

function writeStoredInvite(gameId: string, seatId: string, invite: InviteOut): void {
  if (typeof window === "undefined") return;

  try {
    window.localStorage.setItem(inviteStorageKey(gameId, seatId), JSON.stringify(invite));
  } catch {
    // Ignore storage failures.
  }
}

function clearStoredInvite(gameId: string, seatId: string): void {
  if (typeof window === "undefined") return;

  try {
    window.localStorage.removeItem(inviteStorageKey(gameId, seatId));
  } catch {
    // Ignore storage failures.
  }
}

function inviteFullUrl(rawUrl: string): string {
  return new URL(new URL(rawUrl, window.location.origin).pathname, window.location.origin).href;
}

function isInviteLive(invite: InviteStatus): boolean {
  if (invite.claimed) return false;
  const expires = Date.parse(invite.expires_at);

  return Number.isNaN(expires) || expires > Date.now();
}

function formatExpiry(iso: string): string {
  const date = new Date(iso);

  if (Number.isNaN(date.getTime())) return iso;

  return `${String(date.getMonth() + 1)}月${String(date.getDate())}日 ${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

function currentOccupantValue(seat: SeatPublic, mine: boolean): SeatOccupant | "" {
  if (seat.occupant_kind === "ai") return "ai";

  if (mine) return "me";

  if (seat.waiting_for_player) return "open";

  return "";
}

function InvitePopupDialog({
  game,
  seat,
  existingInvite,
  invitesLoading,
  onClose,
}: {
  game: GameDetail;
  seat: SeatPublic;
  existingInvite?: InviteStatus;
  invitesLoading: boolean;
  onClose: () => void;
}) {
  const client = useClient();
  const notify = useNotify();

  const [inviteState, setInviteState] = useState<{ data: InviteOut; fromCache: boolean } | null>(() => {
    const stored = readStoredInvite(game.id, seat.id);

    if (!stored) return null;
    const expires = Date.parse(stored.expires_at);

    if (!Number.isNaN(expires) && expires <= Date.now()) return null;

    return { data: stored, fromCache: true };
  });

  const [copied, setCopied] = useState(false);
  const autoCreated = useRef(false);
  const claimed = seat.occupant_kind === "human" && !seat.waiting_for_player;

  useEffect(() => {
    if (!claimed) return;
    clearStoredInvite(game.id, seat.id);
    onClose();
  }, [claimed, game.id, onClose, seat.id]);

  const create = useAction(() => client.POST<InviteOut>(`/games/${game.id}/seats/${seat.id}/invites`, { body: {} }), {
    invalidate: [qk.gameInvites(game.id)],
    onSuccess: (out) => {
      writeStoredInvite(game.id, seat.id, out);
      setInviteState({ data: out, fromCache: false });
      setCopied(false);
    },
    onError: () => true,
  });

  const confirmedInvite = inviteState && (
    !inviteState.fromCache
    || existingInvite?.id === inviteState.data.id
  ) ? inviteState.data : null;

  const activeId = confirmedInvite?.id ?? existingInvite?.id ?? null;

  const revoke = useAction(
    (inviteId: string) => client.DELETE(`/invites/${inviteId}`),
    {
      invalidate: [qk.gameInvites(game.id)],
      successText: "已撤销邀请",
      onSuccess: () => {
        clearStoredInvite(game.id, seat.id);
        setInviteState(null);
        onClose();
      },
      onError: () => true,
    },
  );

  // Show the cached link directly when it still matches the live server invite; otherwise issue one automatically.
  useEffect(() => {
    if (invitesLoading || claimed || confirmedInvite || autoCreated.current) return;
    autoCreated.current = true;
    create.mutate();
  }, [claimed, confirmedInvite, create, invitesLoading]);

  const link = confirmedInvite ? inviteFullUrl(confirmedInvite.url) : "";
  const expiresAt = confirmedInvite?.expires_at ?? existingInvite?.expires_at ?? null;
  const error = create.error ?? revoke.error;

  const copyLink = () => {
    if (!link) return;
    void navigator.clipboard.writeText(link).then(() => {
      setCopied(true);
      notify("已复制邀请链接", "success");
    }).catch(() => undefined);
  };

  return (
    <InviteLinkDialog
      open
      seatName={seat.name}
      inviteUrl={link}
      copied={copied}
      expiryLabel={`一次性有效${expiresAt ? ` · 有效期至 ${formatExpiry(expiresAt)}` : ""}`}
      regenerating={create.isPending}
      revoking={revoke.isPending}
      canRevoke={Boolean(activeId)}
      error={error ? <Banner tone="danger">{errorText(error)}</Banner> : undefined}
      onCopy={copyLink}
      onRegenerate={() => { create.mutate(); }}
      onRevoke={activeId ? () => { revoke.mutate(activeId); } : undefined}
      onClose={onClose}
    />
  );
}

function SeatRow({
  game,
  seat,
  pendingInvite,
  onOpenInvite,
}: {
  game: GameDetail;
  seat: SeatPublic;
  pendingInvite?: InviteStatus;
  onOpenInvite: (seat: SeatPublic) => void;
}) {
  const client = useClient();
  const qc = useQueryClient();
  const notify = useNotify();
  const live = game.status === "active";
  const mine = seat.id === game.my_seat_id;
  const friendSeated = seat.occupant_kind === "human" && !mine && !seat.waiting_for_player;
  const color = seatColorOf(game.seats, seat.id);
  const current = currentOccupantValue(seat, mine);

  const assign = useAction(
    (occupant: SeatOccupant) => client.PUT<GameDetail>(`/games/${game.id}/seats/${seat.id}/occupant`, { body: { occupant } }),
    {
      onSuccess: (updated, occupant) => {
        qc.setQueryData(qk.game(game.id), updated);
        void qc.invalidateQueries({ queryKey: qk.gameInvites(game.id) });

        if (occupant === "open") {
          onOpenInvite(seat);
        } else {
          clearStoredInvite(game.id, seat.id);
          notify("已换人", "success");
        }
      },
      onError: () => true,
    },
  );

  const onChangeOccupant = (next: SeatOccupant) => {
    if (assign.isPending) return;

    if (next === "open" && current === "open") {
      onOpenInvite(seat);

      return;
    }

    if (next === current) return;
    assign.mutate(next);
  };

  const badge = mine ? (
    <Tag tone="you">你</Tag>
  ) : friendSeated ? (
    <Tag tone="outline">{humanOccupantLabel(seat.occupant_name, false)}</Tag>
  ) : pendingInvite ? (
    <span className="fs-seat-invite-badge" role="img" title="已发邀请" aria-label="已发邀请">
      <Icon name="link" size={12} />
    </span>
  ) : null;

  return (
    <SeatCard
      compact
      className="table-seat"
      seatColor={color}
      highlight={mine}
      avatar={<SeatAvatar seat={seat} images={game.images} color={color} />}
      name={seat.name}
      badge={badge}
      control={
        live ? (
          <Segmented<SeatOccupant>
            block
            className="fs-seat-seg"
            aria-label={`${seat.name}由谁来`}
            value={current}
            options={seat.role === "gm" ? GM_OCCUPANT_OPTIONS : SEAT_OCCUPANT_OPTIONS}
            onChange={onChangeOccupant}
          />
        ) : undefined
      }
      secondary={assign.error ? <Banner tone="danger">{errorText(assign.error)}</Banner> : undefined}
    />
  );
}

/**
 * Clean grouped seating roster where choosing "留给朋友" automatically opens the invite link popup.
 * An owner seated as a character has no GM desk, so the GM persona fixed at the opening shows here, below the GM seat.
 */
export function SeatsPanel({ game }: { game: GameDetail }) {
  const live = game.status === "active";
  const invites = useGameInvites(game.id, live);
  const [inviteSeatId, setInviteSeatId] = useState<string | null>(null);

  const activeInvitesBySeat = useMemo(() => {
    const map = new Map<string, InviteStatus>();

    for (const item of invites.data ?? []) {
      if (isInviteLive(item)) map.set(item.seat_id, item);
    }

    return map;
  }, [invites.data]);

  const gmSeat = game.seats.find((seat) => seat.role === "gm") ?? null;
  const playerSeats = game.seats.filter((seat) => seat.role === "player");
  const npcSeats = game.seats.filter((seat) => seat.role === "npc");

  const hasNoteworthyNpc = npcSeats.some((seat) =>
    seat.occupant_kind === "human" || seat.waiting_for_player || activeInvitesBySeat.has(seat.id),
  );

  const inviteSeat = inviteSeatId ? game.seats.find((seat) => seat.id === inviteSeatId) ?? null : null;
  const showsPersona = game.gm === null && game.gm_persona !== null;

  return (
    <SeatsRosterLayout
      gmRow={gmSeat ? (
        <SeatRow
          game={game}
          seat={gmSeat}
          pendingInvite={activeInvitesBySeat.get(gmSeat.id)}
          onOpenInvite={(target) => { setInviteSeatId(target.id); }}
        />
      ) : undefined}
      gmDetail={showsPersona ? <GmPersonaSection game={game} /> : undefined}
      playerCount={playerSeats.length}
      playerRows={playerSeats.map((seat) => (
        <SeatRow
          key={seat.id}
          game={game}
          seat={seat}
          pendingInvite={activeInvitesBySeat.get(seat.id)}
          onOpenInvite={(target) => { setInviteSeatId(target.id); }}
        />
      ))}
      npcCount={npcSeats.length}
      npcRows={npcSeats.map((seat) => (
        <SeatRow
          key={seat.id}
          game={game}
          seat={seat}
          pendingInvite={activeInvitesBySeat.get(seat.id)}
          onOpenInvite={(target) => { setInviteSeatId(target.id); }}
        />
      ))}
      npcDefaultOpen={hasNoteworthyNpc}
    >
      {inviteSeat ? (
        <InvitePopupDialog
          key={`${game.id}:${inviteSeat.id}`}
          game={game}
          seat={inviteSeat}
          existingInvite={activeInvitesBySeat.get(inviteSeat.id)}
          invitesLoading={invites.isPending}
          onClose={() => { setInviteSeatId(null); }}
        />
      ) : null}
    </SeatsRosterLayout>
  );
}
