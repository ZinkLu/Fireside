import { Parser } from "htmlparser2";
import type { CSSProperties } from "react";
import { accepts, cardStyle, schema } from "./style.ts";

export interface CardNode {
  tag: string;
  attrs: Partial<Record<string, string>>;
  style: CSSProperties;
  children: CardNode[];
  text: string;
}

const tags: Record<string, Record<string, string>> = schema.tags;
const required: Record<string, string[]> = schema.required;
const limits = schema.limits;

function invalid(): never {
  throw new Error("Invalid character card");
}

function attribute(kind: string, value: string) {
  if (kind === "@key") return Boolean(value.trim());

  if (kind === "@string") return true;

  if (kind === "@color") return !/[;{}]/.test(value) && Boolean(cardStyle("color:" + value).color);

  if (kind === "@gap") return accepts("gap", value.endsWith("px") ? value : value + "px");

  if (kind === "@ratio") {
    if (!/^(?:\d*\.)?\d+:(?:\d*\.)?\d+$/.test(value)) return false;
    const [w, h] = value.split(":").map(Number);

    return w / h >= limits.ratio[0] && w / h <= limits.ratio[1];
  }

  return kind.split("|").includes(value);
}

function validateNode(tag: string, attrs: Record<string, string>, parent?: CardNode) {
  if (!Object.hasOwn(tags, tag) || (tag === schema.root) !== !parent) invalid();

  if (parent && !(parent.tag === "frame" ? schema.frameChildren.includes(tag) : schema.containers.includes(parent.tag)))
    invalid();

  for (const name of required[tag] ?? []) if (!Object.hasOwn(attrs, name)) invalid();

  for (const [key, value] of Object.entries(attrs)) {
    if (key === "style") continue;

    if (parent?.tag === "frame" && schema.anchors.includes(key)) {
      if (!/^(?:\d*\.)?\d+%$/.test(value) || parseFloat(value) > 100) invalid();
    } else if (!Object.hasOwn(tags[tag], key) || !attribute(tags[tag][key], value)) invalid();
  }

  if (
    (parseFloat(attrs.x) || 0) + (parseFloat(attrs.w) || 0) > 100 ||
    (parseFloat(attrs.y) || 0) + (parseFloat(attrs.h) || 0) > 100
  )
    invalid();
}

/** htmlparser2 recovers incomplete input. Reject implied closes (except explicit empty elements). */
export function parseCard(xml: string): CardNode | null {
  if (new TextEncoder().encode(xml).length > limits.bytes || /<!|<\?/.test(xml)) return null;

  if (/&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[\da-fA-F]+);)/.test(xml)) return null;
  const stack: CardNode[] = [];
  const roots: CardNode[] = [];
  const names = new Set<string>();
  let count = 0;
  // Count explicit end tags as htmlparser2 silently ignores unmatched closing tags.
  let closes = 0;
  const seen = new Set<string>();
  let closedAt = 0;

  try {
    const parser = new Parser(
      {
        onattribute(name, _value, quote) {
          if (!quote || names.has(name)) invalid();
          names.add(name);
        },
        onopentag(tag, attrs) {
          if (++count > limits.nodes || stack.length >= limits.depth || names.size !== Object.keys(attrs).length)
            invalid();
          names.clear();
          const parent = stack.at(-1);
          validateNode(tag, attrs, parent);
          const node: CardNode = { tag, attrs, children: [], style: cardStyle(attrs.style), text: "" };

          seen.add(tag);
          (parent?.children ?? roots).push(node);
          stack.push(node);
        },
        onclosetag(tag, implied) {
          const node = stack.pop();

          if (node?.tag !== tag || (implied && !xml.slice(parser.startIndex, parser.endIndex + 1).endsWith("/>")))
            invalid();

          if (!implied) {
            closes++;

            if (
              xml
                .slice(parser.startIndex, parser.endIndex + 1)
                .trimEnd()
                .replace(/\s+>$/, ">") !==
              "</" + tag + ">"
            )
              invalid();
          }

          closedAt = parser.endIndex + 1;
        },
        ontext(text) {
          const current = stack.at(-1);

          if (current?.tag === "text") {
            current.text += text;

            if (Array.from(current.text).length > limits.text) invalid();
          } else if (text.trim()) invalid();
        },
      },
      { xmlMode: true },
    );

    parser.end(xml);
    const root = roots[0];

    if (stack.length || roots.length !== 1 || xml.slice(closedAt).trim()) return null;

    if (closes !== xml.split("</").length - 1 || count + closes !== xml.split("<").length - 1) return null;

    if (!seen.has("remaining_fields"))
      root.children.push({ tag: "remaining_fields", attrs: {}, text: "", style: {}, children: [] });

    return root;
  } catch {
    return null;
  }
}
