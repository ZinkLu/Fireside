import { useMediaQuery } from "./useMediaQuery";

/** Read the system preference for reduced motion. */
export function useReducedMotion(): boolean {
  return useMediaQuery("(prefers-reduced-motion: reduce)");
}
