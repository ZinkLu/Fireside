export type MockDocType = string;

export interface MockTypeSpec {
  readonly value: string;
  readonly label: string;
  readonly icon: "file" | "box" | "user" | "target" | "lock";
  readonly body?: string;
  readonly properties?: readonly MockDocProperty[];
}

export const MOCK_BASE_TYPES: readonly MockTypeSpec[] = [
  { value: "text", label: "正文", icon: "file" },
  { value: "character", label: "人物", icon: "user" },
  { value: "item", label: "物件", icon: "box" },
];

export const MOCK_EQUIPMENT_TYPES: readonly MockTypeSpec[] = [
  ...MOCK_BASE_TYPES,
  { value: "weapon", label: "武器", icon: "target", properties: [{ key: "damage_dice", value: "" }] },
  { value: "armor", label: "护甲", icon: "lock" },
  { value: "spell", label: "法术", icon: "file" },
];

export interface MockDocProperty {
  readonly key: string;
  readonly value: string;
}

export interface MockModuleFile {
  readonly id: string;
  readonly kind: "folder" | "file";
  readonly name: string;
  /** A null parent places an item at the module root. Siblings follow array order. */
  readonly parent_id: string | null;
  readonly doc_type?: MockDocType;
  /** Structured properties from the document front matter. */
  readonly attributes?: Readonly<Record<string, string | number | boolean>>;
  /** Whether a human or AI can play this character. */
  readonly seat?: "player" | "npc";
  readonly body_markdown?: string;
  readonly summary?: string;
  readonly updatedLabel?: string;
}
