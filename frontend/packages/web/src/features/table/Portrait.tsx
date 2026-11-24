import type { SeatPublic } from "@fireside/api-client";
import { seatInitial } from "@fireside/domain";
import { useState } from "react";
import { useMediaUrl } from "../../shared/api/useMediaUrl";

export function Portrait({ seat }: { seat: SeatPublic }) {
  const { url } = useMediaUrl(seat.avatar_ref ? "/media/" + encodeURIComponent(seat.avatar_ref) + "/content" : null, true, { variant: "medium" });
  const [failed, setFailed] = useState<string>();
  return url && url !== failed
    ? <img className="fs-performance__portrait fs-motion-dramatic" src={url} alt={`${seat.name}的立绘`} onError={() => { setFailed(url); }} />
    : <span className="fs-performance__initial fs-motion-settle" aria-hidden="true">{seatInitial(seat.name)}</span>;
}
