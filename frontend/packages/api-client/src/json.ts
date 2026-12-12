/**
 * The JSON value contract for open payloads: author attributes, editor node attrs,
 * realtime frames and trace messages. The generated API types map JSON to `unknown`;
 * these guards are the boundary that turns `unknown` into the named contract.
 */

/** A JSON object: the open record form shared by attributes, node attrs and payloads. */
export interface JsonObject {
  [key: string]: JsonValue;
}

/**
 * Any JSON value, matching what the server serializes and `JSON.parse` returns.
 * `undefined` is included because editor/attribute objects carry optional and
 * absent keys; like JSON.stringify, exports drop them.
 */
export type JsonValue = string | number | boolean | null | undefined | JsonValue[] | JsonObject;

/** A plain JSON object; arrays and null are not records. */
export function isJsonObject(value: unknown): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isJsonString(value: unknown): value is string {
  return typeof value === "string";
}
