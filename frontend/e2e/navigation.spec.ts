import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers";

test("Main navigation and deep links survive reload", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "主导航" });
  const library = page.getByRole("navigation", { name: "创作资料库" });
  for (const [link, heading, path] of [
    [nav.getByRole("link", { name: "创作", exact: true }), "模组", "/modules"],
    [library.getByRole("link", { name: "世界", exact: true }), "世界", "/worlds"],
    [library.getByRole("link", { name: "规则", exact: true }), "规则", "/rules"],
    [nav.getByRole("link", { name: "设置", exact: true }), "设置", "/settings"],
    [nav.getByRole("link", { name: "炉边", exact: true }), "我的牌桌", "/"],
    [page.getByRole("main").getByRole("link", { name: "开一局", exact: true }).first(), "跑团", "/play"],
  ] as const) {
    await link.click();
    await expect(page.getByRole("heading", { name: heading, level: 1 })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { name: heading, level: 1 })).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`${path}$`));
  }
  await page.goto("/no-such-page");
  await expect(page.getByRole("heading", { name: "页面不存在" })).toBeVisible();
  expect(errors).toEqual([]);
});
