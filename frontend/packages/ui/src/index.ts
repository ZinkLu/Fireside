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

export { Narration, Speech, Action, StageCue } from "./components/Script";

export { hasScriptWrapper, preventOrphanMiddleDot } from "./components/scriptText";

export { StreamingText, type StreamingTextProps } from "./components/StreamingText";

export { useStreamingReveal } from "./components/useStreamingReveal";

export { advanceReveal, revealCut, DEFAULT_PACE, type RevealPace } from "./components/reveal";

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

export { GameList, GameRow, ModuleCard, ModuleGrid, type GameRowProps, type ModuleCardProps } from "./components/LobbyCards";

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

export { D20Emblem, type D20EmblemProps } from "./components/D20Emblem";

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

export { Icon, type IconName, type IconProps, type IconWeight } from "./components/Icon";

export { EmptyState, type EmptyStateProps, type EmptyStateTone } from "./components/EmptyState";

export { SearchField, type SearchFieldProps } from "./components/SearchField";

export { ExternalLink, type ExternalLinkProps } from "./components/ExternalLink";

export { SectionNav, type SectionNavItem, type SectionNavProps } from "./components/SectionNav";

export { DieCanvas, DieIcon, type DieCanvasProps, type DieSides } from "./components/DieCanvas";

export { drawDie, isDieSides, ROLL_DURATION_MS, type DiePalette } from "./components/diceMesh";

export { useMediaQuery } from "./hooks/useMediaQuery";

export { useFollowLatest } from "./hooks/useFollowLatest";

export { useReducedMotion } from "./hooks/useReducedMotion";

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
