// Open the assistant for the current scope from the main navigation.
// The shell stylesheet aligns this button with other navigation entries.
import { Button } from "@fireside/ui";
import { APP_MODULES } from "../shared/modules";
import { useAuthoring } from "../features/authoring/context";
import { Icon } from "../shared/ui/Icon";

export function AgentOrb() {
  const openAssistant = useAuthoring();
  const { label, icon } = APP_MODULES.assistant;
  return <Button variant="ghost" className="fs-nav__item fs-nav__assistant" aria-label={`打开${label}`} title={`${label} · Ctrl / ⌘ Shift K`} onClick={() => { openAssistant(); }}>
    <Icon name={icon} size={20} /><span>{label}</span>
  </Button>;
}
