// 展示用的小格式化函数。
import type { ActUsage } from "./domain";

/** 用量文案：成本落在用户自己的 key 上，必须透明（PRD §13.3）。 */
export function usageText(usage: ActUsage | null): string | undefined {
  if (!usage || usage.requests === 0) return undefined;
  const n = (v: number) => v.toLocaleString();
  return `用量：${usage.requests} 次调用 · 输入 ${n(usage.input_tokens)} / 输出 ${n(usage.output_tokens)} tokens`;
}
