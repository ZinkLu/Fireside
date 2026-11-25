/**
 * The JSON wire contract for this package. api-client sits below @fireside/domain
 * in the dependency graph and cannot import it, so the JsonObject/JsonValue types
 * are defined here in an isomorphic shape; upper layers may consume either copy.
 */

/** A JSON object: the open record form used by realtime payloads. */
export interface JsonObject {
  [key: string]: JsonValue;
}

/**
 * Any JSON value, matching what the server serializes and `JSON.parse` returns.
 * `undefined` is included because payloads carry optional and absent keys.
 */
export type JsonValue = string | number | boolean | null | undefined | JsonValue[] | JsonObject;

/** A plain JSON object; arrays and null are not records. */
export function isJsonObject(value: JsonValue): value is JsonObject {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** A JSON string value. */
export function isJsonString(value: JsonValue): value is string {
  return typeof value === "string";
}
