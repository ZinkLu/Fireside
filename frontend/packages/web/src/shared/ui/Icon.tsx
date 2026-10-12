import type { CSSProperties } from "react";

const paths = {
  flame: "M12 3c1 5-3 5-3 9 0 2 1 3 3 3-1-3 2-4 2-6 4 3 5 5 5 8a7 7 0 0 1-14 0c0-5 4-8 7-14Z",
  home: "m3 10 9-7 9 7M5 9v12h14V9M9 21v-8h6v8",
  world: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM3 12h18M12 3c5 5 5 13 0 18-5-5-5-13 0-18Z",
  book: "M12 5v16M12 5C9 3 5 3 2 4v15c4-1 7-1 10 2 3-3 6-3 10-2V4c-3-1-7-1-10 1Z",
  archive: "M3 4h18v4H3zM5 8v12h14V8M10 12h4",
  plus: "M12 5v14M5 12h14",
  search: "M17 17l4 4M19 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z",
  arrow: "M5 12h14m-5-5 5 5-5 5",
  external: "M7 17 17 7M9 7h8v8",
  upload: "M12 16V3m-5 5 5-5 5 5M4 15v6h16v-6",
  settings: "M12 8a4 4 0 1 1 0 8 4 4 0 0 1 0-8ZM9 3h6l1 3 3 1 2 5-2 5-3 1-1 3H9l-1-3-3-1-2-5 2-5 3-1Z",
  branch: "M6 3v13a4 4 0 0 0 4 4h8M6 7h7a5 5 0 0 1 5 5v8M4 3h4M16 20h4",
  spark: "m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5Z",
  chevron: "m9 5 7 7-7 7",
  clock: "M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
  menu: "M4 6h16M4 12h16M4 18h16",
  close: "m6 6 12 12M6 18 18 6",
  check: "m5 12 4 4L19 6",
  leaf: "M5 20C2 7 13 3 21 3c0 10-4 18-16 17Zm0 0L17 7",
  play: "m8 5 11 7-11 7Z",
  stop: "M7 7h10v10H7Z",
  voice: "M4 9h3l5-4v14l-5-4H4ZM15.5 9.5a3.5 3.5 0 0 1 0 5M18 7a7 7 0 0 1 0 10",
} as const;
export type IconName = keyof typeof paths;
export function Icon({ name, size = 20, className, style }: { name: IconName; size?: number; className?: string; style?: CSSProperties }) {
  return <svg className={className} style={style} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>;
}
