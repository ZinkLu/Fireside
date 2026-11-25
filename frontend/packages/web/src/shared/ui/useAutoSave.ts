import { useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { errorText } from "../i18n/errors";
import { useNotify } from "./notice";

export type SaveState = "idle" | "saving" | "saved" | "error";

export interface AutoSaveOptions<D> {
  /** Invalidate these query keys after a save to refresh the server value. */
  invalidate?: QueryKey[];
  /** Keep invalid drafts local so fields can display their errors. */
  valid?: (draft: D) => boolean;
  /** Debounce interval in milliseconds. */
  delay?: number;
}

export interface AutoSave<D> {
  value: D;
  /** Update the draft on each keystroke and save after a pause or blur. */
  edit: (next: D) => void;
  /** Save discrete choices immediately. */
  commit: (next: D) => void;
  /** Flush unsaved changes when the input loses focus. */
  flush: () => void;
  state: SaveState;
}

const same = (a: unknown, b: unknown) => Object.is(a, b) || JSON.stringify(a) === JSON.stringify(b);

interface Run<D> {
  value: D;
  saved: D;
  queued: { value: D } | null;
  inFlight: boolean;
  timer: ReturnType<typeof setTimeout> | null;
}

/** Save drafts sequentially. Preserve local edits during a refetch, restore the server value on failure, and pass a stable source reference. */
export function useAutoSave<D>(source: D, save: (draft: D) => Promise<unknown>, { invalidate = [], valid, delay = 800 }: AutoSaveOptions<D> = {}): AutoSave<D> {
  const qc = useQueryClient();
  const notify = useNotify();
  const [value, setValue] = useState(source);
  const [prevSource, setPrevSource] = useState(source);
  const [busy, setBusy] = useState(false);
  const [state, setState] = useState<SaveState>("idle");

  if (!Object.is(source, prevSource)) {
    setPrevSource(source);

    if (!busy) setValue(source);
  }

  const live = useRef({ save, valid, invalidate, source });
  useEffect(() => { live.current = { save, valid, invalidate, source }; });
  const run = useRef<Run<D>>({ value: source, saved: source, queued: null, inFlight: false, timer: null });
  useEffect(() => {
    const r = run.current;

    if (!r.inFlight && !r.queued && !r.timer && same(r.value, r.saved)) {
      r.value = source;
      r.saved = source;
    }
  }, [source]);

  const drain = useCallback(async () => {
    const r = run.current;

    if (r.inFlight) return;

    while (r.queued) {
      const next = r.queued.value;
      r.queued = null;

      if (same(next, r.saved)) continue;
      r.inFlight = true;
      setState("saving");

      try {
        await live.current.save(next);
        r.saved = next;
        setState("saved");
      } catch (e) {
        if (r.timer) clearTimeout(r.timer);
        r.timer = null;
        r.queued = null;
        r.value = live.current.source;
        r.saved = live.current.source;
        setValue(live.current.source);
        setState("error");
        notify(errorText(e), "danger");
      } finally {
        r.inFlight = false;
        live.current.invalidate.forEach((key) => void qc.invalidateQueries({ queryKey: key }));
      }
    }

    if (!r.timer && same(r.value, r.saved)) setBusy(false);
  }, [qc, notify]);

  const flush = useCallback(() => {
    const r = run.current;

    if (r.timer) clearTimeout(r.timer);
    r.timer = null;

    if (live.current.valid && !live.current.valid(r.value)) return;

    if (!r.inFlight && same(r.value, r.saved)) {
      setBusy(false);

      return;
    }

    r.queued = { value: r.value };
    void drain();
  }, [drain]);

  const edit = useCallback((next: D) => {
    const r = run.current;
    r.value = next;
    setValue(next);
    setBusy(true);

    if (r.timer) clearTimeout(r.timer);
    r.timer = setTimeout(() => { r.timer = null; flush(); }, delay);
  }, [delay, flush]);

  const commit = useCallback((next: D) => {
    run.current.value = next;
    setValue(next);
    setBusy(true);
    flush();
  }, [flush]);

  // Flush a pending change before navigating away.
  useEffect(() => {
    const r = run.current;

    return () => { if (r.timer) flush(); };
  }, [flush]);

  return { value, edit, commit, flush, state };
}

/** Combine the save status of independently edited sections. */
