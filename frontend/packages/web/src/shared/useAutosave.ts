import { useEffect, useEffectEvent } from "react";

interface AutosaveOptions {
  dirty: boolean;
  pending: boolean;
  blocked?: boolean;
  failed?: boolean;
  version: string;
  save: () => void;
}

/** Debounce writes, flush when leaving, and stop retrying a failed or conflicting draft. */
export function useAutosave(options: AutosaveOptions) {
  const save = useEffectEvent(() => { options.save(); });

  const flush = useEffectEvent(() => {
    if (options.dirty && !options.pending && !options.blocked && !options.failed) options.save();
  });

  const { dirty, pending, blocked, failed, version } = options;
  useEffect(() => {
    if (!dirty || pending || blocked || failed) return;
    const timer = window.setTimeout(save, 650);

    return () => { window.clearTimeout(timer); };
  }, [dirty, pending, blocked, failed, version]);
  useEffect(() => () => { flush(); }, []);
}
