import type { SaveState } from "./useAutoSave";

const TEXT: Record<SaveState, string> = {
  idle: "修改后自动保存",
  saving: "正在保存…",
  saved: "已保存",
  error: "未能保存，已恢复原来的设置",
};

/** Autosave status beside the section title. */
export function SaveStatus({ state }: { state: SaveState }) {
  return <small className={`save-status save-status-${state}`} role="status" aria-live="polite">{TEXT[state]}</small>;
}
