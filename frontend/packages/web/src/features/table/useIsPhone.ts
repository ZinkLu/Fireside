import { useMediaQuery } from "../../shared/ui/useMediaQuery";

/** The mobile table applies below 720px. */
export function useIsPhone() {
  return useMediaQuery("(max-width: 719px)");
}
