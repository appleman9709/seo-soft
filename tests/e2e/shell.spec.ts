import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { APIResponse } from "@playwright/test";

let cleanup: { token: string; workspace: string; project: string; job: string } | undefined;
async function idOf(response: APIResponse, status: number): Promise<string> {
  expect(response.status()).toBe(status);
  const value: unknown = await response.json();
  if (typeof value === "object" && value !== null && "id" in value && typeof value.id === "string") return value.id;
  throw Error("SYNTHETIC_FIXTURE_INVALID");
}
test.beforeEach(async ({ page, context, request }) => {
  test.setTimeout(60_000);
  await page.goto("/login");
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page).toHaveURL(/\/workspaces/);
  const token = (await context.cookies()).find((row) => row.name === "seo_local_session")?.value;
  if (!token) throw Error("SYNTHETIC_SESSION_MISSING");
  const headers = { Authorization: `Bearer ${token}` };
  const workspace = await idOf(await request.post("http://127.0.0.1:18100/api/v1/workspaces", { headers, data: { name: "Synthetic T04 UI", timezone: "UTC" } }), 201);
  cleanup = { token, workspace, project: "", job: "" };
  for (const name of ["Synthetic T04 Alpha", "Synthetic T04 Beta"]) {
    const id = await idOf(await request.post(`http://127.0.0.1:18100/api/v1/workspaces/${workspace}/projects`, { headers, data: { name, primary_url: "https://example.com/", default_locale: "ru-KZ", timezone: "UTC" } }), 201);
    if (name.endsWith("Alpha")) cleanup.project = id;
  }
  const project = cleanup.project;
  cleanup.job = await idOf(await request.post(`http://127.0.0.1:18100/api/v1/projects/${project}/jobs`, { headers: { ...headers, "Idempotency-Key": crypto.randomUUID() }, data: { type: "system.checkpoint", synthetic: true, units: 5, batch_size: 5, deadline_at: "2020-01-01T00:00:00Z" } }), 202);
});
test.afterEach(async ({ request }) => {
  if (!cleanup) return;
  const headers = { Authorization: `Bearer ${cleanup.token}` };
  if (cleanup.job) await request.post(`http://127.0.0.1:18100/api/v1/projects/${cleanup.project}/jobs/${cleanup.job}/cancel`, { headers });
  expect((await request.delete(`http://127.0.0.1:18100/api/v1/workspaces/${cleanup.workspace}`, { headers: { ...headers, "If-Match": '"1"' } })).status()).toBe(204);
  cleanup = undefined;
});

