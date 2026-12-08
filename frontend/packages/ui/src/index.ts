// Shared Fireside components and motion primitives. Callers supply business state and content.
export { Button } from "./components/Button";

export type { ButtonProps } from "./components/Button";

export { Dialog } from "./components/Dialog";

export type { DialogProps } from "./components/Dialog";

export { Drawer } from "./components/Drawer";

export type { DrawerProps } from "./components/Drawer";

export { Collapsible } from "./components/Collapsible";

export type { CollapsibleProps } from "./components/Collapsible";

export { Tabs } from "./components/Tabs";

export type { TabItem, TabsProps } from "./components/Tabs";

export { Toggle } from "./components/Toggle";

export type { ToggleProps } from "./components/Toggle";

export { Field } from "./components/Field";

export type { FieldProps } from "./components/Field";

export { TextInput } from "./components/TextInput";

export type { TextInputProps } from "./components/TextInput";

export { TextArea } from "./components/TextArea";

export type { TextAreaProps } from "./components/TextArea";

export { Select } from "./components/Select";

export type { SelectOption, SelectProps } from "./components/Select";

export { Combobox } from "./components/Combobox";

export type { ComboboxOption, ComboboxProps } from "./components/Combobox";

export { MultiCheck } from "./components/MultiCheck";

export type { MultiCheckProps } from "./components/MultiCheck";

export { Banner } from "./components/Banner";

export type { BannerProps } from "./components/Banner";

export { Tag } from "./components/Tag";

export type { TagProps } from "./components/Tag";

export { Table, List } from "./components/Table";

export type { Column, TableProps } from "./components/Table";

export {
  Action,
  Narration,
  Speech,
  StageCue,
  StoryProseLine,
  type StoryProseKind,
  type StoryProseLineProps,
} from "./components/Script";

export {
  CalcCue,
  EndedDockStrip,
  ClueCue,
  EndedRecapCard,
  SceneCue,
  StateChangeChip,
  StateChangeCluster,
  StoryFeedItem,
  type CalcCueProps,
  type ClueCueProps,
  type EndedDockStripProps,
  type EndedRecapCardProps,
  type EndedRecapClue,
  type EndedRecapLine,
  type EndedRecapStats,
  type SceneCueProps,
  type StateChangeChipProps,
  type StoryFeedItemProps,
} from "./components/StoryItems";

export {
  formatCalcPayload,
  formatStateValue,
  groupStateRuns,
  stateDirectionOf,
  type FeedRun,
  type FormattedStateValue,
  type StateDirection,
  type StateValue,
} from "./components/storyItemsModel";

export {
  DiceTray,
  RollCard,
  RollPromptCard,
  type DiceTrayProps,
  type RollCardProps,
  type RollPromptCardProps,
} from "./components/RollCheck";

export {
  RollStageOverlay,
  type RollGrabPreview,
  type RollStageEntry,
  type RollStageOverlayProps,
  type RollStagePhase,
} from "./components/RollStageOverlay";

export {
  expandTrayDice,
  parseDiceFaces,
  rollConditionText,
  rollVerdictOf,
  type RollComparator,
  type RollData,
  type RollVerdict,
  type RollVerdictOutcome,
  type TrayDieKind,
  type TrayDieSpec,
} from "./components/rollCheckModel";

export {
  hasScriptWrapper,
  preventOrphanMiddleDot,
  stripOuterScriptWrapper,
  type ScriptLineKind,
} from "./components/scriptText";

export {
  DraftLine,
  ThinkingCue,
  type DraftField,
  type DraftLineProps,
  type ThinkingCueProps,
} from "./components/StoryStreamLive";

export { StoryMarkdown, type StoryMarkdownProps } from "./components/StoryMarkdown";

export {
  countBlockChars,
  countInlineChars,
  parseStoryBlocks,
  parseStoryInline,
  sliceInlineNodes,
  sliceStoryBlocks,
  type StoryBlockNode,
  type StoryInlineNode,
} from "./components/storyMarkdown";

