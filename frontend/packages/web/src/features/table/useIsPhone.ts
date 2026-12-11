import { TABLE_BREAKPOINTS, useMediaQuery } from "@fireside/ui";

/** The mobile table applies below 720px. */
export function useIsPhone() {
  return useMediaQuery(TABLE_BREAKPOINTS.phone);
}
