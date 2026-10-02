import { Banner } from "@fireside/ui";
import { createContext, useCallback, useContext, useState, type ReactNode } from "react";

interface Notice {
  id: number;
  text: string;
  tone: "info" | "danger";
}
const NoticeContext = createContext<(text: string, tone?: Notice["tone"]) => void>(() => {});

let seq = 0;

/** 极简提示条（Toast 的无样式替代）：最近 3 条，可关。 */
export function NoticeProvider({ children }: { children: ReactNode }) {
  const [list, setList] = useState<Notice[]>([]);
  const notify = useCallback((text: string, tone: Notice["tone"] = "info") => {
    seq += 1;
    const id = seq;
    setList((l) => (l.some((n) => n.text === text) ? l : [...l.slice(-2), { id, text, tone }]));
    setTimeout(() => setList((l) => l.filter((n) => n.id !== id)), 8000);
  }, []);
  return (
    <NoticeContext.Provider value={notify}>
      {list.map((n) => (
        <Banner
          key={n.id}
          tone={n.tone}
          action={
            <button type="button" onClick={() => setList((l) => l.filter((x) => x.id !== n.id))}>
              知道了
            </button>
          }
        >
          {n.text}
        </Banner>
      ))}
      {children}
    </NoticeContext.Provider>
  );
}

export const useNotify = () => useContext(NoticeContext);
