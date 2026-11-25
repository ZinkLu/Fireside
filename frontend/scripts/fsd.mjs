import { dirname, relative, resolve, sep } from "node:path";

const layers = ["shared", "entities", "features", "widgets", "pages", "app"];
const src = resolve(import.meta.dirname, "../packages/web/src");

function location(file) {
  const [layer, slice] = relative(src, file).split(sep);

  return {rank: layer === "main.tsx" ? layers.indexOf("app") : layers.indexOf(layer), slice: slice?.replace(/\.[^.]+$/, "")};
}

export const fsd = {
  rules: {
    imports: {
      meta: {type: "problem", schema: [], messages: {
        direction: "Import this dependency from a lower layer.",
        cross: "Different slices on the same layer cannot import each other.",
      }},
      create(context) {
        const current = location(context.filename);

        function check(node) {
          const path = node.source?.value;

          if (typeof path !== "string" || !path.startsWith(".")) return;
          const to = location(resolve(dirname(context.filename), path));

          if (to.rank > current.rank) context.report({node, messageId:"direction"});

          if (to.rank === current.rank && current.rank > 0 && current.rank < layers.length - 1 && current.slice !== to.slice)
            context.report({node, messageId:"cross"});
        }

        return {ImportDeclaration: check, ExportNamedDeclaration: check, ExportAllDeclaration: check, ImportExpression: check};
      },
    },
  },
};
