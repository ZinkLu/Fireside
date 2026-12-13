import assert from "node:assert/strict";
import { globSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { importViolation } from "./fsd.mjs";
import { test } from "node:test";
import { audit } from "./architecture.mjs";

test("workspace imports, public APIs, CSS ownership and reachability", () => {
  assert.deepEqual(audit(), []);
});

test("slice imports go down through public entry points", () => {
  const page = resolve(import.meta.dirname, "../packages/web/src/pages/table/TablePage.tsx");
  assert.equal(importViolation(page, "@/widgets/table"), undefined);
  assert.equal(importViolation(page, "@/widgets/table/TableLayouts"), "bypasses slice entry point");
  assert.equal(importViolation(page, "@/pages/lobby"), "imports a sibling slice");
  const shared = resolve(import.meta.dirname, "../packages/web/src/shared/api/client.ts");
  assert.equal(importViolation(shared, "@tanstack/react-query"), "depends on application state");
});

test("browser scenarios locate product surfaces independently of styling", () => {
  const root = resolve(import.meta.dirname, "../e2e");

  for (const file of globSync("*.ts", { cwd: root })) {
    const source = readFileSync(resolve(root, file), "utf8");
    assert.doesNotMatch(source, /(?:locator|querySelector(?:All)?|closest)\(\s*["'`][^"'\n`]*\.(?:fs-|ed-|authoring-|is-)|\.toHaveClass\(|\[class\*=|contains\(@class/, file);
  }
});