for (const width of [1440, 768, 375]) {
  test(`shell themes, localized filters, project isolation and keyboard drawer at ${String(width)}px`, async ({ page }) => {
    if (!cleanup) throw Error("FIXTURE_MISSING");
    const { project, job } = cleanup;
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const browserAuth: boolean[] = [];
    page.on("request", (request) => browserAuth.push(Boolean(request.headers().authorization)));
    await page.setViewportSize({ width, height: 900 });
    await page.goto(`/projects/${project}/jobs?lang=en&job=${job}`);
    await expect(page.getByRole("heading", { name: "Jobs", exact: true })).toBeVisible();
    await expect(page.getByText("Partial result: the agreed coverage is incomplete", { exact: true })).toBeVisible();
    await expect(page.getByText("Unknown", { exact: true })).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    if (width > 600) {
      await page.getByRole("button", { name: "Collapse navigation", exact: true }).click();
      await expect(page.locator(".sidebar")).toHaveCSS("width", "64px");
      await page.getByRole("button", { name: "Expand navigation", exact: true }).click();
    }
    await expect(page.getByRole("link", { name: "Site Audit", exact: true })).toHaveCount(0);
    for (const theme of ["light", "dark"]) {
      await page.getByRole("combobox", { name: "Theme", exact: true }).selectOption(theme);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
      if (theme === "dark" && (width === 1440 || width === 375)) await page.screenshot({ path: `.cache/t04-job-${String(width)}.png`, fullPage: true });
    }
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await page.getByRole("combobox", { name: "Status", exact: true }).selectOption("partial");
    await page.getByRole("button", { name: "Apply", exact: true }).click();
    await expect(page).toHaveURL(/status=partial/);
    await expect(page.getByRole("table")).toBeVisible();
    await page.reload();
    await expect(page.getByRole("combobox", { name: "Status", exact: true })).toHaveValue("partial");
    const trigger = page.getByRole("button", { name: "Jobs panel", exact: true });
    await trigger.focus(); await page.keyboard.press("Enter");
    const drawer = page.getByRole("dialog", { name: "Jobs panel", exact: true });
    await expect(drawer).toBeVisible();
    await expect(drawer.getByRole("table")).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
    for (let i = 0; i < 9; i++) { await page.keyboard.press("Tab"); expect(await drawer.evaluate((el) => el.contains(document.activeElement))).toBe(true); }
    await page.keyboard.press("Escape"); await expect(drawer).not.toBeVisible(); await expect(trigger).toBeFocused();
    const choices = page.getByRole("combobox", { name: "Project", exact: true });
    await choices.selectOption({ label: "Synthetic T04 Beta" });
    await page.getByRole("button", { name: "Open", exact: true }).click();
    await expect(page.getByText("No jobs yet", { exact: true })).toBeVisible();
    await expect(page.getByText(job, { exact: true })).toHaveCount(0);
    await page.getByRole("link", { name: "Русский", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Задания", exact: true })).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("lang", "ru");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(await page.evaluate(() => localStorage.length)).toBe(0);
    expect(browserAuth.every((present) => !present)).toBe(true);
    expect(errors).toEqual([]);
    if (width === 375) await page.screenshot({ path: ".cache/t04-mobile-dark.png", fullPage: true });
    if (width === 1440) await page.screenshot({ path: ".cache/t04-desktop-dark.png", fullPage: true });
  });
}

test("finite SSE replay reconnects with cursor, falls back to poll, labels stale and clears revoked data", async ({ page }) => {
  if (!cleanup) throw Error("FIXTURE_MISSING");
  const { project, job } = cleanup;
  let sseCalls = 0; let replayed = false; let polled = false; let failure = 0;
  await page.route(`**/api/projects/${project}/jobs**`, async (route) => {
    const request = route.request(); const url = new URL(request.url());
    if (url.pathname.endsWith("/events")) {
      sseCalls += 1;
      if (sseCalls > 1) { replayed = Number(request.headers()["last-event-id"]) > 0; await route.abort(); return; }
    }
    if (url.pathname.endsWith("/events/poll")) polled = Number(url.searchParams.get("after")) > 0;
    if (url.pathname === `/api/projects/${project}/jobs` && failure) { await route.fulfill({ status: failure, contentType: "application/json", body: '{"code":"SYNTHETIC_OUTAGE"}' }); return; }
    await route.continue();
  });
  await page.goto(`/projects/${project}/jobs?lang=en&job=${job}`);
  await expect(page.getByText("Partial result: the agreed coverage is incomplete", { exact: true })).toBeVisible();
  await expect(page.getByText("Updates: fallback polling", { exact: true })).toBeVisible({ timeout: 10_000 });
  expect(replayed).toBe(true); expect(polled).toBe(true);
  failure = 503;
  await expect(page.locator("main").getByRole("alert")).toHaveText("Data may be stale. Cannot reach the server.");
  await expect(page.getByRole("table")).toBeVisible();
  failure = 0;
  await page.getByRole("button", { name: "Reconnect", exact: true }).click();
  await expect(page.locator("main").getByRole("alert")).toHaveCount(0);
  failure = 404;
  await expect(page.locator("main").getByRole("alert")).toHaveText("Project or job access is unavailable");
  await expect(page.getByRole("table")).toHaveCount(0);
  await expect(page.getByText(job, { exact: true })).toHaveCount(0);
  failure = 401;
  await page.getByRole("button", { name: "Reconnect", exact: true }).click();
  await expect(page.locator("main").getByRole("alert")).toContainText("Session expired. Sign in again.");
  await expect(page.getByRole("table")).toHaveCount(0);
});

test("job cursor pagination and direct detail beyond the first page stay bounded", async ({ page, request }) => {
  if (!cleanup) throw Error("FIXTURE_MISSING");
  const { project, token } = cleanup;
  const ids: string[] = [];
  for (let i = 0; i < 51; i++) {
    ids.push(await idOf(await request.post(`http://127.0.0.1:18100/api/v1/projects/${project}/jobs`, { headers: { Authorization: `Bearer ${token}`, "Idempotency-Key": crypto.randomUUID() }, data: { type: "system.checkpoint", synthetic: true, units: 1, batch_size: 1, deadline_at: "2020-01-01T00:00:00Z" } }), 202));
    // Respect the real 20-pending-job quota; do not disable it for pagination fixtures.
    if (i % 10 === 9) await expect.poll(async () => {
      const response = await request.get(`http://127.0.0.1:18100/api/v1/projects/${project}/jobs?limit=200`, { headers: { Authorization: `Bearer ${token}` } });
      expect(response.status()).toBe(200);
      const value: unknown = await response.json();
      return typeof value === "object" && value !== null && "items" in value && Array.isArray(value.items) && value.items.every((row: unknown) => typeof row === "object" && row !== null && "status" in row && ["succeeded", "partial", "failed", "canceled"].includes(String(row.status)));
    }, { timeout: 15_000, intervals: [200, 500] }).toBe(true);
  }
  await page.goto(`/projects/${project}/jobs?lang=en`);
  await expect(page.getByRole("row")).toHaveCount(51);
  await page.getByRole("link", { name: "Next page", exact: true }).click();
  await expect(page).toHaveURL(/cursor=/);
  await expect(page.getByRole("row")).toHaveCount(3);
  await expect(page.getByRole("link", { name: "Next page", exact: true })).toHaveCount(0);
  await page.getByRole("link", { name: "First page", exact: true }).click();
  const last = ids.sort().at(-1);
  if (!last) throw Error("FIXTURE_MISSING");
  await page.goto(`/projects/${project}/jobs?lang=en&job=${last}`);
  await expect(page.getByRole("region", { name: "Job details", exact: true }).getByText(last, { exact: true })).toBeVisible();
});

test("cancel is authorized server-side, rejects cross-origin and foreign scope, and keeps diagnostics honest", async ({ page, context, request }) => {
  if (!cleanup) throw Error("FIXTURE_MISSING");
  const { project, token } = cleanup;
  const headers = { Authorization: `Bearer ${token}`, "Idempotency-Key": crypto.randomUUID() };
  const job = await idOf(await request.post(`http://127.0.0.1:18100/api/v1/projects/${project}/jobs`, { headers, data: { type: "system.checkpoint", synthetic: true, units: 10000, batch_size: 1 } }), 202);
  cleanup.job = job;
  const url = `http://127.0.0.1:13100/api/projects/${project}/jobs/${job}/cancel`;
  expect((await context.request.post(url, { headers: { Origin: "https://example.com" } })).status()).toBe(403);
  expect((await context.request.get(`http://127.0.0.1:13100/api/projects/${crypto.randomUUID()}/jobs/${job}`)).status()).toBe(404);
  expect((await context.request.post(url.replace("/cancel", "/retry"), { headers: { Origin: "http://127.0.0.1:13100" } })).status()).toBe(422);
  await page.goto(`/projects/${project}/jobs?lang=en&job=${job}`);
  await expect(page.getByRole("button", { name: "Cancel job", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Cancel job", exact: true }).click();
  await expect(page.getByText("Cancellation requested", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Cancel job", exact: true })).toHaveCount(0);
  await page.goto(`/projects/${project}/jobs?lang=en&status=invented`);
  await expect(page.locator("main").getByRole("alert")).toContainText("Invalid filter or job link");
});
