import { expect, test } from "@playwright/test";
import type { APIResponse } from "@playwright/test";

let cleanup: { token: string; workspaces: string[] } | undefined;
test.afterEach(async ({ request }) => {
  if (cleanup) {
    for (const workspace of cleanup.workspaces) {
      const response = await request.delete(`http://127.0.0.1:18100/api/v1/workspaces/${workspace}`, { headers: { Authorization: `Bearer ${cleanup.token}`, "If-Match": '"1"' } });
      expect(response.status()).toBe(204);
    }
    cleanup = undefined;
  }
});

for (const width of [1440, 768, 375]) {
  test(`synthetic identity, project switch and tenant boundary at ${String(width)}px`, async ({ page, context, request }) => {
    test.setTimeout(30_000);
    page.setDefaultTimeout(5000);
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route("**/*", (route) => new URL(route.request().url()).origin === "http://127.0.0.1:13100" ? route.continue() : route.abort());
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/login");
    await page.getByRole("button", { name: "Войти", exact: true }).click();
    await expect(page).toHaveURL(/\/workspaces/);
    await expect(page.getByRole("heading", { name: "Проекты", exact: true })).toBeVisible();
    const cookie = (await context.cookies()).find((row) => row.name === "seo_local_session");
    expect(cookie?.httpOnly).toBe(true);
    expect(cookie?.sameSite).toBe("Strict");
    expect(await page.evaluate(() => localStorage.length)).toBe(0);
    const workspaceForm = page.locator("section").filter({ has: page.getByRole("heading", { name: "Создать пространство", exact: true }) });
    const previousWorkspace = new URL(page.url()).searchParams.get("workspace");
    await workspaceForm.getByLabel("Название", { exact: true }).fill(`Synthetic e2e ${String(width)} ${String(Date.now())}`);
    await workspaceForm.getByRole("button", { name: "Создать пространство" }).click();
    await expect(page).toHaveURL((url) => Boolean(url.searchParams.get("workspace")) && url.searchParams.get("workspace") !== previousWorkspace);
    await expect(page.getByRole("heading", { name: "Создать проект", exact: true })).toBeVisible();
    const workspaceId = new URL(page.url()).searchParams.get("workspace");
    expect(workspaceId).toBeTruthy();
    if (cookie && workspaceId) cleanup = { token: cookie.value, workspaces: [workspaceId] };
    const projects: string[] = [];
    try {
      for (const name of ["Synthetic Alpha", "Synthetic Beta"]) {
        const form = page.locator("section").filter({ has: page.getByRole("heading", { name: "Создать проект", exact: true }) });
        await form.getByLabel("Название", { exact: true }).fill(name);
        await form.getByLabel("Основной URL").fill("https://example.com/");
        await form.getByRole("button", { name: "Создать проект", exact: true }).click();
        await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
        const id = new URL(page.url()).searchParams.get("project");
        if (id) projects.push(id);
      }
      const selector = page.getByRole("combobox", { name: "Проект", exact: true });
      await selector.selectOption({ label: "Synthetic Alpha" });
      await selector.locator("..").locator("..").getByRole("button", { name: "Открыть", exact: true }).click();
      await expect(page.getByRole("heading", { name: "Synthetic Alpha", exact: true })).toBeVisible();
      await page.reload();
      await expect(page.getByRole("heading", { name: "Synthetic Alpha", exact: true })).toBeVisible();
      await page.getByRole("link", { name: "English", exact: true }).click();
      await expect(page.getByRole("heading", { name: "Projects", exact: true })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.getByRole("button", { name: "Sign out", exact: true }).click();
      await expect(page).toHaveURL(/\/login/);
      await page.getByRole("combobox").selectOption("colleague");
      await page.getByRole("button", { name: "Войти", exact: true }).click();
      await expect(page).toHaveURL(/\/workspaces/);
      await page.goto(`/workspaces?workspace=${workspaceId ?? ""}&project=${projects[0] ?? ""}`);
      await expect(page.locator("main").getByRole("alert")).toBeVisible();
      await expect(page.getByRole("heading", { name: "Synthetic Alpha", exact: true })).toHaveCount(0);
      const unauthenticated = await request.get(`http://127.0.0.1:18100/api/v1/projects/${projects[0] ?? ""}`);
      expect(unauthenticated.status()).toBe(401);
      expect(errors).toEqual([]);
    } finally { /* Synthetic workspace cleanup runs in afterEach, including timeouts. */ }
  });
}

async function createdID(response: APIResponse): Promise<string> {
  expect(response.status()).toBe(201);
  const body: unknown = await response.json();
  if (body !== null && typeof body === "object" && "id" in body && typeof body.id === "string") return body.id;
  throw new Error("SYNTHETIC_FIXTURE_INVALID");
}

test("authorized deep links remain usable beyond the first cursor page", async ({ page, context, request }) => {
  await page.route("**/*", (route) => new URL(route.request().url()).origin === "http://127.0.0.1:13100" ? route.continue() : route.abort());
  await page.goto("/login");
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page).toHaveURL(/\/workspaces/);
  const token = (await context.cookies()).find((row) => row.name === "seo_local_session")?.value;
  if (!token) throw new Error("SYNTHETIC_SESSION_MISSING");
  const headers = { Authorization: `Bearer ${token}` };
  const workspaces: string[] = [];
  cleanup = { token, workspaces };
  for (let i = 0; i < 51; i++) {
    workspaces.push(await createdID(await request.post("http://127.0.0.1:18100/api/v1/workspaces", { headers, data: { name: `Synthetic cursor ${String(i)}`, timezone: "UTC" } })));
  }
  const workspace = [...workspaces].sort().at(-1);
  if (!workspace) throw new Error("SYNTHETIC_WORKSPACE_MISSING");
  const projects = new Map<string, string>();
  for (let i = 0; i < 51; i++) {
    const name = `Synthetic cursor project ${String(i)}`;
    const id = await createdID(await request.post(`http://127.0.0.1:18100/api/v1/workspaces/${workspace}/projects`, { headers, data: { name, primary_url: "https://example.com/", default_locale: "en", timezone: "UTC" } }));
    projects.set(id, name);
  }
  const project = [...projects.keys()].sort().at(-1);
  if (!project) throw new Error("SYNTHETIC_PROJECT_MISSING");
  const projectName = projects.get(project);
  if (!projectName) throw new Error("SYNTHETIC_PROJECT_MISSING");
  await page.goto(`/workspaces?workspace=${workspace}&project=${project}`);
  await expect(page.getByRole("heading", { name: projectName, exact: true })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Рабочее пространство", exact: true })).toHaveValue(workspace);
  await expect(page.getByRole("combobox", { name: "Проект", exact: true })).toHaveValue(project);
  await expect(page.locator("main").getByRole("alert")).toHaveCount(0);
});
