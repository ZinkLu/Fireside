import { readFile, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import openapiTS, { astToString } from "openapi-typescript";

const input = new URL("../openapi.json", import.meta.url);
const output = new URL("../packages/api-client/src/generated.ts", import.meta.url);
const schema = JSON.parse(await readFile(input, "utf8"));
const source = astToString(await openapiTS(schema, { alphabetize: true, emptyObjectsUnknown: true }));

if (process.argv.includes("--check")) {
  const current = await readFile(output, "utf8").catch(() => "");

  if (current !== source) {
    process.stderr.write("Generated API types changed. Run pnpm gen:api.\n");
    process.exitCode = 1;
  }
} else {
  await writeFile(output, source);
  process.stdout.write(`Generated ${fileURLToPath(output)}\n`);
}
