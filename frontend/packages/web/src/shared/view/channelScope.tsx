import { asSeatOf, type AsSeat, type ViewMode } from "@fireside/domain";
import { createContext, useContext } from "react";

export interface ChannelScope {
  channelId: string;
  viewMode: ViewMode;
  asSeat: AsSeat;
}
export const ChannelScopeContext = createContext<ChannelScope | null>(null);

export function useChannelScope(): ChannelScope {
  const s = useContext(ChannelScopeContext);
  if (!s) throw new Error("useChannelScope outside ChannelLayout");
  return s;
}
export const scopeOf = (channelId: string, viewMode: ViewMode): ChannelScope => ({ channelId, viewMode, asSeat: asSeatOf(viewMode) });
