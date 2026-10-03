import { Banner, Button } from "@fireside/ui";
import { useCallback, useState, type ReactNode } from "react";
import { NoticeContext, type Notice } from "./notice";

let seq = 0;

/** 极简提示条（Toast 的无样式替代）：最近 3 条，可关。 */
export function NoticeProvider({ children }: { children: ReactNode }) {
  const [list, setList] = useState<Notice[]>([]);
  const notify = useCallback((text: string, tone: Notice["tone"] = "info") => {
    seq += 1;
    const id = seq;
    setList((l) => (l.some((n) => n.text === text) ? l : [...l.slice(-2), { id, text, tone }]));
    setTimeout(() => { setList((l) => l.filter((n) => n.id !== id)); }, 8000);
  }, []);
  return (
    <NoticeContext.Provider value={notify}>
      <div className="notice-stack" aria-label="操作反馈">{list.map((n) => (
        <Banner
          key={n.id}
          tone={n.tone}
          action={
            <Button type="button" onClick={() => { setList((l) => l.filter((x) => x.id !== n.id)); }}>
              知道了
            </Button>
          }
        >
          {n.text}
        </Banner>
      ))}</div>
      {children}
    </NoticeContext.Provider>
  );
}
