import authoringStyles from "./authoring.module.css";
import type { AgentLoopName } from "@fireside/api-client";

const NAMES: Record<AgentLoopName, string> = { pydantic_ai: "Pydantic AI", codex: "Codex" };

/** Small engine marks stay legible in both the drawer and the session list. */
export function AgentEngineBadge({ loop }: { loop: AgentLoopName }) {
  return <span className={`${authoringStyles["agent-engine-badge"]} is-${loop}`} title={`运行引擎：${NAMES[loop]}`}>
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <g stroke="currentColor" strokeWidth="1.7"><path d="m12 2 9 5v10l-9 5-9-5V7Z" /><path d="m8 9 4 6 4-6" /></g>
    </svg><span>{NAMES[loop]}</span>
  </span>;
}
