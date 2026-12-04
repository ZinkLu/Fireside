import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const API = "/api/v1";
export const DESKTOP = { viewport: { width: 1280, height: 800 } };

interface Sample { name: string; module_version_id: string | null }

interface Library { samples: Sample[] }

export async function sampleVersion(request: APIRequestContext): Promise<string> {
  const library: Library = await (await request.get(`${API}/play/library`)).json();
  const sample = library.samples.find(item => item.name === "spring-pavilion");

  if (!sample) throw new Error("The Spring Pavilion test sample is missing.");

  if (sample.module_version_id) return sample.module_version_id;
  const installed: Sample = await (await request.post(`${API}/play/samples/${sample.name}`)).json();

  if (!installed.module_version_id) throw new Error("The installed sample has no module version.");

  return installed.module_version_id;
}

const playerChoiceLabels = { me: "由我扮演", ai: "AI 扮演", open: "留给朋友" } as const;
const gmChoiceLabels = { me: "由我担任", ai: "AI 主持", open: "留给朋友" } as const;

export type Seating = Record<string, keyof typeof playerChoiceLabels>;

export async function openGame(page: Page, versionId: string, seating: Seating = {}): Promise<string> {
  await page.goto(`/play/new/${versionId}`);
  await expect(page.getByRole("button", { name: "开始这一局" })).toBeVisible();

  for (const [seat, choice] of Object.entries(seating)) {
    await page.getByRole("button", { name: `查看 ${seat}`, exact: true }).click();
    const labels = seat === "GM" ? gmChoiceLabels : playerChoiceLabels;
    await page.getByRole("radiogroup", { name: `${seat}由谁来` }).getByRole("radio", { name: labels[choice], exact: true }).click();
  }

  await page.getByRole("button", { name: "开始这一局" }).click();
  await page.waitForURL(/\/play\/gam_/);

  return page.url();
}

export async function openPanel(page: Page, name: string) {
  if (name === "座位") {
    const dialog = page.getByRole("dialog", { name: "座位与邀请" });

    if (!(await dialog.isVisible())) {
      await page.getByRole("button", { name: "座位与邀请" }).first().click();
      await expect(dialog).toBeVisible();
    }

    return;
  }

  const seatsDialog = page.getByRole("dialog", { name: "座位与邀请" });

  if (await seatsDialog.isVisible()) {
    await seatsDialog.getByRole("button", { name: /^关闭/ }).click();
    await expect(seatsDialog).toHaveCount(0);
  }

  if (name === "私信") {
    const messagesOrArchive = page.getByRole("tab", { name: /^(消息|本局档案)/ })
      .or(page.getByRole("group", { name: "这一局的资料" }).getByRole("button", { name: /^(消息|本局档案)/ }))
      .or(page.getByRole("navigation", { name: "这一局的资料" }).getByRole("button", { name: /^(消息|本局档案)/ }))
      .first();

    await messagesOrArchive.click();
    const switcher = page.getByRole("radiogroup", { name: "消息分组" });

    if (await switcher.isVisible()) {
      await switcher.getByRole("radio", { name: /^私信/ }).click();
    }

    return;
  }

  if (name === "场外讨论") {
    const expandRight = page.getByRole("button", { name: "展开右栏" });

    if (await expandRight.isVisible()) await expandRight.click();

    const target = page.getByRole("tab", { name: /^(消息|场外讨论)/ })
      .or(page.getByRole("group", { name: "这一局的资料" }).getByRole("button", { name: /^(消息|场外讨论)/ }))
      .or(page.getByRole("navigation", { name: "这一局的资料" }).getByRole("button", { name: /^(消息|场外讨论)/ }))
      .first();

    await target.click();
    const switcher = page.getByRole("radiogroup", { name: "消息分组" });

    if (await switcher.isVisible()) {
      await switcher.getByRole("radio", { name: /^场外讨论/ }).click();
    }

    return;
  }

  if (name === "人物文档" || name === "我所知" || name === "人物") {
    const label = /^人物/;
    await page.getByRole("tab", { name: label })
      .or(page.getByRole("group", { name: "这一局的资料" }).getByRole("button", { name: label }))
      .or(page.getByRole("navigation", { name: "这一局的资料" }).getByRole("button", { name: label }))
      .first()
      .click();

    return;
  }

  const label = new RegExp(`^${name}`);
  await page.getByRole("tab", { name: label })
    .or(page.getByRole("group", { name: "这一局的资料" }).getByRole("button", { name: label }))
    .or(page.getByRole("navigation", { name: "这一局的资料" }).getByRole("button", { name: label }))
    .first()
    .click();
}

export async function closePanel(page: Page) {
  const dialog = page.getByRole("dialog");

  if (await dialog.isVisible()) {
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden", timeout: 3000 }).catch(() => { /* Dialog unmounted concurrently. */ });
  }
}

export function watchErrors(page: Page, allowed: RegExp[] = []) {
  const errors: string[] = [];
  page.on("pageerror", (error) => { errors.push(`pageerror: ${error.message}`); });
  page.on("response", (response) => {
    const line = `${String(response.status())} ${response.request().method()} ${response.url()}`;

    if (response.status() >= 400 && !allowed.some((pattern) => pattern.test(line))) errors.push(line);
  });

  return errors;
}

/** Wait for the full-screen dice tray stage to reveal its result, then click the screen to collapse it into the feed card. */
export async function collectRollStage(page: Page) {
  const stage = page.locator(".fs-roll-stage");
  await expect(stage).toBeVisible();
  await expect(stage).toHaveAttribute("data-phase", "revealed");
  await stage.click();
  await expect(stage).toHaveCount(0);
}