export {
  advancePlayback,
  buildPlaybackBeats,
  countPendingSteps,
  describePlaybackProgress,
  firstReadingBeat,
  flushPlaybackThrough,
  INITIAL_PLAYBACK_STATE,
  isCleanFeedAdvanceClick,
  nextBeatSpeakerLabel,
  nextCursorAfterRelease,
  readingBeats,
  reconcilePlayback,
  type FeedClickGuardInput,
  type OuterWrapperStripper,
  type PlaybackProgressInput,
  type PlaybackProgressSummary,
  type PlaybackSourceEvent,
  type PlaybackState,
  type StoryBeat,
  type VisibleLengthMeasure,
} from "./components/storyPlayback";

export {
  GmComposerBox,
  PlayerComposerBox,
  TableDockCard,
  TableDockStatus,
  TablePlaybackCard,
  TablePlaybackNotice,
  type GmComposerBoxProps,
  type PlayerComposerBoxProps,
  type TableDockCardProps,
  type TableDockStatusProps,
  type TablePlaybackCardProps,
  type TablePlaybackNoticeProps,
} from "./components/TableDock";

export {
  TABLE_READ_SIZE_OPTIONS,
  type TableReadSize,
} from "./components/readingSize";

export {
  TableOptionsMenu,
  TableTopBar,
  UnreadDot,
  WingGlyph,
  type TableOptionsMenuProps,
  type TableThemePresetOption,
  type TableTopBarProps,
  type TableTopBarWings,
  type UnreadDotProps,
  type WingGlyphProps,
} from "./components/TableTopBar";

export {
  CastMemberList,
  ChapterList,
  RollIndexList,
  SceneHeading,
  ScenePaceBadge,
  type CastMemberItem,
  type CastMemberListProps,
  type ChapterListItem,
  type ChapterListProps,
  type RollIndexItem,
  type RollIndexListProps,
  type SceneHeadingProps,
  type ScenePaceBadgeProps,
  type ScenePaceKind,
} from "./components/TableIndex";

export {
  TableNotebookShell,
  type NotebookRevealItem,
  type TableNotebookShellProps,
} from "./components/TableNotebook";

export {
  ChatComposerBar,
  ChatMessagesShell,
  ChatPeerSelector,
  ChatThreadView,
  type ChatComposerBarProps,
  type ChatMessageItem,
  type ChatMessagesShellProps,
  type ChatPeerOption,
  type ChatPeerSelectorProps,
  type ChatSubTab,
  type ChatThreadViewProps,
} from "./components/TableChat";

export {
  InviteLinkDialog,
  SeatsRosterLayout,
  type InviteLinkDialogProps,
  type SeatsRosterLayoutProps,
} from "./components/TableSeats";

export {
  GM_OCCUPANT_OPTIONS,
  SEAT_OCCUPANT_OPTIONS,
  type TableSeatOccupant,
  type TableSeatOccupantOption,
} from "./components/tableSeatsModel";

export { StreamingText, type StreamingTextProps } from "./components/StreamingText";

export { useStreamingReveal } from "./components/useStreamingReveal";

export { advanceReveal, revealCut, DEFAULT_PACE, STORY_PACE, type RevealPace } from "./components/reveal";

export { Checkbox } from "./components/Checkbox";

export type { CheckboxProps } from "./components/Checkbox";

export { RadioGroup } from "./components/RadioGroup";

export type { RadioGroupProps } from "./components/RadioGroup";

export { Segmented } from "./components/Segmented";

export type { SegmentedProps } from "./components/Segmented";

export { FilePicker } from "./components/FilePicker";

export type { FilePickerProps } from "./components/FilePicker";

export { Menu, type MenuProps, type MenuItem } from "./components/Menu";

export { Disclosure } from "./components/Disclosure";

export { HoverCard, type HoverCardProps } from "./components/HoverCard";

export { FloatingPanel } from "./components/FloatingPanel";

export { InteractionBoundary } from "./components/InteractionBoundary";

export { FollowLatestCue, type FollowLatestCueProps } from "./components/FollowLatestCue";

export { Seal, type SealProps } from "./components/Seal";

// Icons, structural components, and the 3D dice canvas.
export { Avatar, type AvatarProps } from "./components/Avatar";

