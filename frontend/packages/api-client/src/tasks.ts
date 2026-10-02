// pollTask：长任务的轮询回退（20-frontend/02 §4.2）。

export function pollTask<T extends { id: string; status: string }>(
  fetchOnce: () => Promise<T>,
  opts: { isTerminal?: (t: T) => boolean; intervalMs?: number; signal?: AbortSignal } = {},
): Promise<T> {
  const isTerminal = opts.isTerminal ?? ((t: T) => ["succeeded", "failed", "cancelled", "ready", "done"].includes(t.status));
  const interval = opts.intervalMs ?? 2000;
  return new Promise<T>((resolve, reject) => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException("aborted", "AbortError"));
    };
    opts.signal?.addEventListener("abort", onAbort, { once: true });
    const tick = async () => {
      try {
        const t = await fetchOnce();
        if (isTerminal(t)) {
          opts.signal?.removeEventListener("abort", onAbort);
          resolve(t);
          return;
        }
        if (!opts.signal?.aborted) timer = setTimeout(tick, interval);
      } catch (e) {
        opts.signal?.removeEventListener("abort", onAbort);
        reject(e instanceof Error ? e : new Error(String(e)));
      }
    };
    void tick();
  });
}
