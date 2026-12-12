// Stylelint's declaration-no-important has no media-query option. Match source
// offsets so even declarations sharing a line with a media block stay checked.
export default function mediaImportance() {
  return {
    name: "fireside/media-importance",
    postprocess(result, root) {
      if (!root || !result.warnings.some(w => w.rule === "declaration-no-important")) return;

      const ranges = [];
      root.walkAtRules("media", rule => {
        if (/^(?:print|\(prefers-reduced-motion:\s*reduce\))$/i.test(rule.params)) {
          ranges.push(rule.source);
        }
      });
      result.warnings = result.warnings.filter(warning => {
        if (warning.rule !== "declaration-no-important") return true;
        const offset = root.source.input.fromLineAndColumn(warning.line, warning.column);

        return !ranges.some(({ start, end }) => start.offset <= offset && offset < end.offset);
      });
    },
  };
}
