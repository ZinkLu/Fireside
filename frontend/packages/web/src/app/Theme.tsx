import { useEffect } from "react";
import { usePreferences } from "../entities/settings";

/** Outside route layouts so direct entry into the theatre uses the same saved appearance. */
export function Theme() {
  const theme = usePreferences().data?.theme ?? "light";
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => { document.documentElement.dataset.theme = theme === "auto" || theme === "system" ? (media.matches ? "dark" : "light") : theme; };
    apply();
    media.addEventListener("change", apply);
    return () => { media.removeEventListener("change", apply); };
  }, [theme]);
  return null;
}
