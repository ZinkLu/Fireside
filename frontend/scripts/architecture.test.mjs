import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { audit } from "./architecture.mjs";

test("workspace imports, public APIs, CSS ownership and reachability", () => {
  const remaining = JSON.parse(readFileSync(new URL("./architecture-migration.json", import.meta.url), "utf8"));
  assert.deepEqual(audit(), remaining);
});
