import type { GameDetail, SeatPublic } from "@fireside/api-client";
import { seatInitial, seatRoleLabels } from "@fireside/domain";
import { SurfaceTray, Tag } from "@fireside/ui";
import type { CSSProperties } from "react";
import { useMediaUrl } from "../../shared/api/useMediaUrl";
import { seatColorOf } from "./seatColor";

interface AvatarSeat { name: string; avatar_ref: string | null; role: SeatPublic["role"] }

/** Use the portrait when available and fall back to a seat initial. */
export function SeatAvatar({ seat, color, size, turn, up, away }: {
  /** Highlight the current player's turn and mark other active seats separately. */
  seat: AvatarSeat; color?: string; size?: "xs" | "sm" | "md" | "lg" | "xl" | "fill"; turn?: boolean; up?: boolean; away?: boolean;
}) {
  const { url } = useMediaUrl(seat.avatar_ref ? `/media/${seat.avatar_ref}/content` : null, true, { variant: "thumb" });
  const classes = ["fs-avatar", size ? `fs-avatar--${size}` : undefined, seat.role === "gm" ? "fs-avatar--gm" : undefined, turn ? "is-turn" : up ? "is-up" : undefined, away ? "is-away" : undefined].filter(Boolean).join(" ");
  return <span className={classes} style={color ? { "--seat": color } as CSSProperties : undefined} role="img" aria-label={seat.name}>
    {seat.role === "gm" ? "GM" : url ? <img src={url} alt="" /> : <span className="fs-avatar__char" aria-hidden="true">{seatInitial(seat.name)}</span>}
  </span>;
}

/** Show the viewer, human controller or vacancy next to the seat name. */
function OccupantTag({ seat, mine }: { seat: SeatPublic; mine: boolean }) {
  if (mine) return <Tag tone="you">你</Tag>;
  if (seat.waiting_for_player) return <Tag tone="outline">空位</Tag>;
  if (seat.occupant_kind === "ai") return null;
  return <Tag tone="outline">{seat.occupant_name || "朋友"}</Tag>;
}

/** Show the visible cast and whose turn it is. The GM can inspect off-scene seats. */
export function CastList({ game, thinking }: { game: GameDetail; thinking: string | null }) {
  const seats = game.seats.filter((seat) => seat.scene_group !== null || seat.role === "gm" || game.gm);
  return <SurfaceTray density="compact"><ul className="fs-cast" aria-label="在场人物">{seats.map((seat) => {
    const mine = seat.id === game.my_seat_id;
    const turn = game.status === "active" && game.pending_speakers.includes(seat.id);
    const away = !seat.scene_group && seat.role !== "gm";
    const state = turn ? (mine ? "轮到你" : "轮到发言") : seat.id === thinking ? null : away ? "不在场" : "";
    return <li key={seat.id} className={`fs-cast__row${turn && mine ? " is-turn" : ""}`}>
      <SeatAvatar seat={seat} color={seatColorOf(game.seats, seat.id)} turn={turn && mine} up={turn && !mine} away={away} />
      <div>
        <div className="fs-cast__name"><span>{seat.name}</span><OccupantTag seat={seat} mine={mine} /></div>
        <span className="fs-cast__meta">{seat.role === "gm" ? "讲述与裁定" : seatRoleLabels[seat.role]}</span>
      </div>
      <span className={`fs-cast__state${turn ? mine ? " is-turn" : " is-up" : ""}`}>{state ?? <span className="fs-thinking">正在想<span className="fs-thinking__dots" aria-hidden="true"><i /><i /><i /></span></span>}</span>
    </li>;
  })}</ul></SurfaceTray>;
}
