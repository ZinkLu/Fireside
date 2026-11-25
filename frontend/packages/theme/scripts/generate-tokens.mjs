// Generate CSS variables from tokens.json. applyModuleTheme supplies runtime overrides.
import { readFile, writeFile } from "node:fs/promises";

export async function renderTokens() {
  const tokens = JSON.parse(await readFile(new URL("../tokens.json", import.meta.url), "utf8"));
  const themed = [...tokens.color.tokens, ...tokens.shadow.tokens];

  const plain = Object.entries(tokens)
    .filter(([family, value]) => !["color", "shadow", "type"].includes(family) && value && Array.isArray(value.tokens))
    .flatMap(([, value]) => value.tokens);

  const line = (name, value) => `  --${name}: ${value};`;

  const root = [
    `  color-scheme: dark;`,
    ...themed.map((token) => line(token.name, typeof token.value === "string" ? token.value : token.value.night)),
    ...plain.map((token) => line(token.name, token.value)),
    ...Object.entries(tokens.type.families).map(([name, value]) => line(`font-${name}`, value)),
    ...tokens.type.groups.flatMap(({ family, styles }) => styles.map((style) =>
      line(`type-${style.name}`, `${style.fontWeight} ${style.fontSize}/${style.lineHeight} var(--font-${family})`))),
  ];

  return `/* Generated from packages/theme/tokens.json. Run pnpm --filter @fireside/theme tokens. */\n:root {\n${root.join("\n")}\n}\n`;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  await writeFile(new URL("../src/tokens.css", import.meta.url), await renderTokens());
}
