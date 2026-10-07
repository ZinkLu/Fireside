import type { Seat } from "@fireside/api-client";
export function ownsRestoredSeat(seats: readonly Seat[], seatId: string, principalId: string) {
  const seat = seats.find((item) => item.id === seatId);
  return seat?.occupant.kind === "human" && seat.occupant.principal_id === principalId;
}
