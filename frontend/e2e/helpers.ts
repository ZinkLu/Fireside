import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const API = "/api/v1";
export const DESKTOP = { viewport: { width: 1280, height: 800 } };

interface Sample { name: string; module_version_id: string | null }

interface Library { samples: Sample[] }

export async function sampleVersion(request: APIRequestContext): Promise<string> {
  const library = await (await request.get(`${API}/play/library`)).json() as Library;
  const sample = library.samples.find(item => item.name === "spring-pavilion");

  if (!sample) throw new Error("The Spring Pavilion test sample is missing.");

  if (sample.module_version_id) return sample.module_version_id;
  const installed = await (await request.post(`${API}/play/samples/${sample.name}`)).json() as Sample;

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
  const label = new RegExp(`^${name}`);
  await page.getByRole("tab", { name: label }).or(page.getByRole("navigation", { name: "这一局的资料" }).getByRole("button", { name: label })).click();
}

export async function closePanel(page: Page) {
  const close = page.getByRole("button", { name: /^关闭/ });

  if (await close.isVisible()) await close.click();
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
