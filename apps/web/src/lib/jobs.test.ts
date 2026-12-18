import assert from "node:assert/strict";
import { test } from "node:test";
import { eventCursor, isJob, isJobPage, sseCursor, usd } from "./jobs.ts";
import { jobRoute } from "./jobs-route.ts";
import { shellCopy } from "./shell-copy.ts";
import { parseFlow } from "./audit-flow.ts";

const project = "00000000-0000-4000-8000-000000000001";
const id = "00000000-0000-4000-8000-000000000002";
const fixture = { schema_version: 1, synthetic: true, id, project_id: project, type: "provider.fixture", status: "partial", progress: { stage: "provider", processed: 1, discovered: 2, elapsed_seconds: 1, eta_seconds: null }, cancel_requested: false, error_code: null, retry_of: null, result_ref: null, created_at: "2026-12-08T00:00:00Z", started_at: null, finished_at: null, heartbeat_at: null, deadline_at: null, cost: { mode: "synthetic", reserved_usd: "1.000001", held_usd: "1.000001", actual_usd: null, state: "unknown" } };

await test("synthetic HTML crawl uses persisted discovery without inventing ETA or cost", () => {
  assert.equal(isJob({ ...fixture, type: "crawl.html", progress: { ...fixture.progress, stage: "crawl", processed: 1, discovered: 7 }, cost: null }, project), true);
  assert.equal(isJob({ ...fixture, type: "crawl.html", progress: { ...fixture.progress, stage: "crawl", processed: 8, discovered: 7 }, cost: null }, project), false);
});
await test("sampled JS/PSI job preserves explicit synthetic source and nullable cost", () => {
  assert.equal(isJob({ ...fixture, type: "crawl.enrich", progress: { ...fixture.progress, stage: "enrichment", processed: 1, discovered: 8 }, cost: null }, project), true);
  assert.equal(isJob({ ...fixture, type: "crawl.enrich", synthetic: false, progress: { ...fixture.progress, stage: "enrichment" } }, project), false);
});
await test("fixture flow validates bounds, explicit timezone and resume identity", () => {
  const read = (values: Record<string, string>) => (key: string) => values[key] ?? "";
  assert.equal(parseFlow(read({ mode: "quick", max_urls: "12", resume: id }))?.crawl_limits?.max_urls, 12);
  assert.equal(parseFlow(read({ max_urls: "50001" })), undefined);
  assert.equal(parseFlow(read({ max_urls: "1e3" })), undefined);
  assert.equal(parseFlow(read({ deadline_at: "2026-01-01T00:00:00" })), undefined);
  assert.equal(parseFlow(read({ resume: "other-project" })), undefined);
  assert.equal(isJob({ ...fixture, type: "audit.flow", progress: { ...fixture.progress, stage: "crawl", processed: 1, discovered: 3 }, cost: null }, project), true);
});
await test("job boundary rejects foreign scope, unknown schemas and invented numeric truth", () => {
  assert.ok(isJob(fixture, project));
  for (const override of [{ project_id: id }, { schema_version: 2 }, { synthetic: false }, { status: "published" }, { created_at: "yesterday" }, { progress: { ...fixture.progress, processed: 3 } }, { cost: { ...fixture.cost, actual_usd: 0 } }, { cost: { ...fixture.cost, state: "made-up" } }]) assert.equal(isJob({ ...fixture, ...override }, project), false);
  assert.ok(isJobPage({ items: [fixture], next_cursor: null }, project));
  assert.equal(isJobPage({ items: [fixture, fixture], next_cursor: null }, project), false);
  assert.equal(isJobPage({ items: [fixture], next_cursor: "oops" }, project), false);
  assert.equal(usd(null), "—"); assert.equal(usd("999999999999.000001"), "999999999999.000001 USD");
});
await test("SSE and poll share monotonic cursor; reject replay, malformed or foreign events", () => {
  const payload = { job_id: id, processed: 1 };
  const sse = `retry: 1000\n\nid: 9\nevent: job.progress\ndata: ${JSON.stringify(payload)}\n\n`;
  assert.equal(sseCursor(sse, id, 3), 9);
  assert.equal(sseCursor(": keep-alive\n\n", id, 9), 9);
  assert.equal(eventCursor({ items: [{ seq: 10, event_type: "job.finished", payload }], next_cursor: null }, id, 9), 10);
  assert.throws(() => sseCursor(sse, id, 9));
  assert.throws(() => sseCursor(sse, project, 0));
  assert.throws(() => sseCursor(sse.replace("job.progress", "job.injected"), id, 0));
  assert.throws(() => eventCursor({ items: [{ seq: 10, event_type: "job.progress", payload }], next_cursor: 12 }, id, 9));
});
await test("audit rule jobs use durable batches with nullable ETA and cost", () => {
  assert.equal(isJob({ ...fixture, type: "audit.rules", progress: { ...fixture.progress, stage: "rules", processed: 1, discovered: 5 }, cost: null }, project), true);
  assert.equal(isJob({ ...fixture, type: "audit.rules", synthetic: false, progress: { ...fixture.progress, stage: "rules" } }, project), false);
});
await test("Google grant jobs cannot be labelled as fixture jobs", () => {
  const job = {...fixture, type: "gsc.sync", synthetic: false, progress: {...fixture.progress, stage: "gsc"}};
  assert.ok(isJob(job, project));
  assert.equal(isJob({...job, synthetic: true}, project), false);
  assert.ok(isJob({...job, type: "gsc.inspect"}, project));
  assert.equal(isJob({...job, type: "gsc.inspect", synthetic: true}, project), false);
  assert.equal(isJob({...job, type: "gsc.fixture.sync"}, project), false);
});
await test("browser route only allows bounded reads and explicit cancellation", () => {
  const url = (query = "") => new URL(`http://127.0.0.1/jobs${query}`);
  assert.ok(jobRoute(project, [], url("?status=partial&limit=50"), "GET"));
  assert.ok(jobRoute(project, [id, "events", "poll"], url("?after=9&limit=50"), "GET"));
  assert.ok(jobRoute(project, [id, "cancel"], url(), "POST"));
  for (const [parts, query, method] of [[[], "?limit=100000", "GET"], [[], "?status=failed&status=running", "GET"], [[], "?cursor=evil", "GET"], [[id, "retry"], "", "POST"], [[], "", "POST"], [[id, "events", "poll"], "?after=-1", "GET"], [[id, "cancel"], "?extra=1", "POST"], [["..", "cancel"], "", "POST"]] as const) assert.equal(jobRoute(project, [...parts], url(query), method), false);
  assert.equal(jobRoute("https://example.com", [], url(), "GET"), false);
});
await test("RU and EN shell expose the same state and status keys", () => {
  assert.deepEqual(Object.keys(shellCopy.ru).sort(), Object.keys(shellCopy.en).sort());
  assert.deepEqual(Object.keys(shellCopy.ru.statuses).sort(), Object.keys(shellCopy.en.statuses).sort());
});
