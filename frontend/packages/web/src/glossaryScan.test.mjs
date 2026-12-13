// Check display strings in the application, components, domain presentation, and design previews.
import ts from "typescript";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, "..", "..", "..", "..");
const glossaryPath = join(here, "shared", "i18n", "glossary.json");
const { forbidden: terms, retired: replacements, allowedCompounds } = JSON.parse(readFileSync(glossaryPath, "utf8"));

const retired = Object.entries(replacements).map(([term, replacement]) => ({
  term,
  replacement,
  re: /^[\x20-\x7e]+$/.test(term) ? new RegExp(`(?<![A-Za-z])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![A-Za-z])`) : null,
}));

const asciiTerms = terms.filter((t) => /^[\x20-\x7e]+$/.test(t));
const cjkTerms = terms.filter((t) => !/^[\x20-\x7e]+$/.test(t));

const termRe = new Map(
  asciiTerms.map((t) => [t, new RegExp(`(?<![a-z])${t.toLowerCase().replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?:es|s|ed|ing)?(?![a-z])`)]),
);

const hasCjk = (s) => /[\u3400-\u9fff]/.test(s);

const visibleNames = new Set(["aria-label", "aria-description", "label", "placeholder", "title", "alt", "hint", "description", "message"]);

function* chunks(file, source) {
  const ast = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true);
  const hits = [];

  function visit(node) {
    let visible;

    if (ts.isJsxText(node)) visible = node.text;
    else if (ts.isStringLiteralLike(node) || ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node)) {
      const parent = node.parent;
      const caption = (ts.isJsxAttribute(parent) || ts.isPropertyAssignment(parent)) && visibleNames.has(parent.name.getText(ast));

      if (hasCjk(node.text) || caption || ts.isJsxExpression(parent)) visible = node.text;
    }

    if (visible?.trim()) hits.push({visible, line: ast.getLineAndCharacterOfPosition(node.getStart(ast)).line + 1});
    ts.forEachChild(node, visit);
  }

  visit(ast);
  yield* hits;
}

const scanRoots = [
  join(repoRoot, "frontend", "packages", "web", "src"),
  join(repoRoot, "frontend", "packages", "ui", "src"),
  join(repoRoot, "frontend", "packages", "editor", "src"),
  join(repoRoot, "frontend", "packages", "play-ui", "src"),
  join(repoRoot, "frontend", "packages", "domain", "src"),
  join(repoRoot, "frontend", "packages", "design", "src"),
];

function* walk(dir) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);

    if (statSync(p).isDirectory()) yield* walk(p);
    else if (/\.(ts|tsx)$/.test(p) && !p.endsWith(".d.ts")) yield p;
  }
}

function hitsIn(text, allowModel) {
  const hits = [];
  const low = text.toLowerCase();

  for (const [term, re] of termRe) {
    if (term === "模型" && allowModel) continue;

    if (re.test(low)) hits.push(term);
  }

  for (const term of cjkTerms) {
    if (term === "模型" && allowModel) continue;

    if (text.includes(term)) hits.push(term);
  }

  return hits;
}

/** Extract user-visible Chinese text, ignoring template substitutions and inline expressions. */
function* visibleChunks() {
  for (const root of scanRoots) {
    for (const file of walk(root)) {
      const source = readFileSync(file, "utf8");
      const allowModel = source.split("\n").slice(0, 3).some((l) => l.includes("glossary-exception"));

      for (const {visible, line} of chunks(file, source)) {
        yield { where: `${file.replace(repoRoot + "/", "")}:${line}`, visible, allowModel };
      }
    }
  }
}

test("User-facing text uses no forbidden glossary terms", () => {
  const violations = [];

  for (const { where, visible, allowModel } of visibleChunks()) {
    const hits = hitsIn(visible, allowModel);

    if (hits.length) violations.push(`${where} [${hits.join(", ")}] ${visible.trim().slice(0, 60)}`);
  }

  assert.deepEqual(violations, [], `Forbidden terms in UI text:\n${violations.join("\n")}`);
});

test("User-facing text uses no retired glossary terms", () => {
  const violations = [];

  for (const { where, visible } of visibleChunks()) {
    for (const { term, replacement, re } of retired) {
      const text = (allowedCompounds[term] ?? []).reduce((rest, phrase) => rest.replaceAll(phrase, ""), visible);

      if (re ? re.test(text) : text.includes(term)) violations.push(`${where} "${term}" -> "${replacement}" ${visible.trim().slice(0, 60)}`);
    }
  }

  assert.deepEqual(violations, [], `Retired terms in UI text:\n${violations.join("\n")}`);
});
