import { createContext, useContext } from "react";

export interface Notice {
  id: number;
  text: string;
  tone: "info" | "danger";
}

export type Notify = (text: string, tone?: Notice["tone"]) => void;

export const NoticeContext = createContext<Notify>(() => {
  // 没有 NoticeProvider 时静默丢弃提示。
});

export const useNotify = () => useContext(NoticeContext);
