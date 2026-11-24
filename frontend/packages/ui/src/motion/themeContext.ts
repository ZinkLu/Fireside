import type { ThemeVariables } from "@fireside/theme";
import { createContext, type CSSProperties } from "react";

// React context follows portals, while inherited CSS variables follow the DOM.
export const ThemeStyleContext = createContext<CSSProperties & ThemeVariables>({});
