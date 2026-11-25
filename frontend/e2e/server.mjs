import { spawn, spawnSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { join, resolve } from "node:path";

const frontend = resolve(import.meta.dirname, "..");
const repository = resolve(frontend, "..");
const root = process.env.FIRESIDE_TEST_ROOT;

if (!root) throw new Error("FIRESIDE_TEST_ROOT must point to an isolated system temporary directory");

const staticDir = join(root, "web");

mkdirSync(staticDir, { recursive: true });

const build = spawnSync(process.execPath, ["node_modules/vite/bin/vite.js", "build", "--outDir", staticDir], {
  cwd: join(frontend, "packages/web"), stdio: "inherit",
});

if (build.status !== 0) process.exit(build.status ?? 1);

const server = spawn(join(repository, "backend/.venv/bin/python"), [join(frontend, "e2e/backend.py"),
  "--home", join(root, "home"), "serve", "--port", process.env.FIRESIDE_TEST_PORT ?? "18765",
], {
  cwd: join(repository, "backend"), stdio: "inherit",
  env: { ...process.env, FIRESIDE_SERVER__STATIC_DIR: staticDir, FIRESIDE_MODEL: "test", PYTHONDONTWRITEBYTECODE: "1" },
});

for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => { server.kill(signal); });

server.on("exit", (code) => { process.exit(code ?? 0); });
