// 跟随最新：有文字在写、在铺开时，页面平滑地跟到最底（每帧走剩余距离的一小段，而不是一下跳过去）。
// 用户往上翻（滚轮、触摸、方向键）就停下；回到底部附近再接着跟。内容停止增长后再跟一小会儿，把最后一点带进视野。
// 页面刚打开时不滚：只有内容在增长（active，或 pulse 变化）时才跟。换了看的内容（scope 变化，例如换了一幕）重新开始跟。
import { useEffect, useRef } from "react";

const NEAR_BOTTOM_PX = 96;
const SETTLE_MS = 900;

const gapToBottom = () => document.documentElement.scrollHeight - window.innerHeight - window.scrollY;

export function useFollowLatest({ active, pulse, enabled = true, scope = "" }: { active: boolean; pulse: number; enabled?: boolean; scope?: string }) {
  const following = useRef(true);
  const running = useRef(active && enabled);
  const until = useRef(0);
  const frame = useRef(0);
  const lastPulse = useRef(pulse);
  const lastTop = useRef<number | null>(null);
  useEffect(() => {
    let touchY: number | null = null;
    const stop = () => { following.current = false; };
    const onWheel = (event: WheelEvent) => { if (event.deltaY < 0) stop(); };
    const onKey = (event: KeyboardEvent) => { if (["ArrowUp", "PageUp", "Home"].includes(event.key)) stop(); };
    const onTouchStart = (event: TouchEvent) => { touchY = event.touches.item(0)?.clientY ?? null; };
    const onTouchMove = (event: TouchEvent) => {
      const y = event.touches.item(0)?.clientY;
      if (touchY !== null && y !== undefined && y > touchY + 4) stop();
    };
    const onScroll = () => { if (gapToBottom() <= NEAR_BOTTOM_PX) { following.current = true; lastTop.current = null; } };
    window.addEventListener("wheel", onWheel, { passive: true });
    window.addEventListener("keydown", onKey);
    window.addEventListener("touchstart", onTouchStart, { passive: true });
    window.addEventListener("touchmove", onTouchMove, { passive: true });
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("wheel", onWheel);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("touchstart", onTouchStart);
      window.removeEventListener("touchmove", onTouchMove);
      window.removeEventListener("scroll", onScroll);
      if (frame.current) cancelAnimationFrame(frame.current);
      frame.current = 0;
    };
  }, []);
  useEffect(() => {
    following.current = true;
    lastTop.current = null;
  }, [scope]);
  useEffect(() => {
    running.current = active && enabled;
    const grew = pulse !== lastPulse.current;
    lastPulse.current = pulse;
    if (!enabled || (!active && !grew)) return;
    until.current = Math.max(until.current, performance.now() + SETTLE_MS);
    if (frame.current) return;
    const tick = (now: number) => {
      // 比上次自动滚到的位置靠上：用户拖了滚动条或用别的方式往上翻（内容变短被浏览器夹回时，onScroll 会在到底后接着跟）
      if (lastTop.current !== null && window.scrollY < lastTop.current - 2) following.current = false;
      const gap = gapToBottom();
      if (following.current && gap > 0.5) window.scrollTo({ top: window.scrollY + Math.max(1, gap * 0.16), behavior: "instant" });
      lastTop.current = following.current ? window.scrollY : null;
      frame.current = running.current || now < until.current ? requestAnimationFrame(tick) : 0;
    };
    frame.current = requestAnimationFrame(tick);
  }, [active, pulse, enabled]);
}
