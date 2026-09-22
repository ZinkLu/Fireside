// Fireside 展示组件库。规则见本包 README：纯展示、最小 props、术语包装（P6）、无评分（P1）。
// 组件清单对应 PRD §17.2 的核心界面对象，待补：平行线树可视化、对照视图、诊断报告、视图切换。
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/components.css";

export { ActBlock } from "./components/ActBlock";
export type { ActBlockProps, ActLine } from "./components/ActBlock";
export { BranchList } from "./components/BranchList";
export type { BranchItem, BranchListProps } from "./components/BranchList";
export { DirectionInput } from "./components/DirectionInput";
export type { DirectionInputProps } from "./components/DirectionInput";
export { FactList } from "./components/FactList";
export type { FactItem, FactListProps } from "./components/FactList";
export { CUSTOM_MODEL, ModelPicker } from "./components/ModelPicker";
export type { ModelOption, ModelPickerProps } from "./components/ModelPicker";
export { PromptDialog } from "./components/PromptDialog";
export type { PromptDialogProps } from "./components/PromptDialog";
export { Select } from "./components/Select";
export type { SelectOption, SelectProps } from "./components/Select";
export { SummaryPanel } from "./components/SummaryPanel";
export type { ActSummaryView, SummaryCandidate, SummaryPanelProps } from "./components/SummaryPanel";
export { TextInput } from "./components/TextInput";
export type { TextInputProps } from "./components/TextInput";
