import type { SeatPublic } from "@fireside/api-client";

/** Assign player colors by seat order. The GM uses its own styling. */
export function seatColorOf(seats: readonly Pick<SeatPublic, "id" | "role">[], seatId: string | null | undefined): string | undefined {
  const index = seats.filter((seat) => seat.role !== "gm").findIndex((seat) => seat.id === seatId);

  return index >= 0 ? `var(--seat-${String(index + 1)})` : undefined;
}
