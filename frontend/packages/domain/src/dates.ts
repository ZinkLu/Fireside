const startOfDay = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();

/** Show the time for today and yesterday, month and day within the year, and a full date for earlier years. */
export function formatWhen(value: string | number | Date, now: Date = new Date()): string {
  const date = new Date(value);
  const days = Math.round((startOfDay(now) - startOfDay(date)) / 86_400_000);
  const minute = `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;

  if (days === 0) return `今天 ${minute}`;

  if (days === 1) return `昨天 ${minute}`;
  const day = `${String(date.getMonth() + 1)} 月 ${String(date.getDate())} 日`;

  return date.getFullYear() === now.getFullYear() ? day : `${String(date.getFullYear())} 年 ${day}`;
}
