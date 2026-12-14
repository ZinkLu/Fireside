import { existsSync, globSync, readFileSync } from "node:fs";
import { dirname, relative, resolve } from "node:path";
import ts from "typescript";
import { importViolation } from "./fsd.mjs";

const root = resolve(import.meta.dirname, "..");
const read = path => readFileSync(resolve(root, path), "utf8");
const names = globSync("packages/*/package.json", { cwd: root });
const packages = new Map(names.map(path => [path.split("/")[1], JSON.parse(read(path))]));

const packageDependencies = {
  "api-client": [], theme: [], domain: ["api-client"], "dice-stage": ["theme"],
  ui: ["theme"],
  "play-ui": ["theme", "domain", "ui", "dice-stage"],
  editor: ["theme", "domain", "api-client", "ui"],
  web: ["api-client", "domain", "theme", "ui", "editor", "play-ui"],
  design: ["domain", "theme", "ui", "editor", "play-ui"],
};

const relativeFile = path => relative(root, path);
const sources = globSync("packages/*/src/**/*.{ts,tsx,mjs,css}", { cwd: root }).sort();
const sourceFiles = new Set(sources);
const packagesOf = path => path.split("/")[1];

function edges(file, text) {
  if (file.endsWith(".css")) return Array.from(text.matchAll(/@import\s+["']([^"']+)["']/g), match => ({ path: match[1] }));
  const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, false, file.endsWith("tsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const result = [];

  function visit(node) {
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
      const path = node.moduleSpecifier?.text;

      if (path) result.push({ path, names: node.importClause?.namedBindings?.elements?.map(e => (e.propertyName ?? e.name).text) });
    } else if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword && ts.isStringLiteral(node.arguments[0])) {
      result.push({ path: node.arguments[0].text });
    }

    ts.forEachChild(node, visit);
  }

  visit(source);

  return result;
}

function targetFile(file, path) {
  let base;

  if (path.startsWith(".")) base = resolve(root, dirname(file), path);
  else if (path.startsWith("#shared/")) base = resolve(root, "packages/web/src", path.slice(1));
  else if (path.startsWith("@/")) base = resolve(root, "packages/web/src", path.slice(2));
  else if (path.startsWith("@fireside/")) {
    const [, name, ...sub] = path.split("/");
    const pkg = packages.get(name);
    const entry = pkg?.exports?.[sub.length ? "./" + sub.join("/") : "."] ?? (!sub.length && pkg?.main);

    if (entry) base = resolve(root, "packages", name, entry);
  }

  if (!base) return;

  return [base, base + ".ts", base + ".tsx", resolve(base, "index.ts")].find(candidate => {
    const rel = relativeFile(candidate);

    return (sourceFiles.has(rel) || (!rel.includes("/src/") && existsSync(candidate))) && /\.(?:tsx?|css|mjs)$/.test(candidate);
  });
}

