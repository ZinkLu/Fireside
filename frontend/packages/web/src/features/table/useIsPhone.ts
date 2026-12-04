import { TABLE_BREAKPOINTS } from "@fireside/ui";
import { useMediaQuery } from "../../shared/ui/useMediaQuery";

/** The mobile table applies below 720px. */
export function useIsPhone() {
  return useMediaQuery(TABLE_BREAKPOINTS.phone);
}
