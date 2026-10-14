import { Drawer } from "@fireside/ui";
import type { ReactNode } from "react";

export function ActToolsDrawer({ open, onClose, title, progress, direction, reminders, narration, conversations, destructive }: {
  open: boolean; onClose: () => void; title: string;
  progress: ReactNode; direction: ReactNode; reminders: ReactNode; narration: ReactNode; conversations: ReactNode; destructive: ReactNode;
}) {
  return <Drawer open={open} onClose={onClose} title={`本幕工具 · ${title}`}>
    <div className="act-tools">
      <section className="act-tools-progress"><h3>本幕进度</h3>{progress}</section>
      <section><h3>方向</h3>{direction}</section>
      <section><h3>提醒</h3>{reminders}</section>
      <section><h3>旁白</h3>{narration}</section>
      <section><h3>私下对话</h3>{conversations}</section>
      <section className="act-tools-destructive"><h3>重推或弃掉</h3>{destructive}</section>
    </div>
  </Drawer>;
}
