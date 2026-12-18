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
    for (const width of [1440, 768, 375]) {
      await page.setViewportSize({width, height:900});
      await page.goto(`/projects/${project}/overview?lang=en`);
      const dashboard = page.getByRole("region", {name:"Google Search Console · Web"});
      await expect(dashboard.getByText("25%", {exact:true})).toBeVisible();
      await expect(dashboard.getByText("2.5", {exact:true})).toBeVisible();
      await expect(dashboard.getByText(/Final days: 1 \/ 1/)).toBeVisible();
      await expect(dashboard.getByRole("img", {name:"Daily clicks"})).toBeVisible();
      await expect(page.getByText("No finished audits yet.")).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      expect((await new AxeBuilder({page}).analyze()).violations).toEqual([]);
    }
    await page.getByLabel("Start date").fill("2026-11-30");
    await page.getByRole("button", {name:"Apply",exact:true}).click();
    await expect(page.getByText(/Incomplete period totals are hidden/)).toBeVisible();
    await page.getByRole("link", {name:"Русский"}).click();
    await expect(page.getByLabel("Начало")).toHaveValue("2026-11-30");
    await page.getByRole("link", {name:"English"}).click();
    await page.getByRole("link", {name:"Compare and explore"}).click();
    await expect(page.getByText("Sample data", {exact: true})).toBeVisible();
    await page.getByLabel("Start date").fill("2026-12-01");
    await page.getByLabel("End date").fill("2026-12-01");
    await page.getByRole("button", {name: "Compare", exact: true}).click();
    await expect(page.getByRole("heading", {name: "Anomalies"})).toBeVisible();
    await expect(page.getByText("Not evaluated: both periods need complete, final data.", {exact:true})).toBeVisible();
    const comparison = page.getByRole("region", {name: "Comparison"});
    await expect(comparison.getByRole("cell", {name: "25%"})).toBeVisible();
    await expect(comparison.getByRole("cell", {name: "2.5"})).toBeVisible();
    await expect(page.getByText("Missing data: 2026-11-30")).toBeVisible();
    await expect(comparison.getByRole("row", {name: /Change/}).getByRole("cell", {name: "—"})).toHaveCount(4);
    await expect(page.getByRole("heading", {name: "SEO sources are not configured yet"})).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect((await new AxeBuilder({page}).analyze()).violations).toEqual([]);
    await page.getByLabel("Breakdown").selectOption("query_page");
    await page.getByLabel("Exact URL").fill("https://example.com/");
    await page.getByRole("button", {name: "Compare", exact: true}).click();
    const queries = page.getByRole("region", {name: "Search queries"});
    await expect(queries.getByText("synthetic fixture", {exact:true})).toBeVisible();
    await expect(queries.getByText("Missing", {exact:true})).toBeVisible();
    await expect(queries.getByText(/Anomalies · Not evaluated/)).toBeVisible();
    await expect(queries.getByRole("cell", {name: "25%"})).toBeVisible();
    await page.getByLabel("Group by").selectOption("page");
    await page.getByLabel("Exact query").fill("synthetic fixture");
    await page.getByRole("button", {name: "Compare", exact: true}).click();
    await expect(page.getByRole("region", {name:"Pages"}).getByText("https://example.com/")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect((await new AxeBuilder({page}).analyze()).violations).toEqual([]);
    await page.getByRole("link", {name: "Русский"}).click();
    await expect(page.getByRole("heading", {name:"Аномалии"})).toBeVisible();
    await expect(page.getByLabel("Точный запрос")).toHaveValue("synthetic fixture");
    await expect(page.getByRole("region", {name:"Страницы"})).toBeVisible();
    await page.getByLabel("Точный запрос").fill("missing query");
    await page.getByRole("button", {name:"Сравнить", exact:true}).click();
    await expect(page.getByText("Нет строк по выбранным фильтрам.")).toBeVisible();
    await page.getByLabel("Точный запрос").fill("synthetic fixture");
    await page.getByRole("button", {name:"Сравнить", exact:true}).click();
    await expect(page.getByText("Нет данных: 2026-11-30")).toBeVisible();
    await page.goto(`/projects/${project}/settings?lang=en`);
    await page.getByRole("checkbox", { name: "Confirm disconnection" }).check();
    await page.getByRole("button", { name: "Disconnect", exact: true }).click();
    await expect(page.getByRole("button", {name: "Connect sample account"})).toBeVisible();
  } finally {
    expect((await request.delete(`${base}/workspaces/${workspace}`, { headers: { ...headers, "If-Match": '"1"' }, timeout: 10000 })).status()).toBe(204);
  }
});
