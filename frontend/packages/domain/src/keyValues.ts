/**
 * Author-named key-value records: a page's free attributes and a character's stats.
 * Only own keys count, and records are rebuilt from entries, never assigned through `record[key]`:
 * names such as `constructor` or `__proto__` are ordinary names, never inherited or prototype writes.
 */

import type { JsonValue } from "./json";

// JSON discriminators stay local: node --test imports this module directly, and
// directly tested modules keep runtime self-containment (type-only imports only).
const isString = (value: JsonValue | undefined): value is string => typeof value === "string";
const isNumber = (value: JsonValue | undefined): value is number => typeof value === "number";
const isBoolean = (value: JsonValue | undefined): value is boolean => typeof value === "boolean";

/** Why a name cannot be used, or null. `current` is the name of the row being renamed. */
export function keyNameProblem<V>(record: Readonly<Record<string, V>>, name: string, noun: string, current: string | null = null): string | null {
  const clean = name.trim();

  if (!clean) return `${noun}名称不能为空`;

  return clean !== current && Object.hasOwn(record, clean) ? `已有名为「${clean}」的${noun}` : null;
}

/** Set one value. An existing key keeps its place; a new key goes last. Other keys and values are untouched. */
export function withKeyValue<V>(record: Readonly<Record<string, V>>, key: string, value: V): Record<string, V> {
  const entries = Object.entries(record);

  return Object.fromEntries(Object.hasOwn(record, key) ? entries.map(([name, current]) => [name, name === key ? value : current]) : [...entries, [key, value]]);
}

export function withoutKey<V>(record: Readonly<Record<string, V>>, key: string): Record<string, V> {
  return Object.fromEntries(Object.entries(record).filter(([name]) => name !== key));
}

/**
 * Rename in place, keeping the value. The new name is trimmed; null when it is empty, already taken
 * or `from` is not a key. (JavaScript lists integer-like names such as "10" first, wherever they were.)
 */
export function renameKey<V>(record: Readonly<Record<string, V>>, from: string, to: string): Record<string, V> | null {
  const clean = to.trim();

  if (!Object.hasOwn(record, from) || keyNameProblem(record, clean, "", from)) return null;

  return Object.fromEntries(Object.entries(record).map(([name, value]) => [name === from ? clean : name, value]));
}

/** The JSON kind of an attribute value. Text stays text even when it reads like a number or a yes/no. */
export type AttributeKind = "text" | "number" | "boolean" | "empty" | "list" | "object";

/** The kinds an author edits in place; the others are kept as they are. */
export type EditableAttributeKind = Extract<AttributeKind, "text" | "number" | "boolean">;

export const attributeKindLabels: Readonly<Record<AttributeKind, string>> = {
  text: "文本", number: "数字", boolean: "是/否", empty: "空值", list: "列表", object: "对象",
};

export function attributeKind(value: JsonValue | undefined): AttributeKind {
  if (isString(value)) return "text";

  if (isNumber(value)) return "number";

  if (isBoolean(value)) return "boolean";

  if (Array.isArray(value)) return "list";

  return value === null || value === undefined ? "empty" : "object";
}

export function isEditableAttribute(value: unknown): value is string | number | boolean {
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean";
}

/** Read-only text for any attribute value. */
export function attributeText(value: JsonValue | undefined): string {
  if (isString(value)) return value;

  if (isBoolean(value)) return value ? "是" : "否";

  return value === undefined ? "" : JSON.stringify(value);
}

const FULL_WIDTH_DIGIT = /[０-９]/g;
const NUMBER = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;

/**
 * A finite number typed by the author, or null while the text is not one yet ("", "-", ".", "1e").
 * Full-width digits and signs, and the ideographic full stop a Chinese input method types for ".", read as ASCII.
 */
export function parseAttributeNumber(text: string): number | null {
  const clean = text.trim()
    .replace(FULL_WIDTH_DIGIT, (digit) => String.fromCharCode(digit.charCodeAt(0) - 0xfee0))
    .replace(/[．。]/g, ".").replace(/－/g, "-").replace(/＋/g, "+");

  if (!NUMBER.test(clean)) return null;
  const value = Number(clean);

  // JSON has no negative zero; keep what the field shows after saving.
  return Number.isFinite(value) ? value === 0 ? 0 : value : null;
}
