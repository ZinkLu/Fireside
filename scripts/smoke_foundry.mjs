// Run against a generated module extracted into a temporary directory:
// node scripts/smoke_foundry.mjs /absolute/path/to/foundryvtt-cli/index.mjs /absolute/module-directory
// Importing the API avoids the CLI executable and its global preferences.
import assert from "node:assert/strict";
import { mkdtemp, readFile, readdir, realpath } from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";

async function documents(directory) {
  const result = new Map();
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    assert(entry.isFile() && entry.name.endsWith(".json"), `Unexpected source entry: ${entry.name}`);
    const document = JSON.parse(await readFile(path.join(directory, entry.name), "utf8"));
    assert.equal(typeof document._id, "string", `Missing document id: ${entry.name}`);
    assert(!result.has(document._id), `Duplicate document id: ${document._id}`);
    result.set(document._id, document);
  }
  return result;
}

function compareDocument(original, extracted, type) {
  // CLI 3.0.4 materializes these embedded collections when absent in the source.
  // No other added fields or nonempty collections are permitted.
  const allowedDefaults = type === "JournalEntry" ? ["categories"] : ["items", "effects"];
  const comparable = { ...extracted };
  for (const key of allowedDefaults) {
    if (!Object.hasOwn(original, key) && Array.isArray(comparable[key]) && comparable[key].length === 0) {
      delete comparable[key];
    }
  }
  assert.deepStrictEqual(comparable, original, `${type} ${original._id} changed during compile/extract`);
}

async function main() {
  const [cliEntry, moduleDirectory, ...extra] = process.argv.slice(2);
  assert(cliEntry && moduleDirectory && !extra.length, "Usage: smoke_foundry.mjs <absolute CLI API entry> <absolute module directory>");
  assert(path.isAbsolute(cliEntry) && path.isAbsolute(moduleDirectory), "Both paths must be absolute");
  const moduleRoot = await realpath(moduleDirectory);
  const manifest = JSON.parse(await readFile(path.join(moduleRoot, "module.json"), "utf8"));
  assert(Array.isArray(manifest.packs) && manifest.packs.length > 0, "Module must declare its compendium packs");
  const { compilePack, extractPack } = await import(pathToFileURL(await realpath(cliEntry)).href);
  assert.equal(typeof compilePack, "function", "CLI API must export compilePack");
  assert.equal(typeof extractPack, "function", "CLI API must export extractPack");
  const output = await mkdtemp(path.join(moduleRoot, ".foundry-smoke-"));
  const packs = [];
  for (const pack of manifest.packs) {
    assert(/^[A-Za-z0-9_-]+$/.test(pack.name), "Pack name must be a single directory name");
    assert(["JournalEntry", "Actor"].includes(pack.type), `Unexpected pack type: ${pack.type}`);
    const source = path.join(moduleRoot, "packs-src", pack.name);
    const originals = await documents(source);
    assert(originals.size > 0, `${pack.name} source pack is empty`);
    const compiled = path.join(output, "packs", pack.name);
    const extracted = path.join(output, "extracted", pack.name);
    await compilePack(source, compiled);
    await extractPack(compiled, extracted, { documentType: pack.type });
    const roundTrip = await documents(extracted);
    assert.deepStrictEqual([...roundTrip.keys()].sort(), [...originals.keys()].sort(), `${pack.name} lost or added documents`);
    for (const [id, original] of originals) compareDocument(original, roundTrip.get(id), pack.type);
    packs.push({ name: pack.name, type: pack.type, documents: originals.size });
  }
  process.stdout.write(`${JSON.stringify({ packs, output })}\n`);
}

await main();
