// Fireside 基础组件库：统一主题与交互；业务状态和内容由调用方传入。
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
export { ColorInput, type ColorInputProps } from "./components/ColorInput";
export { RangeInput, type RangeInputProps } from "./components/RangeInput";
export { TextInput } from "./components/TextInput";
export type { TextInputProps } from "./components/TextInput";
export { TextArea } from "./components/TextArea";
export type { TextAreaProps } from "./components/TextArea";
export { Select } from "./components/Select";
export { Combobox } from "./components/Combobox";
export type { ComboboxOption, ComboboxProps } from "./components/Combobox";
export type { SelectOption, SelectProps } from "./components/Select";
export { MultiCheck } from "./components/MultiCheck";
export type { MultiCheckProps } from "./components/MultiCheck";
export { Banner } from "./components/Banner";
export type { BannerProps } from "./components/Banner";
export { Badge } from "./components/Badge";
export { Table, List } from "./components/Table";
export type { Column, TableProps } from "./components/Table";
export { Narration, Speech, Action, InnerThought, StageCue, PrivateInset } from "./components/Script";
export { StreamingText, type StreamingTextProps } from "./components/StreamingText";
export { useStreamingReveal, usePrefersReducedMotion, type StreamingRevealOptions } from "./components/useStreamingReveal";
export { advanceReveal, revealCut, DEFAULT_PACE, type RevealPace } from "./components/reveal";

export { Checkbox } from "./components/Checkbox";
export type { CheckboxProps } from "./components/Checkbox";

export { RadioGroup } from "./components/RadioGroup";
export type { RadioGroupProps } from "./components/RadioGroup";

export { FilePicker } from "./components/FilePicker";
export type { FilePickerProps } from "./components/FilePicker";

export { AudioPlayer } from "./components/AudioPlayer";
export type { AudioPlayerProps } from "./components/AudioPlayer";

export { useAudioQueue } from "./components/useAudioQueue";
export type { AudioQueue, AudioQueueItem, AudioSource } from "./components/useAudioQueue";

export { Menu, type MenuProps, type MenuItem } from "./components/Menu";
