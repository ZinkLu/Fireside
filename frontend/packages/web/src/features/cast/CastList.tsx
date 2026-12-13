import type { GameDetail, ImageView, SeatPublic } from "@fireside/api-client";
import { humanOccupantLabel, seatInitial } from "@fireside/domain";
import { Avatar, Icon, Tag } from "@fireside/ui";
import { CastMemberList, type CastMemberItem } from "@fireside/play-ui";
import { faceImageUrl, tableImageOf } from "@/entities/media";
import { seatColorOf } from "./seatColor";

interface AvatarSeat { name: string; entity_id?: string | null; role: SeatPublic["role"] }

/**
 * Render the shared @fireside/ui Avatar with the character portrait's face rendition via native <img>.
 * Falls back cleanly to an initial-letter avatar when the document has no projected image.
 */
export function SeatAvatar({ seat, image, images, color, size = "md", circle, turn, up, away, loading, className }: {
  seat: AvatarSeat;
  image?: ImageView | null;
  images?: Readonly<Record<string, ImageView>>;
  color?: string;
  size?: "xs" | "sm" | "md" | "lg" | "xl";
  circle?: boolean;
  turn?: boolean;
  up?: boolean;
  away?: boolean;
  loading?: "eager" | "lazy";
  className?: string;
}) {
  const resolved = image ?? tableImageOf(images, seat.entity_id);

  return (
    <Avatar
      name={seat.name}
      src={resolved ? faceImageUrl(resolved) : null}
      initial={seatInitial(seat.name)}
      size={size}
      circle={circle}
      tone={seat.role === "gm" ? "gm" : "seat"}
      seatColor={color}
      turn={turn}
      up={up}
      away={away}
      loading={loading}
      className={className}
    />
  );
}

/** Show the viewer, human controller or vacancy icon next to the seat name. */
function OccupantTag({ seat, mine, isGuest }: { seat: SeatPublic; mine: boolean; isGuest: boolean }) {
  if (mine) return <Tag tone="you">你</Tag>;

  if (seat.waiting_for_player) {
    return (
      <span className="fs-cast__open" role="img" title="空位" aria-label="空位">
        <Icon name="link" size={11} />
      </span>
    );
  }

  if (seat.occupant_kind === "ai") return null;

  return <Tag tone="outline">{humanOccupantLabel(seat.occupant_name, isGuest)}</Tag>;
}

/** Show the visible cast as a compact icon-driven status roster. */
export function CastList({ game, thinking, isGuest = false }: { game: GameDetail; thinking: string | null; isGuest?: boolean }) {
  const seats = game.seats.filter((seat) => seat.on_scene || seat.role === "gm" || game.gm);

  const items: CastMemberItem[] = seats.map((seat) => {
    const mine = seat.id === game.my_seat_id;
    const turn = game.status === "active" && game.pending_speakers.includes(seat.id);
    const away = !seat.on_scene && seat.role !== "gm";

    return {
      id: seat.id,
      name: seat.name,
      avatar: (
        <SeatAvatar
          seat={seat}
          images={game.images}
          color={seatColorOf(game.seats, seat.id)}
          away={away}
        />
      ),
      badge: <OccupantTag seat={seat} mine={mine} isGuest={isGuest} />,
      turn,
      mine,
      away,
      thinking: seat.id === thinking,
      gm: seat.role === "gm",
    };
  });

  return <CastMemberList items={items} />;
}
