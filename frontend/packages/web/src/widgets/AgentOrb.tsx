// Toggle the assistant overlay for the active document workspace.
// The shell stylesheet aligns this button with other navigation entries.
import { Button } from "@fireside/ui";
import { APP_MODULES } from "../shared/modules";
import { useAuthoring, useAuthoringDismiss, useAuthoringWorkspace } from "../features/authoring/context";
import { Icon } from "../shared/ui/Icon";

export function AgentOrb() {
  const openAssistant = useAuthoring();
  const dismiss = useAuthoringDismiss();
  const { open } = useAuthoringWorkspace();
  const { label, icon } = APP_MODULES.assistant;

  return <Button
    variant="ghost"
    className="fs-nav__item fs-nav__assistant"
    aria-label={`${open ? "关闭" : "打开"}${label}`}
    aria-expanded={open}
    title={`${label} · Ctrl / ⌘ Shift K`}
    onClick={() => { if (open) dismiss(); else openAssistant(); }}
  >
    <Icon name={icon} size={20} weight={open ? "fill" : "regular"} /><span>{label}</span>
  </Button>;
}