export function audit() {
  const problems = new Set();
  const reached = new Set();
  const graph = new Map();
  const incomingNames = new Map();
  const sliceUses = new Map();
  const texts = new Map(sources.map(file => [file, read(file)]));
  const classWords = name => new Set([...texts].filter(([file]) => packagesOf(file) === name && file.endsWith(".tsx")).flatMap(([, body]) => body.match(/[a-z][\w-]*-[\w-]+/g) ?? []));
  const web = classWords("web");
  const ui = classWords("ui");
  const playUi = classWords("play-ui");
  const primitiveUtilities = new Set(["fs-kbd", "fs-sr"]);

  for (const [name, pkg] of packages) {
    for (const dep of Object.keys({ ...pkg.dependencies, ...pkg.peerDependencies, ...pkg.devDependencies })) {
      if (dep.startsWith("@fireside/") && !packageDependencies[name]?.includes(dep.slice("@fireside/".length))) problems.add(name + " depends on " + dep);
    }
  }

  for (const [file, text] of texts) {
    const owner = packagesOf(file);
    const outgoing = [];
    graph.set(file, outgoing);

    for (const { path, names } of edges(file, text)) {
      const target = targetFile(file, path);

      if (target) {
        const path = relativeFile(target);
        outgoing.push(path);

        if (names && /^packages\/web\/src\/(entities|features|widgets)\/[^/]+\/index\.ts$/.test(path)) {
          const used = sliceUses.get(path) ?? new Set();
          names.forEach(name => used.add(name));
          sliceUses.set(path, used);
        }
      }

      if (path === "loro-crdt" && owner !== "editor") problems.add(file + " accesses editor-owned Loro");

      if ((path === "three" || path.startsWith("three/")) && owner !== "dice-stage") problems.add(file + " accesses dice-stage-owned Three.js");

      if (/^@fireside\/[^/]+\/src\//.test(path) || (path.startsWith(".") && target && packagesOf(relativeFile(target)) !== owner))
        problems.add(file + " imports private module " + path);

      if (path.startsWith("@fireside/")) {
        const pkgName = path.split("/").slice(0, 2).join("/");
        const pkg = packages.get(owner);
        const entry = path.slice(pkgName.length + 1);

        if (entry && !packages.get(pkgName.slice("@fireside/".length))?.exports?.["./" + entry]) problems.add(file + " imports unpublished path " + path);

        if (pkgName !== pkg.name && !pkg.dependencies?.[pkgName] && !pkg.devDependencies?.[pkgName]) problems.add(file + " has undeclared dependency " + pkgName);

        if (names) {
          const used = incomingNames.get(path) ?? new Set();
          names.forEach(name => used.add(name));
          incomingNames.set(path, used);
        }
      }

      if (owner === "web" && !file.endsWith(".mjs") && !path.endsWith(".css")) {
        const violation = importViolation(resolve(root, file), path);

        if (violation) problems.add(file + " " + violation + " " + path);
      }
    }

    if (/packages\/web\/src\/(pages|widgets)\//.test(file) && /(?:\.(?:GET|POST|PUT|DELETE|PATCH|upload|blob)(?:<|\()|\bfetch\()/.test(text) && !file.endsWith(".mjs")) problems.add(file + " issues HTTP requests");

    if (!file.endsWith(".css") || !["web", "ui", "play-ui"].includes(owner)) continue;
    const selectors = text.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{/g);

    for (const [, selector] of selectors) for (const [, cls] of selector.matchAll(/\.([a-z][\w-]*)/g)) {
      if (owner === "ui" && web.has(cls) && !ui.has(cls) && !primitiveUtilities.has(cls) && !ui.has(cls.split("--")[0]) && !cls.startsWith("is-")) problems.add(file + " styles web class ." + cls);

      if (owner === "play-ui" && web.has(cls) && !playUi.has(cls) && !ui.has(cls) && !playUi.has(cls.split("--")[0]) && !ui.has(cls.split("--")[0]) && !cls.startsWith("fs-") && !cls.startsWith("is-")) problems.add(file + " styles web class ." + cls);

      if (owner === "web" && (ui.has(cls) || playUi.has(cls)) && cls.startsWith("fs-")) problems.add(file + " styles UI class ." + cls);
    }
  }

  function visit(file) {
    if (reached.has(file)) return;
    reached.add(file);
    graph.get(file)?.forEach(visit);
  }

  for (const [name, pkg] of packages) {
    for (const path of Object.values(pkg.exports ?? {})) visit(relativeFile(resolve(root, "packages", name, path)));
  }

  for (const file of sources) if (/(?:\/main\.tsx|\.test\.mjs|\.typecheck\.ts|\.d\.ts)$/.test(file)) visit(file);

  for (const file of sources) {
    if (!reached.has(file) && /\.(?:tsx?|css)$/.test(file)) problems.add(file + " is unreachable");
  }

  // Private workspace package barrels and FSD slice APIs expose values consumed by a downstream module.
  const checkedBarrels = new Map(sliceUses);

  for (const name of ["ui", "play-ui", "dice-stage", "editor"]) {
    checkedBarrels.set("packages/" + name + "/src/index.ts", incomingNames.get("@fireside/" + name) ?? new Set());
  }

  for (const [file, used] of checkedBarrels) {
    if (!texts.has(file)) continue;
    const barrel = ts.createSourceFile(file, texts.get(file), ts.ScriptTarget.Latest);

    for (const node of barrel.statements) {
      if (!ts.isExportDeclaration(node) || node.isTypeOnly || !node.exportClause || !ts.isNamedExports(node.exportClause)) continue;

      for (const item of node.exportClause.elements) if (!item.isTypeOnly && !used.has(item.name.text)) problems.add(file + " exports unused value " + item.name.text);
    }
  }

  return [...problems].sort();
}
