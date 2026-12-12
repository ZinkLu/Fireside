import { createContext, useContext } from "react";

export interface NoticeOptions {
  key?: string;
  duration?: number | "sticky";
  action?: { label: string; onClick: () => void };
}

export interface Notice {
  id: number;
  text: string;
  tone: "info" | "success" | "warning" | "danger";
  options: NoticeOptions;
  exiting?: boolean;
}

export type Notify = (text: string, tone?: Notice["tone"], options?: NoticeOptions) => void;

export const NoticeContext = createContext<{ notify: Notify; dismiss: (key: string) => void }>({
  notify: () => { /* Outside the notice provider. */ },
  dismiss: () => { /* Outside the notice provider. */ },
});

export const useNotices = () => useContext(NoticeContext);
export const useNotify = () => useNotices().notify;
