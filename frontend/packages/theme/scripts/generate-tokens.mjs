import { writeFile } from "node:fs/promises";
import { DEFAULT_THEME, themeVariables } from "../src/index.ts";

const block = (selector, mode) => `${selector} {\n${Object.entries(themeVariables(DEFAULT_THEME, mode)).map(([key, value]) => `  ${key}: ${value};`).join("\n")}\n}\n`;
await writeFile(new URL("../src/tokens.css", import.meta.url), `/* Generated from @fireside/theme's safe fallback. Run pnpm --filter @fireside/theme tokens. */\n${block(":root", "light")}\n${block(':root[data-theme="dark"]', "dark")}`);
