import type { GameDetail, ImageView, SeatPublic } from "@fireside/api-client";
import { seatInitial, seatRoleLabels } from "@fireside/domain";
import { Avatar, Tag } from "@fireside/ui";
import { faceImageUrl, tableImageOf } from "../../shared/api/mediaImage";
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

/** Show the viewer, human controller or vacancy next to the seat name. */
function OccupantTag({ seat, mine }: { seat: SeatPublic; mine: boolean }) {
  if (mine) return <Tag tone="you">你</Tag>;

  if (seat.waiting_for_player) return <Tag tone="outline">空位</Tag>;

  if (seat.occupant_kind === "ai") return null;

  return <Tag tone="outline">{seat.occupant_name || "朋友"}</Tag>;
}

/** Show the visible cast and whose turn it is directly on the sidebar surface. */
export function CastList({ game, thinking }: { game: GameDetail; thinking: string | null }) {
  const seats = game.seats.filter((seat) => seat.on_scene || seat.role === "gm" || game.gm);

  return (
    <ul className="fs-cast" aria-label="在场人物">
      {seats.map((seat) => {
        const mine = seat.id === game.my_seat_id;
        const turn = game.status === "active" && game.pending_speakers.includes(seat.id);
        const away = !seat.on_scene && seat.role !== "gm";
        const state = turn ? (mine ? "轮到你" : "轮到发言") : seat.id === thinking ? null : away ? "不在场" : "";

        return (
          <li key={seat.id} className={`fs-cast__row${turn && mine ? " is-turn" : ""}${away ? " is-away" : ""}`}>
            <SeatAvatar seat={seat} images={game.images} color={seatColorOf(game.seats, seat.id)} turn={turn && mine} up={turn && !mine} away={away} />
            <div style={{ minWidth: 0 }}>
              <div className="fs-cast__name">
                <span>{seat.name}</span>
                <OccupantTag seat={seat} mine={mine} />
              </div>
              <span className="fs-cast__meta">{seat.role === "gm" ? "讲述与裁定" : seatRoleLabels[seat.role]}</span>
            </div>
            <span className={`fs-cast__state${turn ? mine ? " is-turn" : " is-up" : ""}`}>
              {state ?? <span className="fs-thinking">正在想<span className="fs-thinking__dots" aria-hidden="true"><i /><i /><i /></span></span>}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