export { PageHeader, SectionHeader, type PageHeaderProps, type SectionHeaderProps } from "./components/PageHeader";

export {
  HeroBlock,
  HeroCallout,
  HeroCastItem,
  HeroCastList,
  HeroChecklist,
  LobbyHero,
  type HeroBlockProps,
  type HeroCalloutProps,
  type HeroChecklistItem,
  type LobbyHeroProps,
} from "./components/LobbyHero";

export { GameList, GameRow, ModuleCard, ModuleGrid, type GameRowProps, type ModuleCardCoverImage, type ModuleCardProps } from "./components/LobbyCards";

export { ProceduralCover, type ProceduralCoverProps, type ProceduralCoverVariant } from "./components/ProceduralCover";

export { ProceduralSeal, type ProceduralSealProps } from "./components/ProceduralSeal";

export { ProceduralTexture } from "./components/ProceduralTexture";

export { proceduralCoverVariables, sealInitial, type ProceduralCoverStyle } from "./components/proceduralCover";

export { SeatCard, SeatList, type SeatCardProps } from "./components/SeatCard";

export {
  CharacterSelect,
  CharacterSelectHeader,
  CharacterSelectStage,
  CharacterSpotlight,
  LaunchBar,
  LineupDivider,
  LineupPip,
  type CharacterSelectHeaderProps,
  type CharacterSelectProps,
  type CharacterSelectStageProps,
  type CharacterSpotlightProps,
  type CrestVariant,
  type LaunchBarProps,
  type LineupPipProps,
} from "./components/CharacterSelect";

export {
  D20ActionButton,
  D20Emblem,
  type D20ActionButtonProps,
  type D20EmblemProps,
} from "./components/D20Emblem";

export {
  LaunchTransitionOverlay,
  type LaunchTransitionOverlayProps,
} from "./components/LaunchTransitionOverlay";

export {
  LAUNCH_TRANSITION_TIMING,
  launchTransitionVars,
  type LaunchOrigin,
  type LaunchTransitionPhase,
} from "./components/launchTransition";

export { PanelSection, ActionRow, type PanelSectionProps, type ActionRowProps } from "./components/PanelSection";

export { WingResizeHandle, type WingResizeHandleProps } from "./components/WingResizeHandle";

export {
  clampWingWidth,
  resolveTableWidths,
  TABLE_BREAKPOINTS,
  TABLE_WING_LIMITS,
  type TableWingWidths,
  type WingSide,
} from "./components/tableWings";

export { Icon, type IconName, type IconProps, type IconWeight } from "./components/Icon";

export { EmptyState, type EmptyStateProps, type EmptyStateTone } from "./components/EmptyState";

export { SearchField, type SearchFieldProps } from "./components/SearchField";

export { ExternalLink, type ExternalLinkProps } from "./components/ExternalLink";

export { SectionNav, type SectionNavItem, type SectionNavProps } from "./components/SectionNav";

export { DieCanvas, DieIcon, type DieCanvasProps, type DieModelKey, type DieSides } from "./components/DieCanvas";

export { drawDie, isDieSides, ROLL_DURATION_MS, type DiePalette } from "./components/diceMesh";

export { useMediaQuery } from "./hooks/useMediaQuery";

export { useFollowLatest } from "./hooks/useFollowLatest";

export { useTableDockMetrics } from "./hooks/useTableDockMetrics";

export { useReducedMotion } from "./hooks/useReducedMotion";

export {
  useRollStage,
  type ManualRollSession,
  type RollStageController,
  type UseRollStageOptions,
} from "./hooks/useRollStage";

export {
  useStoryPlayback,
  type StoryPlaybackController,
  type UseStoryPlaybackOptions,
} from "./hooks/useStoryPlayback";

// Motion primitives, nested trays, and scoped module themes.
export {
  MotionCard,
  MotionReveal,
  SurfaceTray,
  ThemeScope,
  type MotionCardProps,
  type MotionRevealProps,
  type MotionRevealVariant,
  type SurfaceTrayProps,
  type ThemeScopeProps,
} from "./motion/index";
