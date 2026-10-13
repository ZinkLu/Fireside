import { useQueryClient, type QueryKey } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { errorText } from "../i18n/errors";
import { useNotify } from "./notice";

export type SaveState = "idle" | "saving" | "saved" | "error";

export interface AutoSaveOptions<D> {
  /** 保存成功（或失败）后失效的查询键，让服务端的值回流。 */
  invalidate?: QueryKey[];
  /** 不合法的草稿只留在界面上（字段自己显示错误），不发请求。 */
  valid?: (draft: D) => boolean;
  /** 打字停顿多久后保存（毫秒）。 */
  delay?: number;
}

export interface AutoSave<D> {
  value: D;
  /** 连续输入：先改草稿，停顿或离开输入区后再保存。 */
  edit: (next: D) => void;
  /** 开关、选项等一次性选择：立刻保存。 */
  commit: (next: D) => void;
  /** 有未保存的改动就马上保存（离开输入区时调用）。 */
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

/**
 * 设置表单的自动保存：草稿取自 source；改动按顺序逐个保存，不并发、不乱序。
 * 有未保存或保存中的改动时不拿服务端刷新覆盖草稿，免得吞掉正在输入的内容；保存失败退回服务端的值。
 * source 须是稳定引用（查询结果本身，或 useMemo 过的派生草稿），否则每次渲染都会被当成新值。
 */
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

  // 离开页面或切走分区时，把还在等停顿的改动存掉。
  useEffect(() => {
    const r = run.current;
    return () => { if (r.timer) flush(); };
  }, [flush]);

  return { value, edit, commit, flush, state };
}

/** 一个分区里有几份各自保存的数据时，合成一个状态显示。 */
export const mergeSaveStates = (...states: SaveState[]): SaveState =>
  states.includes("saving") ? "saving" : states.includes("error") ? "error" : states.includes("saved") ? "saved" : "idle";
