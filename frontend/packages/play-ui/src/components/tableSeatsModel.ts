/** Shared Story Table seating occupant options for GM and character seats. */

export type TableSeatOccupant = "ai" | "me" | "open";

export interface TableSeatOccupantOption {
  value: TableSeatOccupant;
  label: string;
  you?: boolean;
}

export const GM_OCCUPANT_OPTIONS: TableSeatOccupantOption[] = [
  { value: "ai", label: "AI 主持" },
  { value: "me", label: "由我担任", you: true },
];

export const SEAT_OCCUPANT_OPTIONS: TableSeatOccupantOption[] = [
  { value: "ai", label: "AI" },
  { value: "me", label: "由我扮演", you: true },
  { value: "open", label: "留给朋友" },
];
