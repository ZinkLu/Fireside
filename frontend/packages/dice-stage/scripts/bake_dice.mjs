// With the design dev server running: node packages/dice-stage/scripts/bake_dice.mjs [origin]
import { writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const origin = process.argv[2] ?? "http://127.0.0.1:5174";
const scene = fileURLToPath(new URL("../src/components/diceScene.ts", import.meta.url));
const browser = await chromium.launch({ args: ["--enable-unsafe-swiftshader"] });

try {
  const page = await browser.newPage();
  await page.route("**/bake-dice.html", route => route.fulfill({ contentType: "text/html", body: "<!doctype html><title>Dice</title>" }));
  await page.goto(new URL("/bake-dice.html", origin).href);

  const images = await page.evaluate(async scene => {
    const { getDiceStudio } = await import(scene);
    const paint = await getDiceStudio();
    const atlas = document.createElement("canvas");
    const tile = document.createElement("canvas");
    tile.width = tile.height = 112;
    atlas.width = atlas.height = 6 * tile.width;
    const destination = atlas.getContext("2d");
    const ctx = tile.getContext("2d");
    let cell = 0;

    for (const sides of [6, 10, 20]) {
      for (let value = 1; value <= sides; value++, cell++) {
        if (!paint(ctx, { sides, value, pitch: 0, yaw: 0, twist: 0, lift: 0, accent: "#f0a85b" })) {
          throw new Error("Could not render D" + sides + " face " + value);
        }

        destination.drawImage(tile, cell % 6 * tile.width, Math.floor(cell / 6) * tile.height);
      }
    }

    const preview = document.createElement("canvas");
    preview.width = 900;
    preview.height = 320;
    const ctxPreview = preview.getContext("2d");
    const ground = ctxPreview.createRadialGradient(450, 215, 30, 450, 215, 510);
    ground.addColorStop(0, "#302929");
    ground.addColorStop(1, "#141618");
    ctxPreview.fillStyle = ground;
    ctxPreview.fillRect(0, 0, preview.width, preview.height);
    ctxPreview.font = "bold 16px Georgia";
    ctxPreview.textAlign = "center";
    ctxPreview.fillStyle = "#e4d4bc";
    tile.width = tile.height = 480;

    for (const [index, sides] of [6, 10, 20].entries()) {
      paint(ctx, { sides, value: sides, pitch: 0, yaw: 0, twist: 0, lift: 0, accent: "#f0a85b" });
      ctxPreview.save();
      ctxPreview.shadowColor = "#090807aa";
      ctxPreview.shadowOffsetY = 12;
      ctxPreview.shadowBlur = 14;
      ctxPreview.drawImage(tile, index * 300 + 20, 14, 260, 260);
      ctxPreview.restore();
      ctxPreview.fillText("D" + sides, index * 300 + 150, 296);
    }

    return [atlas, preview].map(canvas => canvas.toDataURL("image/webp", 0.94).split(",")[1]);
  }, "/@fs" + scene);

  for (const [i, file] of ["faces.webp", "preview.webp"].entries()) {
    await writeFile(new URL("../src/assets/dice/" + file, import.meta.url), Buffer.from(images[i], "base64"));
  }
} finally {
  await browser.close();
}
