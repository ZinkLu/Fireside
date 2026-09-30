export interface ReminderItem {
  id: string;
  text: string;
  source: string; // 如"第 7 幕确立" / "世界设定"
}

export interface ReminderListProps {
  items: ReminderItem[];
}

/** 事前关联提醒（PRD §9.3）：本幕同场的人之间已有什么设定——人类 GM 可能忘了，提醒让它一定被感受到。 */
export function ReminderList({ items }: ReminderListProps) {
  if (items.length === 0) return null;
  return (
    <div className="reminders">
      <span className="reminders-title">同场提醒</span>
      <ul>
        {items.map((r) => (
          <li key={r.id}>
            {r.text}
            <span className="dim">（{r.source}）</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
