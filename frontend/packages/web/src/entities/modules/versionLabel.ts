import type { ModuleVersion } from "@fireside/api-client";

/** Format a saved module version heading, omitting empty or redundant default labels. */
export function formatModuleVersionTitle(version: Pick<ModuleVersion, "number" | "label">): string {
  const base = `第 ${String(version.number)} 版`;
  const note = version.label.trim();

  if (!note || note === base) return base;

  return `${base} · ${note}`;
}
