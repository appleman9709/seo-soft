import { expect, test } from "@playwright/test";

test("strict per-request CSP blocks injected inline handlers while the app hydrates", async ({ page }) => {
  const response = await page.goto("/login");
  const csp = response?.headers()["content-security-policy"] ?? "";
  expect(csp).toContain("frame-ancestors 'none'");
  expect(csp).not.toContain("unsafe-inline");
  expect(csp).not.toContain("unsafe-eval");
  expect(response?.headers()["x-content-type-options"]).toBe("nosniff");
  expect(response?.headers()["referrer-policy"]).toBe("no-referrer");
  const nonce = /'nonce-([^']+)'/.exec(csp)?.[1];
  expect(nonce).toBeTruthy();
  expect(await page.locator("script[nonce]").count()).toBeGreaterThan(0);
  await page.evaluate(() => {
    document.addEventListener("securitypolicyviolation", (event) => {
      if (event.effectiveDirective.startsWith("script-src")) document.documentElement.dataset.syntheticBlocked = "yes";
    });
    const injected = document.createElement("img");
    injected.setAttribute("onerror", 'document.documentElement.dataset.syntheticInjection = "ran"');
    injected.src = "/synthetic-missing-image.png";
    document.body.append(injected);
  });
  await expect(page.locator("html")).toHaveAttribute("data-synthetic-blocked", "yes");
  expect(await page.evaluate(() => document.documentElement.dataset.syntheticInjection)).toBeUndefined();
  const next = await page.reload();
  expect(next?.headers()["content-security-policy"]).not.toContain(`'nonce-${nonce ?? ""}'`);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page).toHaveURL(/\/workspaces/);
});

test("cookie writes reject missing/foreign Origin and bound payloads", async ({ context }) => {
  const url = "http://127.0.0.1:13100/api/preferences";
  expect((await context.request.post(url, { data: { theme: "dark" } })).status()).toBe(403);
  expect((await context.request.post(url, { headers: { Origin: "https://evil.com" }, data: { theme: "dark" } })).status()).toBe(403);
  const headers = { Origin: "http://127.0.0.1:13100" };
  expect((await context.request.post(url, { headers, data: { theme: "dark", extra: true } })).status()).toBe(422);
  expect((await context.request.post(url, { headers, data: { theme: "x".repeat(2000) } })).status()).toBe(413);
  expect((await context.cookies()).some((cookie) => cookie.name === "seo_ui_theme")).toBe(false);
  const cancel = `http://127.0.0.1:13100/api/projects/${crypto.randomUUID()}/jobs/${crypto.randomUUID()}/cancel`;
  expect((await context.request.post(cancel, { headers: { Origin: "https://evil.com" } })).status()).toBe(403);
});
