// Fireside 展示组件库。规则见本包 README：纯展示、最小 props、术语包装（P6）、无评分（P1）。
// 组件清单对应 PRD §17.2 的核心界面对象，待补：平行线树可视化。
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/components.css";

export { ActBlock } from "./components/ActBlock";
export type { ActBlockProps, ActLine, ActScene, LineKind, SceneKind } from "./components/ActBlock";
export { BranchList } from "./components/BranchList";
export type { BranchItem, BranchListProps } from "./components/BranchList";
export { CheckList } from "./components/CheckList";
export type { CheckListProps, CheckOption } from "./components/CheckList";
export { ComparisonPanel } from "./components/ComparisonPanel";
export type { ComparisonPanelProps, ComparisonView, DepthView } from "./components/ComparisonPanel";
export { Dialog } from "./components/Dialog";
export type { DialogProps } from "./components/Dialog";
export { DiagnosisPanel } from "./components/DiagnosisPanel";
export type { DiagnosisPanelProps, IdleItem, OocItem } from "./components/DiagnosisPanel";
export { DirectionInput } from "./components/DirectionInput";
export type { DirectionInputProps } from "./components/DirectionInput";
export { FactList } from "./components/FactList";
export type { FactAction, FactItem, FactListProps } from "./components/FactList";
export { MenuButton } from "./components/MenuButton";
export type { MenuButtonProps, MenuGroup, MenuItem } from "./components/MenuButton";
export { CUSTOM_MODEL, ModelPicker } from "./components/ModelPicker";
export type { ModelOption, ModelPickerProps } from "./components/ModelPicker";
export { PromptDialog } from "./components/PromptDialog";
export type { PromptDialogProps } from "./components/PromptDialog";
export { ReminderList } from "./components/ReminderList";
export type { ReminderItem, ReminderListProps } from "./components/ReminderList";
export { SeatList } from "./components/SeatList";
export type { SeatItem, SeatListProps } from "./components/SeatList";
export { Select } from "./components/Select";
export type { SelectOption, SelectProps } from "./components/Select";
export { SummaryPanel } from "./components/SummaryPanel";
export type {
  ActSummaryView,
  SummaryCandidate,
  SummaryPanelProps,
  SummaryTermination,
} from "./components/SummaryPanel";
export { Tabs } from "./components/Tabs";
export type { TabItem, TabsProps } from "./components/Tabs";
export { TextArea } from "./components/TextArea";
export type { TextAreaProps } from "./components/TextArea";
export { TextInput } from "./components/TextInput";
export type { TextInputProps } from "./components/TextInput";
export { Toggle } from "./components/Toggle";
export type { ToggleProps } from "./components/Toggle";
export { TurnInput } from "./components/TurnInput";
export type { TurnInputProps, TurnValue } from "./components/TurnInput";
export { ViewBanner } from "./components/ViewBanner";
export type { ViewBannerProps } from "./components/ViewBanner";
