import type { VoiceLine, VoiceMode } from "@fireside/api-client";
import type { AudioQueue } from "@fireside/ui";
import { createContext, useContext } from "react";

/** 一张稿纸的配音状态与唯一播放器（由 ``ScriptVoiceProvider`` 提供）。 */
export interface ScriptVoice {
  isAuthor: boolean;
  lines: ReadonlyMap<string, VoiceLine>;
  byAct: ReadonlyMap<string, VoiceLine[]>;
  queue: AudioQueue;
  playLines: (eventIds: readonly string[]) => void;
  voice: (target: { eventIds?: string[]; actIds?: string[] }, mode: VoiceMode) => void;
  voicing: boolean;
  speakerOf: (eventId: string) => string;
}

export const ScriptVoiceContext = createContext<ScriptVoice | null>(null);

export function useScriptVoice(): ScriptVoice | null {
  return useContext(ScriptVoiceContext);
}
