import { expect, test } from "@playwright/test";

for (const width of [1440, 375]) {
  test(`real bootstrap status, refresh and keyboard at ${String(width)}px`, async ({ page, context }) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await context.route("**/*", (route) => {
      return new URL(route.request().url()).origin === "http://127.0.0.1:13100"
        ? route.continue() : route.abort();
    });
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "SEO Optimus AI", exact: true })).toBeVisible();
    await expect(page.getByRole("status")).toHaveText("Среда готова к работе");
    await expect(page.locator("dd")).toHaveText(["Доступен", "Доступен", "Доступен", "Доступен"]);
    await page.keyboard.press("Tab");
    const refresh = page.getByRole("link", { name: "Проверить снова" });
    await expect(refresh).toBeFocused();
    await refresh.click();
    await expect(page.getByRole("status")).toHaveText("Среда готова к работе");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(errors).toEqual([]);
  });
}
