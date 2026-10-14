import type { AgentLoopName } from "@fireside/api-client";

const NAMES: Record<AgentLoopName, string> = { pydantic_ai: "Pydantic AI", claude_sdk: "Claude", codex: "Codex", kimi_code: "Kimi Code", opencode: "OpenCode", antigravity: "Antigravity" };

/** Small engine marks stay legible in both the drawer and the session list. */
export function AgentEngineBadge({ loop }: { loop: AgentLoopName }) {
  return <span className={`agent-engine-badge is-${loop}`} title={`运行引擎：${NAMES[loop]}`}>
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      {loop === "claude_sdk" ? <g stroke="currentColor" strokeWidth="2.3" strokeLinecap="square">{Array.from({ length: 12 }, (_, i) => <path key={i} d="M12 3v6" transform={`rotate(${String(i * 30)} 12 12)`} />)}</g> : loop === "codex" ? <g stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><rect x="2" y="3" width="20" height="18" rx="5" /><path d="m6 8 4 4-4 4m7 0h5" /></g> : <g stroke="currentColor" strokeWidth="1.7"><path d="m12 2 9 5v10l-9 5-9-5V7Z" /><path d="m8 9 4 6 4-6" /></g>}
    </svg><span>{NAMES[loop]}</span>
  </span>;
}
