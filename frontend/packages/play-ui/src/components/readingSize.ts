export type TableReadSize = "sm" | "md" | "lg";

export const TABLE_READ_SIZE_OPTIONS: readonly { readonly value: TableReadSize; readonly label: string }[] = [
  { value: "sm", label: "紧凑" },
  { value: "md", label: "标准" },
  { value: "lg", label: "宽松" },
];
