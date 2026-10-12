import { useCallback, useEffect, useRef, useState } from "react";

/** 一段可播放的声音；``release`` 在播完或被打断时调用（例如撤销 blob URL）。 */
export interface AudioSource {
  src: string;
  release?: () => void;
}

/** 队列里的一项：``load`` 在轮到它时才调用，调用方可以在这里按需取地址或下载字节。 */
export interface AudioQueueItem {
  id: string;
  load: () => Promise<AudioSource> | AudioSource;
}

export interface AudioQueue {
  /** 正在播放（或正在载入）的那一项 */
  currentId: string | null;
  loading: boolean;
  error: string | null;
  /** 从头依次播放这些项；正在播的会被打断 */
  play: (items: readonly AudioQueueItem[]) => void;
  stop: () => void;
}

const FAILED = "暂时无法播放，请重试。";
const BLOCKED = "浏览器拦下了播放，请再点一次。";

function silence(element: HTMLAudioElement | null, release: { current: (() => void) | undefined }) {
  release.current?.();
  release.current = undefined;
  if (!element) return;
  element.onended = null;
  element.onerror = null;
  element.pause();
  element.removeAttribute("src");
  element.load();
}

/**
 * 页面级的单一播放器：同一时刻只放一段，放完自动接下一段（连播）。
 * 不渲染任何元素；业务层用它驱动自己的按钮与高亮。卸载时停止播放。
 */
export function useAudioQueue(): AudioQueue {
  const audio = useRef<HTMLAudioElement | null>(null);
  const release = useRef<(() => void) | undefined>(undefined);
  const run = useRef(0);
  const [state, setState] = useState<{ currentId: string | null; loading: boolean; error: string | null }>({ currentId: null, loading: false, error: null });

  const stop = useCallback(() => {
    run.current++;
    silence(audio.current, release);
    setState({ currentId: null, loading: false, error: null });
  }, []);

  const play = useCallback((items: readonly AudioQueueItem[]) => {
    const token = ++run.current;
    silence(audio.current, release);
    audio.current ??= new Audio();
    const element = audio.current;
    const fail = (error: string) => {
      if (token !== run.current) return;
      silence(element, release);
      setState({ currentId: null, loading: false, error });
    };
    const step = async (index: number): Promise<void> => {
      if (token !== run.current) return;
      if (index >= items.length) {
        silence(element, release);
        setState({ currentId: null, loading: false, error: null });
        return;
      }
      const item = items[index];
      setState({ currentId: item.id, loading: true, error: null });
      let source: AudioSource;
      try {
        source = await item.load();
      } catch {
        fail(FAILED);
        return;
      }
      if (token !== run.current) {
        source.release?.();
        return;
      }
      release.current?.();
      release.current = source.release;
      element.onended = () => { void step(index + 1); };
      element.onerror = () => { fail(FAILED); };
      element.src = source.src;
      try {
        await element.play();
        if (token === run.current) setState({ currentId: item.id, loading: false, error: null });
      } catch {
        fail(BLOCKED);
      }
    };
    void step(0);
  }, []);

  useEffect(() => () => {
    run.current++;
    silence(audio.current, release);
  }, []);

  return { ...state, play, stop };
}
