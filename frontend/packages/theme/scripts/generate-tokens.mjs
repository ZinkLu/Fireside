import { writeFile } from "node:fs/promises";
import { DEFAULT_THEME, THEME_TRANSITION_TOKENS, themeVariables } from "../src/index.ts";

const light = themeVariables(DEFAULT_THEME, "light");
const block = (selector, mode) => `${selector} {\n${Object.entries(themeVariables(DEFAULT_THEME, mode)).map(([key, value]) => `  ${key}: ${value};`).join("\n")}\n}\n`;
const properties = THEME_TRANSITION_TOKENS.map(({ name, syntax }) => `@property ${name} { syntax: "${syntax}"; inherits: true; initial-value: ${light[name]}; }`).join("\n");
const transition = `:root { transition-property: ${THEME_TRANSITION_TOKENS.map(token => token.name).join(", ")}; transition-duration: var(--fs-duration-theme); transition-timing-function: var(--fs-ease-theme); }\n@media (prefers-reduced-motion: reduce) { :root { transition-duration: 0s; } }`;
await writeFile(new URL("../src/tokens.css", import.meta.url), `/* Generated from @fireside/theme's safe fallback. Run pnpm --filter @fireside/theme tokens. */\n${properties}\n${block(":root", "light")}\n${block(':root[data-theme="dark"]', "dark")}\n${transition}\n`);
