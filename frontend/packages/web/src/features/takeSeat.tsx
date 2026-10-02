// 换席位占据者（独立于视图切换）。
import type { Occupant } from "@fireside/api-client";
import { useClient } from "../shared/api/client";
import { useAction } from "../shared/api/useAction";

export function useSetOccupant(channelId: string) {
  const c = useClient();
  return useAction((v: { seatId: string; occupant: Occupant }) => c.PATCH(`/seats/${v.seatId}`, { body: { occupant: v.occupant } }), {
    invalidate: [["seats", channelId]],
  });
}
