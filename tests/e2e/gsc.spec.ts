import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { APIResponse } from "@playwright/test";

async function idOf(response: APIResponse, expected: number): Promise<string> {
  expect(response.status()).toBe(expected);
  const value: unknown = await response.json();
  if (typeof value === "object" && value !== null && "id" in value && typeof value.id === "string") return value.id;
  throw Error("SYNTHETIC_FIXTURE_INVALID");
}

test("owner selects and disconnects a synthetic Search Console property", async ({ page, context, request }) => {
  test.setTimeout(120_000);
  page.setDefaultTimeout(5000);
  await page.goto("/login");
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page).toHaveURL(/\/workspaces/);
  const token = (await context.cookies()).find((row) => row.name === "seo_local_session")?.value;
  if (!token) throw Error("SYNTHETIC_SESSION_MISSING");
  const headers = { Authorization: `Bearer ${token}` };
  const base = "http://127.0.0.1:18100/api/v1";
  const workspace = await idOf(await request.post(`${base}/workspaces`, { headers, data: { name: "Synthetic T10 UI", timezone: "UTC" } }), 201);
  try {
    const project = await idOf(await request.post(`${base}/workspaces/${workspace}/projects`, { headers, data: { name: "Synthetic audit", primary_url: "https://example.com/", default_locale: "en", timezone: "UTC" } }), 201);
    await page.goto(`/projects/${project}/settings?lang=en`);
    await page.getByRole("button", { name: "Connect sample account" }).click();
    await page.getByRole("combobox", { name: "Search Console property" }).selectOption("sc-domain:example.com");
    await page.getByRole("button", { name: "Save property" }).click();
    await expect(page.getByText("sc-domain:example.com", {exact: true})).toBeVisible();
    for (const width of [1440, 768, 375]) {
      const ru = width === 768;
      await page.setViewportSize({width, height: 900});
      await page.goto(`/projects/${project}/settings?lang=${ru ? "ru" : "en"}`);
      const date = page.getByLabel(ru ? "Дата тестового импорта" : "Sample import date");
      await expect(date).toBeVisible();
      await expect(page.getByText(ru ? /Локальная симуляция/ : /Local simulation/)).toBeVisible();
      await date.focus();
      await expect(date).toBeFocused();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      expect((await new AxeBuilder({page}).analyze()).violations).toEqual([]);
    }
    await page.getByLabel("Sample import date").fill("2026-12-01");
    await page.getByRole("button", {name: "Import sample data"}).click();
    await expect(page).toHaveURL(/\/jobs\?/);
    await expect(page.getByText("GSC (fixture)", {exact: true})).toBeVisible();
    await expect(page.locator(".job-detail")).toContainText("4 / 4", {timeout: 30000});
    await page.goto(`/projects/${project}/settings?lang=en`);
    await page.getByRole("checkbox", { name: "Confirm disconnection" }).check();
    await page.getByRole("button", { name: "Disconnect", exact: true }).click();
    await expect(page.getByRole("button", {name: "Connect sample account"})).toBeVisible();
  } finally {
    expect((await request.delete(`${base}/workspaces/${workspace}`, { headers: { ...headers, "If-Match": '"1"' }, timeout: 10000 })).status()).toBe(204);
  }
});
