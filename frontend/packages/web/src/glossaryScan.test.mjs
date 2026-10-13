// V-8a 前端界面禁用词扫描（AC-FE-SHELL-03）：词表直接解析 design/00-foundation/06-glossary.md §7，
// 与后端 fireside_kernel.glossary 同一来源。扫描 web/ui/domain 三包的用户可见字符串
// （字符串字面量 + JSX 文本）。本项目用户文案约定全中文（AGENTS.md），英文技术词只会嵌在
// 中文句子里出现，因此只检查含中文的片段；纯标识符（路由 / 查询键 / 存储键 / SSE 名 / 枚举值）跳过。
// 例外登记（§7）：文件头带 `// glossary-exception:` 的文件允许「模型」（模型选择是配置的一部分）。
// §7.1「弃用的说法」：改名后的旧说法（钥匙、画与音、平行线、书房…）同样扫描，没有例外——改名就要改干净。

import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, "..", "..", "..", "..");
const glossaryPath = join(repoRoot, "design", "00-foundation", "06-glossary.md");

// ---------------------------------------------------------------- 词表：解析 §7 围栏块
function loadTerms() {
  const md = readFileSync(glossaryPath, "utf8");
  const block = md.match(/## 7\. [\s\S]*?```\n([\s\S]*?)```/);
  assert(block, "06-glossary.md §7 词表围栏块缺失");
  const terms = [];
  for (const raw of block[1].split(",")) {
    const term = raw.trim().split(/[（(]/)[0].trim();
    if (term && term !== "好/差") terms.push(term); // 好/差 是语义级判定，不机械扫描
  }
  return terms;
}

// ---------------------------------------------------------------- §7.1 弃用说法：解析表格第一列
function loadRetired() {
  const md = readFileSync(glossaryPath, "utf8");
  const section = md.match(/## 7\.1 [\s\S]*?(?=\n## )/);
  assert(section, "06-glossary.md §7.1 弃用说法表缺失");
  const rows = section[0].split("\n").filter((line) => line.startsWith("| ") && !line.startsWith("| 弃用 ") && !/^\|[-| ]+\|$/.test(line));
  const retired = rows.map((line) => {
    const [term, replacement] = line.split("|").slice(1, 3).map((cell) => cell.trim());
    return { term, replacement };
  });
  assert(retired.length > 0, "§7.1 弃用说法表为空");
  return retired;
}
const retired = loadRetired().map(({ term, replacement }) => ({
  term,
  replacement,
  re: /^[\x20-\x7e]+$/.test(term) ? new RegExp(`(?<![A-Za-z])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?![A-Za-z])`) : null,
}));

const asciiTerms = loadTerms().filter((t) => /^[\x20-\x7e]+$/.test(t));
const cjkTerms = loadTerms().filter((t) => !/^[\x20-\x7e]+$/.test(t));
const termRe = new Map(
  asciiTerms.map((t) => [t, new RegExp(`(?<![a-z])${t.toLowerCase().replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?:es|s|ed|ing)?(?![a-z])`)]),
);
const hasCjk = (s) => /[\u3400-\u9fff]/.test(s);

// ---------------------------------------------------------------- 词法提取：字符串 + JSX 文本
// 手写小扫描器：跳过注释（// 与 /* */），按引号种类正确收字符串，避免正则跨行误吞代码。
function stringChunks(source) {
  const out = [];
  let mode = null; // null | "'" | '"' | "`"
  let comment = null; // null | "line" | "block"
  let buf = "";
  for (let i = 0; i < source.length; i++) {
    const c = source[i];
    const d = source[i + 1];
    if (comment === "line") {
      if (c === "\n") comment = null;
      continue;
    }
    if (comment === "block") {
      if (c === "*" && d === "/") { comment = null; i++; }
      continue;
    }
    if (mode === null) {
      if (c === "/" && d === "/") { comment = "line"; i++; continue; }
      if (c === "/" && d === "*") { comment = "block"; i++; continue; }
      if (c === "'" || c === '"' || c === "`") { mode = c; buf = ""; continue; }
      continue;
    }
    if (c === "\\") { buf += source[i + 1] ?? ""; i++; continue; }
    if (c === mode) { out.push(buf); mode = null; continue; }
    buf += c;
  }
  return out;
}

// JSX 文本：标签之间的内容；排除箭头函数（=> / ->）与代码片段（含 ; 或 => 视为误捕获）。
function jsxChunks(source) {
  const out = [];
  for (const m of source.matchAll(/>([^<>{}]+)</g)) {
    const before = source[m.index - 1] ?? "";
    const text = m[1];
    if (before === "=" || before === "-" || before === ">") continue;
    if (/;|=>|return |const /.test(text)) continue;
    out.push(text);
  }
  return out;
}

function lineOf(source, index) {
  return source.slice(0, index).split("\n").length;
}

// ---------------------------------------------------------------- 扫描
const scanRoots = [
  join(repoRoot, "frontend", "packages", "web", "src"),
  join(repoRoot, "frontend", "packages", "ui", "src"),
  join(repoRoot, "frontend", "packages", "domain", "src"),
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

/** 每个文件里含中文的用户可见片段（插值与内联表达式换成空格）。 */
function* visibleChunks() {
  for (const root of scanRoots) {
    for (const file of walk(root)) {
      const source = readFileSync(file, "utf8");
      const allowModel = source.split("\n").slice(0, 3).some((l) => l.includes("glossary-exception"));
      const chunks = [...stringChunks(source), ...(file.endsWith(".tsx") ? jsxChunks(source) : [])];
      for (const chunk of chunks) {
        // 只检查含中文的片段（用户文案约定全中文）。
        const visible = chunk.replace(/\$\{[\s\S]*?\}/g, " ").replace(/\{[^{}]*\}/g, " ");
        if (!hasCjk(visible)) continue;
        const at = Math.max(0, source.indexOf(chunk));
        yield { where: `${file.replace(repoRoot + "/", "")}:${lineOf(source, at)}`, visible, allowModel };
      }
    }
  }
}

test("V-8a 前端用户可见文案不含 §7 禁用词", () => {
  const violations = [];
  for (const { where, visible, allowModel } of visibleChunks()) {
    const hits = hitsIn(visible, allowModel);
    if (hits.length) violations.push(`${where} [${hits.join(", ")}] ${visible.trim().slice(0, 60)}`);
  }
  assert.deepEqual(violations, [], `界面文案命中禁用词（06-glossary.md §7）：\n${violations.join("\n")}`);
});

test("前端用户可见文案不含 §7.1 弃用的说法", () => {
  const violations = [];
  for (const { where, visible } of visibleChunks()) {
    for (const { term, replacement, re } of retired) {
      if (re ? re.test(visible) : visible.includes(term)) violations.push(`${where} 「${term}」→「${replacement}」 ${visible.trim().slice(0, 60)}`);
    }
  }
  assert.deepEqual(violations, [], `界面文案仍在用已弃用的说法（06-glossary.md §7.1）：\n${violations.join("\n")}`);
});
