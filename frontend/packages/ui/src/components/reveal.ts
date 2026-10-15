// 流式文字的显示节奏（纯函数）：显示位置追着已经到达的全文走——落后越多走得越快，约 catchUpMs 内追平，
// 最慢 minCps；模型一次吐出一大段时也逐字铺开，而不是整块出现。

export interface RevealPace {
  /** 最慢每秒几个字（落后很少时）。 */
  minCps: number;
  /** 最快每秒几个字（一次到了很长一段时）。 */
  maxCps: number;
  /** 落后的部分大约多久追平。 */
  catchUpMs: number;
}

export const DEFAULT_PACE: RevealPace = { minCps: 32, maxCps: 900, catchUpMs: 650 };

/** 经过 ``dtMs`` 之后显示到哪里（可以是小数，渲染时取整）。全文变短（重试）时直接退到全文长度。 */
export function advanceReveal(shown: number, target: number, dtMs: number, pace: RevealPace = DEFAULT_PACE): number {
  if (target <= shown) return target;
  const backlog = target - shown;
  const cps = Math.min(pace.maxCps, Math.max(pace.minCps, (backlog * 1000) / pace.catchUpMs));
  // 标签页在后台时 rAF 停摆，回来后的第一帧不一次跳到底
  return Math.min(target, shown + (cps * Math.min(Math.max(dtMs, 0), 100)) / 1000);
}

/** 显示位置取整，且不停在代理对中间（补充平面的字符算一个字）。 */
export function revealCut(text: string, shown: number): number {
  let n = Math.min(Math.floor(shown), text.length);
  if (n > 0 && n < text.length) {
    const code = text.charCodeAt(n - 1);
    if (code >= 0xd800 && code <= 0xdbff) n += 1;
  }
  return n;
}
