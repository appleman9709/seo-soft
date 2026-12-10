import { chromium } from "playwright";

// No network, credentials, mounted files, persistent profile or page-console IO.
let browser;
let watchdog;
try {
  let size = 0;
  const chunks = [];
  for await (const chunk of process.stdin) {
    size += chunk.length;
    if (size > 8388608) throw new Error("INPUT_LIMIT");
    chunks.push(chunk);
  }
  const input = JSON.parse(Buffer.concat(chunks).toString("utf8"));
  if (input.schema_version !== 1 || !Number.isInteger(input.timeout_ms) || input.timeout_ms < 500 || input.timeout_ms > 10000 || !Number.isInteger(input.settle_ms) || input.settle_ms < 0 || input.settle_ms > 1000 || !Array.isArray(input.assets) || input.assets.length > 32) throw new Error("INPUT_INVALID");
  const target = new URL(input.url);
  const allowed = url => {
    const parsed = new URL(url);
    return ["http:", "https:"].includes(parsed.protocol) && !parsed.username && !parsed.password && !parsed.port && parsed.origin === target.origin;
  };
  if (!allowed(input.url) || target.hostname !== "example.com") throw new Error("SCOPE_INVALID");
  const resources = new Map();
  let total = 0;
  for (const asset of [{ url: input.url, body: input.body, content_type: "text/html; charset=utf-8" }, ...input.assets]) {
    if (!allowed(asset.url) || typeof asset.body !== "string" || typeof asset.content_type !== "string") throw new Error("ASSET_INVALID");
    const body = Buffer.from(asset.body, "base64");
    total += body.length;
    if (body.length > 2097152 || total > 4194304 || resources.has(asset.url)) throw new Error("ASSET_LIMIT");
    resources.set(asset.url, { body, contentType: asset.content_type });
  }
  watchdog = setTimeout(() => process.exit(2), input.timeout_ms + 6500);
  browser = await chromium.launch({ chromiumSandbox: true, timeout: 5000, args: ["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"] });
  const context = await browser.newContext({ serviceWorkers: "block", acceptDownloads: false, viewport: { width: 1280, height: 720 } });
  let blocked = 0;
  let requests = 0;
  let scriptErrors = 0;
  let documentServed = false;
  let page;
  await context.routeWebSocket(/.*/, ws => { blocked++; ws.close(); });
  await context.route("**/*", async route => {
    requests++;
    const request = route.request();
    const url = request.url();
    const isDocument = request.isNavigationRequest();
    const navigationAllowed = !isDocument || (!documentServed && page && request.frame() === page.mainFrame() && url === input.url);
    if (requests > 64 || request.method() !== "GET" || !allowed(url) || !navigationAllowed || !resources.has(url)) {
      blocked++;
      await route.abort("blockedbyclient");
      return;
    }
    if (isDocument) documentServed = true;
    await route.fulfill({ status: 200, ...resources.get(url) });
  });
  context.on("page", popup => { if (page && popup !== page) { blocked++; void popup.close(); } });
  page = await context.newPage();
  page.on("pageerror", () => { scriptErrors++; });
  page.on("download", download => { blocked++; void download.cancel(); });
  page.on("dialog", dialog => { blocked++; void dialog.dismiss(); });
  let error = null;
  try {
    await page.goto(input.url, { waitUntil: "load", timeout: input.timeout_ms });
    if (input.settle_ms) await page.waitForTimeout(input.settle_ms);
  } catch { error = "JS_TIMEOUT"; }
  const html = await page.content();
  if (Buffer.byteLength(html) > 2097152) throw new Error("OUTPUT_LIMIT");
  if (page.url() !== input.url) error = "JS_NAVIGATION_BLOCKED";
  if (!error && blocked) error = "JS_RESOURCE_BLOCKED";
  if (!error && scriptErrors) error = "JS_SCRIPT_ERROR";
  const result = { schema_version: 1, html, blocked, requests, script_errors: scriptErrors, error_code: error, sandbox: true };
  await browser.close();
  browser = undefined;
  clearTimeout(watchdog);
  process.stdout.write(JSON.stringify(result) + "\n");
} catch {
  if (browser) await browser.close().catch(() => {});
  if (watchdog) clearTimeout(watchdog);
  process.stdout.write(JSON.stringify({ schema_version: 1, error_code: "JS_RENDER_FAILED" }) + "\n");
  process.exitCode = 1;
}
