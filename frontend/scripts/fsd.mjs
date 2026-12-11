import { dirname, relative, resolve } from "node:path";

const layers = ["shared", "entities", "features", "widgets", "pages", "app"];
const src = resolve(import.meta.dirname, "../packages/web/src");

function location(file) {
  const [layer, slice, ...rest] = relative(src, file).split("/");

  return { layer, rank: layer === "main.tsx" ? layers.indexOf("app") : layers.indexOf(layer), slice: slice?.replace(/\.[^.]+$/, ""), rest };
}

export function importViolation(file, path) {
  const from = location(file);

  if (from.layer === "shared" && /^@(?:fireside\/(?:domain|editor)|tanstack\/react-query)(?:\/|$)/.test(path)) return "depends on application state";
  const target = path.startsWith("@/") ? resolve(src, path.slice(2)) : path.startsWith(".") ? resolve(dirname(file), path) : undefined;

  if (!target) return;
  const to = location(target);

  if (to.rank > from.rank) return "imports a higher layer";

  if (to.rank === from.rank && from.rank > 0 && from.rank < layers.length - 1 && from.slice !== to.slice) return "imports a sibling slice";

  if (to.rank > 0 && to.rank < from.rank && to.rest.length && to.rest.join("/") !== "index") return "bypasses slice entry point";
}

export const fsd = {
  rules: {
    imports: {
      meta: { type: "problem", schema: [], messages: { invalid: "{{violation}}" } },
      create(context) {
        function check(node) {
          const path = node.source?.value;

          if (!node.source || node.source.type !== "Literal" || !path) return;
          const violation = importViolation(context.filename, path);

          if (violation === "imports a higher layer" || violation === "imports a sibling slice") context.report({ node, messageId: "invalid", data: { violation } });
        }

        return { ImportDeclaration: check, ExportNamedDeclaration: check, ExportAllDeclaration: check, ImportExpression: check };
      },
    },
  },
};
