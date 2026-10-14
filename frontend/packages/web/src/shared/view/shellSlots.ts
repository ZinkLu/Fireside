import { createContext, useContext } from "react";

export const ShellSlotsContext = createContext<{ sidebarBody: HTMLDivElement | null; closeNavigation: () => void }>({ sidebarBody: null, closeNavigation: () => undefined });
export const useShellSlots = () => useContext(ShellSlotsContext);
export const StorySidebarSlotsContext = createContext<HTMLDivElement | null>(null);
export const useStoryIndexSlot = () => useContext(StorySidebarSlotsContext);
