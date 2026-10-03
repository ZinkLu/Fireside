import { createContext, useContext } from "react";
import type { AuthoringLaunch } from "./types";

export const AuthoringContext = createContext<(launch?: AuthoringLaunch) => void>(() => undefined);
export const useAuthoring = () => useContext(AuthoringContext);
export const AuthoringDismissContext = createContext<() => void>(() => undefined);
export const useAuthoringDismiss = () => useContext(AuthoringDismissContext);
