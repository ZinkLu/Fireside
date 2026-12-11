import type { GameDetail, GameEvent, SeatDetail } from "@fireside/api-client";
import type { ModuleThemeSpec } from "@fireside/theme";
import {
  type PlaybackSourceEvent,
  type StoryPlaybackController,
} from "@fireside/play-ui";
import type { UseQueryResult } from "@tanstack/react-query";
import { type ReactNode, createContext, useContext } from "react";
import type { LiveDraft } from "./liveDrafts";
import type { MessageSubTab } from "./MessagesPanel";
import {
  type LeftPanelKey,
  type PanelKey,
  type RightPanelKey,
  type TableRoleMode,
} from "./panels";


export interface LivePlaybackEvent extends PlaybackSourceEvent {
  readonly raw: GameEvent;
}

export interface TableData {

  game: GameDetail;
  isGuest: boolean;
  me: SeatDetail | null;
  connection: string;
  events: UseQueryResult<GameEvent[]>;
  drafts: readonly LiveDraft[];
  thinking: string | null;
  earlier: { available: boolean; load: { isPending: boolean; mutate: () => void } };
}

export const TableDataContext = createContext<TableData | null>(null);

export function useTableData() {
  const value = useContext(TableDataContext);

  if (!value) throw new Error("Missing TableData provider.");

  return value;
}

export interface TableLayout {

  roleMode: TableRoleMode;
  /** Collapse the right interactive wing below 1100px. */
  compact: boolean;
  /** Collapse the left reference wing below 900px. */
  narrow: boolean;
  leftCollapsed: boolean;
  rightCollapsed: boolean;
  leftWidth: number;
  rightWidth: number;
  onToggleLeft: () => void;
  onToggleRight: () => void;
  onChangeLeftWidth: (next: number) => void;
  onCommitLeftWidth: (next: number) => void;
  onResetLeftWidth: () => void;
  onChangeRightWidth: (next: number) => void;
  onCommitRightWidth: (next: number) => void;
  onResetRightWidth: () => void;
  /** Read-only reference panels anchored in the left wing. */
  leftPanels: LeftPanelKey[];
  leftPanel: LeftPanelKey;
  openLeft: (key: LeftPanelKey) => void;
  /** Interactive / writable panels anchored in the right wing. */
  rightPanels: RightPanelKey[];
  rightPanel: RightPanelKey;
  openRight: (key: RightPanelKey) => void;
  /** The active drawer page on compact/mobile viewports, or null while closed. */
  sheet: PanelKey | null;
  openSheet: (key: PanelKey) => void;
  closeSheet: () => void;
  unread: Partial<Record<PanelKey, boolean>>;
  tabPulse: Partial<Record<PanelKey, number>>;
  unreadWhisper: boolean;
  messageTab: MessageSubTab;
  onChangeMessageTab: (next: MessageSubTab) => void;
  seen: ReadonlySet<string>;
  theme: ModuleThemeSpec;
  themePresets: readonly ModuleThemeSpec[];
  onSelectThemePreset: (presetId: string) => void;
  onSelectCustomColor: (hex: string) => void;
}

export const TableLayoutContext = createContext<TableLayout | null>(null);

export function useTableLayout() {
  const value = useContext(TableLayoutContext);

  if (!value) throw new Error("Missing TableLayout provider.");

  return value;
}

export interface TablePresentation {

  storyView: "stream" | "immersive";
  onChangeStoryView: (view: "stream" | "immersive") => void;
  historicalEvents: readonly GameEvent[];
  playback: StoryPlaybackController<LivePlaybackEvent>;
  onDraftProgress: (seatId: string, shown: number) => void;
  isRollStaging: (eventId: string) => boolean;
  landedRollId: string | null;
  highlightedEventId: string | null;
  onJumpToEvent: (eventId: string) => void;
}

export const TablePresentationContext = createContext<TablePresentation | null>(null);

export function useTablePresentation() {
  const value = useContext(TablePresentationContext);

  if (!value) throw new Error("Missing TablePresentation provider.");

  return value;
}

export interface TableActions {

  onTraces: () => void;
  onOpenSeats: () => void;
  rollPrompt: ReactNode;
  rollMine: boolean;
  myTurn: boolean;
  showEnded: boolean;
  dockErrorStrip?: ReactNode;
  dockNotice?: ReactNode;
  dockPlaybackCard?: ReactNode;
  dockStatusCard?: ReactNode;
  composer: ReactNode;
}

export const TableActionsContext = createContext<TableActions | null>(null);

export function useTableActions() {
  const value = useContext(TableActionsContext);

  if (!value) throw new Error("Missing TableActions provider.");

  return value;
}
