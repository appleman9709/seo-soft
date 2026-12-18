import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import type { APIResponse } from "@playwright/test";

async function idOf(response: APIResponse, expected: number): Promise<string> {
  expect(response.status()).toBe(expected);
  const value: unknown = await response.json();
  if (typeof value === "object" && value !== null && "id" in value && typeof value.id === "string") return value.id;
  throw Error("SYNTHETIC_FIXTURE_INVALID");
}

test("synthetic audit report, evidence and CSV are scoped and accessible", async ({ page, context, request }) => {
  test.setTimeout(120_000);
  page.setDefaultTimeout(5000);
  await page.goto("/login");
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page).toHaveURL(/\/workspaces/);
  const token = (await context.cookies()).find((row) => row.name === "seo_local_session")?.value;
  if (!token) throw Error("SYNTHETIC_SESSION_MISSING");
  const headers = { Authorization: `Bearer ${token}` };
  const base = "http://127.0.0.1:18100/api/v1";
  const workspace = await idOf(await request.post(`${base}/workspaces`, { headers, data: { name: "Synthetic T09 UI", timezone: "UTC" } }), 201);
  try {
    const project = await idOf(await request.post(`${base}/workspaces/${workspace}/projects`, { headers, data: { name: "Synthetic audit", primary_url: "https://example.com/", default_locale: "en", timezone: "UTC" } }), 201);
    await page.goto(`/projects/${project}/audit?lang=en`);
    await page.getByRole("combobox", { name: "Mode", exact: true }).selectOption("quick");
    await page.getByRole("spinbutton", { name: "Maximum HTML URLs" }).fill("2");
    await page.getByRole("spinbutton", { name: "Maximum JS pages" }).fill("0");
    await page.getByRole("spinbutton", { name: "Maximum PSI templates" }).fill("0");
    await page.getByRole("button", { name: "Estimate scope" }).click();
    await expect(page.getByText("Effective HTML / JS / PSI limits: 2 / 0 / 0")).toBeVisible();
    await page.getByRole("button", { name: "Start", exact: true }).click();
    await expect(page).toHaveURL(/\/jobs\?/);
    const flow = new URL(page.url()).searchParams.get("job");
    if (!flow) throw Error("SYNTHETIC_FLOW_MISSING");
    async function waitForJob(job: string): Promise<void> {
      await expect.poll(async () => {
        const response = await request.get(`${base}/projects/${project}/jobs/${job}`, { headers });
        const body: unknown = await response.json();
        return typeof body === "object" && body !== null && "status" in body ? body.status : undefined;
      }, { timeout: 70_000, intervals: [500, 1000] }).toMatch(/^(succeeded|partial)$/);
    }
    await waitForJob(flow);
    const finished = await request.get(`${base}/projects/${project}/jobs/${flow}`, { headers });
    const body: unknown = await finished.json();
    if (typeof body !== "object" || body === null || !("result_ref" in body) || typeof body.result_ref !== "object" || body.result_ref === null || !("audit_id" in body.result_ref) || typeof body.result_ref.audit_id !== "string") throw Error("SYNTHETIC_REPORT_MISSING");
    const audit = body.result_ref.audit_id;
    await expect(page.getByRole("link", { name: "Open report" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Resume audit" })).toBeVisible();
    await page.setViewportSize({ width: 375, height: 900 });
    await page.goto(`/projects/${project}/overview?lang=en`);
    const overview = page.getByRole("region", {name:"Latest audit"});
    await expect(overview.getByText(/Partial coverage/)).toBeVisible();
    await expect(page.getByRole("heading", {name:/Open issues · [1-9]/})).toBeVisible();
    await expect(page.getByText(/No saved property totals/)).toBeVisible();
    expect((await new AxeBuilder({page}).analyze()).violations).toEqual([]);
    await overview.getByRole("link", {name:"Open report"}).click();
    await expect(page).toHaveURL(new RegExp("audit=" + audit));
    await expect(page.getByRole("heading", { name: "Audit", exact: true })).toBeVisible();
    await expect(page.getByText("Synthetic fixture data")).toBeVisible();
    await expect(page.getByText(/Report is incomplete/)).toBeVisible();
    await page.getByRole("textbox", { name: "Baseline audit ID" }).fill(audit);
    await page.getByRole("button", { name: "Compare", exact: true }).click();
    await expect(page.getByRole("region", { name: "Comparison" })).toBeVisible();
    await expect(page.getByText("Unknown or missing observations are not counted as resolved.")).toBeVisible();
    const issues = page.locator("section").filter({ has: page.getByRole("heading", { name: "Issues", exact: true }) }).getByRole("table");
    await expect(issues).toBeVisible();
    await issues.locator("tbody a").first().click();
    await expect(page.getByRole("heading", { name: /Evidence:/ })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Affected URLs" })).toBeVisible();
    await page.getByRole("button", { name: "Create task" }).click();
    await expect(page.getByRole("heading", { name: "Task", exact: true })).toBeVisible();
    await page.getByRole("combobox", { name: "Task status", exact: true }).selectOption("in_progress");
    await page.getByRole("button", { name: "Save task" }).click();
    await expect(page.getByRole("combobox", { name: "Task status", exact: true })).toHaveValue("in_progress");
    await page.getByLabel("Comment", { exact: true }).fill("Synthetic task comment");
    await page.getByRole("button", { name: "Add comment" }).click();
    await expect(page.getByText(/Synthetic task comment/)).toBeVisible();
    for (const width of [1440, 768, 375]) {
      await page.setViewportSize({ width, height: 900 });
      expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    }
    const exportResponse = await page.request.get(`/api/projects/${project}/audits/${audit}/export`);
    expect(exportResponse.status()).toBe(200);
    expect(exportResponse.headers()["content-type"]).toContain("text/csv");
    expect(await exportResponse.text()).toContain("rule_id");
    await page.goto(`/projects/${project}/tasks?lang=en&task_status=in_progress`);
    await expect(page.getByRole("heading", { name: "Tasks", exact: true })).toBeVisible();
    const taskRows = page.getByRole("region", { name: "Tasks" }).getByRole("table");
    await expect(taskRows).toBeVisible();
    await taskRows.locator("tbody a").first().click();
    await expect(page.getByRole("heading", { name: /Evidence:/ })).toBeVisible();
    await page.getByRole("link", { name: "Retest issue" }).click();
    await expect(page.getByText(/Retesting issue:/)).toBeVisible();
    await page.getByRole("button", { name: "Estimate scope" }).click();
    await expect(page.getByRole("heading", { name: "Fixture scope estimate" })).toBeVisible();
  } finally {
    expect((await request.delete(`${base}/workspaces/${workspace}`, { headers: { ...headers, "If-Match": '"1"' }, timeout: 10000 })).status()).toBe(204);
  }
});
