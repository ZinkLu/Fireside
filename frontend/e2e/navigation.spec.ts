import { expect, test } from "@playwright/test";
import { watchErrors } from "./helpers";

test("Workshop navigation icons are distinct and follow the selected route", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "主导航" });
  const workshop = nav.getByRole("link", { name: "工坊", exact: true });
  const workshopIcon = workshop.locator("svg");
  const regularWorkshop = await workshopIcon.innerHTML();
  expect(await workshopIcon.evaluate(icon => [icon.getBoundingClientRect().width, icon.getBoundingClientRect().height])).toEqual([17, 17]);

  const selected = new Map<string, string>();
  const unselected = new Map<string, string>();
  await workshop.click();
  await expect(page).toHaveURL(/\/modules$/);

  for (const [label, path] of [["模组", "/modules"], ["世界", "/worlds"], ["规则", "/rules"]] as const) {
    const library = page.getByRole("navigation", { name: "工坊资料库" });
    await library.getByRole("link", { name: label, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`${path}$`));
    await expect(workshop).toHaveAttribute("aria-current", "page");
    expect(await workshopIcon.innerHTML()).not.toBe(regularWorkshop);

    for (const item of ["模组", "世界", "规则"]) {
      const link = library.getByRole("link", { name: item, exact: true });
      const icon = link.locator("svg");
      await expect(icon).toBeVisible();
      expect(await icon.evaluate(node => [node.getBoundingClientRect().width, node.getBoundingClientRect().height])).toEqual([16, 16]);

      const markup = await icon.innerHTML();

      if (item === label) {
        await expect(link).toHaveAttribute("aria-current", "page");
        selected.set(item, markup);
      } else {
        await expect(link).not.toHaveAttribute("aria-current", "page");
        unselected.set(item, markup);
      }
    }
  }

  selected.set("工坊", await workshopIcon.innerHTML());
  expect(new Set(selected.values()).size).toBe(4);

  for (const label of ["模组", "世界", "规则"]) expect(selected.get(label)).not.toBe(unselected.get(label));
  await expect(page.getByRole("navigation", { name: "工坊资料库" }).locator("canvas")).toHaveCount(0);
});

test("Main navigation and deep links survive reload", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "主导航" });
  const library = page.getByRole("navigation", { name: "工坊资料库" });

  for (const [link, heading, path] of [
    [nav.getByRole("link", { name: "工坊", exact: true }), "模组", "/modules"],
    [library.getByRole("link", { name: "世界", exact: true }), "世界", "/worlds"],
    [library.getByRole("link", { name: "规则", exact: true }), "规则", "/rules"],
    [nav.getByRole("link", { name: "大厅", exact: true }), "大厅", "/"],
  ] as const) {
    await link.click();
    await expect(page.getByRole("heading", { name: heading, level: 1 })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { name: heading, level: 1 })).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`${path}$`));
  }

  for (const path of ["/play", "/games"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { name: "大厅", level: 1 })).toBeVisible();
    await expect(page).toHaveURL(/\/$/);
  }

  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "这条线索断了。" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "设置", exact: true })).toHaveCount(0);

  await page.goto("/no-such-page");
  await expect(page.getByRole("heading", { name: "这条线索断了。" })).toBeVisible();
  await expect(page.getByRole("link", { name: "返回大厅" })).toBeVisible();
  expect(errors).toEqual([]);
});
