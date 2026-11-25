import { useEffect, useRef } from "react";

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
  const latest = useRef(options);
  useEffect(() => { latest.current = options; });
  const { dirty, pending, blocked, failed, version } = options;
  useEffect(() => {
    if (!dirty || pending || blocked || failed) return;
    const timer = window.setTimeout(() => { latest.current.save(); }, 650);

    return () => { window.clearTimeout(timer); };
  }, [dirty, pending, blocked, failed, version]);
  useEffect(() => () => {
    const current = latest.current;

    if (current.dirty && !current.pending && !current.blocked && !current.failed) current.save();
  }, []);
}
