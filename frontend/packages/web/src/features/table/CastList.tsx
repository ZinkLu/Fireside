import type { GameDetail, SeatPublic } from "@fireside/api-client";
import { seatInitial, seatRoleLabels } from "@fireside/domain";
import { Avatar, Tag } from "@fireside/ui";
import { useMediaUrl } from "../../shared/api/useMediaUrl";
import { seatColorOf } from "./seatColor";

interface AvatarSeat { name: string; avatar_ref: string | null; role: SeatPublic["role"] }

/** Resolve the character portrait media URL and render the shared @fireside/ui Avatar. */
export function SeatAvatar({ seat, color, size = "md", shape = "rounded", turn, up, away }: {
  seat: AvatarSeat;
  color?: string;
  size?: "xs" | "sm" | "md" | "lg" | "xl";
  shape?: "rounded" | "circle";
  turn?: boolean;
  up?: boolean;
  away?: boolean;
}) {
  const { url } = useMediaUrl(seat.avatar_ref ? `/media/${seat.avatar_ref}/content` : null, true, { variant: "thumb" });

  return (
    <Avatar
      name={seat.name}
      src={url}
      initial={seatInitial(seat.name)}
      size={size}
      shape={shape}
      tone={seat.role === "gm" ? "gm" : "seat"}
      seatColor={color}
      turn={turn}
      up={up}
      away={away}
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
  const seats = game.seats.filter((seat) => seat.scene_group !== null || seat.role === "gm" || game.gm);

  return (
    <ul className="fs-cast" aria-label="在场人物">
      {seats.map((seat) => {
        const mine = seat.id === game.my_seat_id;
        const turn = game.status === "active" && game.pending_speakers.includes(seat.id);
        const away = !seat.scene_group && seat.role !== "gm";
        const state = turn ? (mine ? "轮到你" : "轮到发言") : seat.id === thinking ? null : away ? "不在场" : "";

        return (
          <li key={seat.id} className={`fs-cast__row${turn && mine ? " is-turn" : ""}${away ? " is-away" : ""}`}>
            <SeatAvatar seat={seat} color={seatColorOf(game.seats, seat.id)} turn={turn && mine} up={turn && !mine} away={away} />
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
