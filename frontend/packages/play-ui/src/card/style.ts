import { generate, parse, walk, lexer, type CssNode } from "css-tree";
import { isString } from "@fireside/domain/json";
import type { CSSProperties } from "react";
import schema from "../../../../../backend/libs/fireside-docs/src/fireside_docs/table-ui-schema.json" with { type: "json" };

export { schema };

const properties: Record<string, string> = schema.properties;
const ranges: Record<string, Partial<Record<string, number[]>>> = schema.ranges;
const patterns: Record<string, string> = schema.patterns;
const lists: Record<string, string> = schema.lists;
const shadows: Record<string, string[]> = schema.shadows;
const layers: Record<string, number> = schema.layers;

const fonts = new Map(
  Object.entries({
    sans: "var(--font-sans)",
    serif: '"Songti SC","Noto Serif CJK SC",serif',
    mono: "var(--font-mono)",
    display: "var(--font-display)",
  }),
);

function matches(pattern: string, value: string) {
  return new RegExp("^(?:" + pattern + ")$").test(value);
}

function bounded(kind: string, value: string) {
  const match = /^(-?(?:[0-9]*[.])?[0-9]+)(px|em|rem|%)?$/.exec(value);

  if (!match) return false;
  const units = ranges[kind];
  const unit = match.at(2) ?? (value === "0" && !units[""] ? "px" : "");
  const bounds = units[unit];

  return Boolean(bounds && Number(match[1]) >= bounds[0] && Number(match[1]) <= bounds[1]);
}

export function accepts(kind: string, value: string): boolean {
  if (kind === "corner" && /^(50%|999px)$/.test(value)) return true;

  if (Object.hasOwn(ranges, kind)) return bounded(kind, value);
  const parts = value.split(" ");

  if (lists[kind]) return parts.length <= 4 && parts.every((part) => accepts(lists[kind], part));

  if (kind === "border") return parts.every((part) => ["width", "lineStyle", "color"].some((k) => accepts(k, part)));

  if (Object.hasOwn(shadows, kind)) {
    if (value === "none") return true;
    const groups = value.split(",");

    return (
      groups.length <= layers[kind] &&
      groups.every((group) => {
        const sizes = group
          .trim()
          .split(" ")
          .filter((v) => !(kind === "box" && v === "inset") && !accepts("color", v));

        return (
          sizes.length >= 2 &&
          sizes.length <= shadows[kind].length &&
          sizes.every((v, i) => bounded(shadows[kind][i], v))
        );
      })
    );
  }

  if (schema.backgrounds.includes(kind)) {
    return value.split(",").every((layer) =>
      layer
        .trim()
        .split(" ")
        .every((part) =>
          kind === "background"
            ? part === "/" || ["position", "size", "repeat", "image", "color"].some((k) => accepts(k, part))
            : matches(patterns[kind], part),
        ),
    );
  }

  return matches(patterns[kind] ?? kind, value);
}

function allowedFunction(name: string) {
  return (
    matches(schema.gradient, name) ||
    matches(schema.colorFunctions, name) ||
    name === "color-mix" ||
    schema.filters.includes(name)
  );
}

function token(node: CssNode) {
  if (node.type === "Url") return "IMAGE";

  if (node.type !== "Function") return generate(node).toLowerCase();

  if (schema.filters.includes(node.name))
    return bounded(node.name, generate(node.children.first ?? node)) ? "FILTER" : "invalid";

  return matches(schema.gradient, node.name) ? "IMAGE" : "COLOR";
}

function safeValue(property: string, kind: string, value: CssNode) {
  if (value.type !== "Value") return false;
  const rejected: CssNode[] = [];
  walk(value, (node) => {
    if (node.type === "Function" && !allowedFunction(node.name)) rejected.push(node);

    if (node.type === "Url" && !/^asset:[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(node.value)) rejected.push(node);

    if (node.type === "Raw" || node.type === "String") rejected.push(node);
  });

  if (rejected.length) return false;
  const tokens = value.children.toArray().map(token).join(" ");

  return accepts(kind, tokens) && Boolean(lexer.matchProperty(property, value).matched);
}

/** Parse once. A stale or unsupported declaration cannot take down sibling declarations. */
export function cardStyle(source: string): CSSProperties {
  const entries: [string, string][] = [];

  if (!source) return {};

  try {
    const ast = parse(source, { context: "declarationList", positions: true });

    if (ast.type !== "DeclarationList") return {};
    ast.children.forEach((decl) => {
      if (decl.type !== "Declaration" || decl.important || !Object.hasOwn(properties, decl.property)) return;
      const raw = source.slice(decl.loc?.start.offset, decl.loc?.end.offset);

      if (raw.includes("\\") || raw.includes("/*") || raw.split("(").length !== raw.split(")").length) return;

      if (!safeValue(decl.property, properties[decl.property], decl.value)) return;
      const name = decl.property.replace(/-([a-z])/g, (_, letter: string) => letter.toUpperCase());
      const val = generate(decl.value);
      entries.push([name, name === "fontFamily" ? (fonts.get(val) ?? "inherit") : val]);
    });
  } catch {
    return {};
  }

  return Object.fromEntries(entries);
}

export function resolveAssets(style: CSSProperties, assets: Readonly<Record<string, string>>) {
  const resolved: [string, string][] = [];

  for (const [name, value] of Object.entries(style)) {
    if (!isString(value)) continue;
    const missing: string[] = [];

    const css = value.replace(/url\((["']?)asset:([A-Za-z0-9_-]+)\1\)/g, (_match, _quote, alias: string) => {
      if (!Object.hasOwn(assets, alias)) missing.push(alias);

      return 'url("' + encodeURI(assets[alias] ?? "") + '")';
    });

    if (!missing.length) resolved.push([name, css]);
  }

  return Object.fromEntries(resolved);
}
