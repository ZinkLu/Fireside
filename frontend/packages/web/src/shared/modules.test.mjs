// Check the feature module registry.
// Routes, titles, navigation and settings links derive from their registered module.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const src = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel) => readFileSync(join(src, rel), "utf8");
const { APP_MODULES, GLOBAL_SETTINGS_SECTIONS, appModuleOf } = await import("./modules.ts");

/** Document the reason for each route excluded from navigation. */
const UNLISTED_ROUTES = {
  "/games": "Former recent-games page redirects to the lobby",
  "/play": "Redirects to the game lobby",
  "/join/:token": "Invitation landing page",
  "/play/:gameId": "The GM and players share a standalone table outside the main navigation",
  "*": "Page not found",
};

function routes() {
  return [...read("app/App.tsx").matchAll(/path: "([^"]+)"/g)].flatMap((m) => {
    const p = m[1];

    return p.startsWith("/") || p === "*" ? [p] : [];
  });
}

test("Every App.tsx route belongs to a sidebar module or has a documented reason for exclusion", () => {
  const owned = new Map();

  for (const [key, m] of Object.entries(APP_MODULES)) for (const r of m.routes) {
    assert(!owned.has(r), `Route ${r} belongs to both ${owned.get(r)} and ${key}`);
    owned.set(r, key);
  }

  const top = routes();
  const orphans = top.filter((p) => !owned.has(p) && !(p in UNLISTED_ROUTES));
  assert.deepEqual(orphans, [], `Routes missing from APP_MODULES.routes in shared/modules.ts: ${orphans.join(", ")}`);
  const stale = [...owned.keys(), ...Object.keys(UNLISTED_ROUTES)].filter((p) => !top.includes(p));
  assert.deepEqual(stale, [], `Registered routes missing from App.tsx: ${stale.join(", ")}`);
});

test("Breadcrumbs and active navigation items resolve to the registered module", () => {
  assert.equal(appModuleOf("/"), "home");
  assert.equal(appModuleOf("/games"), "home");
  assert.equal(appModuleOf("/worlds"), "worlds");
  assert.equal(appModuleOf("/worlds/w1"), "worlds");
  assert.equal(appModuleOf("/modules/m1"), "modules");
  assert.equal(appModuleOf("/rules"), "rules");
  assert.equal(appModuleOf("/rules/dnd5e_srd"), "rules");
  assert.equal(appModuleOf("/play"), "home");
  assert.equal(appModuleOf("/play/new/v1"), "home");
  assert.equal(appModuleOf("/settings"), "settings");
});

test("Labels are unique within each navigation menu", () => {
  for (const [name, table] of Object.entries({ APP_MODULES, GLOBAL_SETTINGS_SECTIONS })) {
    const labels = Object.values(table).map((m) => m.label);
    assert.equal(new Set(labels).size, labels.length, `${name} contains duplicate labels: ${labels.join(", ")}`);

    for (const m of Object.values(table)) assert(m.description.trim(), `${name} is missing a description for "${m.label}"`);
  }
});

test("Page titles use registered module labels", () => {
  for (const [key, m] of Object.entries(APP_MODULES)) {
    if (!("page" in m)) continue;
    assert(existsSync(join(src, m.page)), `APP_MODULES.${key}.page points to missing file ${m.page}`);
    const source = read(m.page);
    assert(source.includes(`APP_MODULES.${key}.label`), `${m.page} must use APP_MODULES.${key}.label for its title`);
  }
});

test("The settings page renders exactly the registered sections", () => {
  const global = read("pages/settings/GlobalSettingsPage.tsx");
  // The section record is exhaustive at type-check time.
  assert(global.includes("const SECTION_VIEWS: Record<Section,"), "The settings page must render sections using SECTION_VIEWS: Record<Section, ...>");

  for (const key of Object.keys(GLOBAL_SETTINGS_SECTIONS)) assert(new RegExp(`\\b${key}: `).test(global.slice(global.indexOf("SECTION_VIEWS"))), `The settings page does not render section ${key}`);
  assert(global.includes("sectionItems(GLOBAL_SETTINGS_SECTIONS)"), "Settings navigation must use GLOBAL_SETTINGS_SECTIONS");
});

test("Navigation shells read labels from the module registry", () => {
  for (const file of ["app/AppShell.tsx", "widgets/AgentOrb.tsx"]) {
    assert(read(file).includes('from "../shared/modules"'), `${file} must read navigation labels from shared/modules`);
  }
});

function* sources(dir) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);

    if (statSync(p).isDirectory()) yield* sources(p);
    else if (/\.(ts|tsx)$/.test(p) && !p.endsWith("shared/modules.ts")) yield p;
  }
}

test("Settings section links use globalSettingsPath", () => {
  const hits = [];

  for (const file of sources(src)) {
    const text = readFileSync(file, "utf8");

    if (/["'`][^"'`]*\?section=/.test(text)) hits.push(file.replace(`${src}/`, ""));
  }

  assert.deepEqual(hits, [], `Files with hardcoded settings section links: ${hits.join(", ")}`);
});
