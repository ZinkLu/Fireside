import { isJsonObject, type JsonValue } from "@fireside/api-client/json";

export { isJsonObject, type JsonObject, type JsonValue } from "@fireside/api-client/json";

export function isString(value: unknown): value is string {
  return typeof value === "string";
}

export function isNumber(value: unknown): value is number {
  return typeof value === "number";
}

export function isBoolean(value: unknown): value is boolean {
  return typeof value === "boolean";
}

/** Full recursive validation for payloads whose provenance is not already JSON. */
export function isJsonValue(value: unknown): value is JsonValue {
  if (isString(value) || isNumber(value) || isBoolean(value) || value === null) return true;

  if (Array.isArray(value)) return value.every(isJsonValue);

  return isJsonObject(value) && Object.values(value).every(isJsonValue);
}
