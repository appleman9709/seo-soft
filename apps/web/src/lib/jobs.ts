import type { components } from "@seo-optimus/contracts/schema";

export type Job = components["schemas"]["JobOut"];
export type JobPage = { items: Job[]; next_cursor: string | null };
export const statuses = ["queued", "running", "retry_wait", "succeeded", "partial", "failed", "canceled"] as const;
export type Status = typeof statuses[number];
export const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export function isStatus(value: string): value is Status { return statuses.some((status) => status === value); }
export function terminal(job: Job): boolean { return ["succeeded", "partial", "failed", "canceled"].includes(job.status); }
function record(value: unknown): value is Record<string, unknown> { return typeof value === "object" && value !== null && !Array.isArray(value); }
function date(value: unknown): boolean { return typeof value === "string" && /(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value)); }
function money(value: unknown): value is string { return typeof value === "string" && /^\d{1,18}(?:\.\d{1,6})?$/.test(value); }
function count(value: unknown): value is number { return Number.isSafeInteger(value) && typeof value === "number" && value >= 0; }
export function isJob(value: unknown, project: string): value is Job {
  if (!record(value) || value.schema_version !== 1 || value.synthetic !== (value.type !== "gsc.sync" && value.type !== "gsc.inspect") || value.project_id !== project || typeof value.id !== "string" || !uuid.test(value.id) || typeof value.status !== "string" || !isStatus(value.status) || !["system.checkpoint", "provider.fixture", "crawl.html", "crawl.enrich", "audit.rules", "audit.flow", "gsc.fixture.sync", "gsc.sync", "gsc.inspect"].includes(String(value.type))) return false;
  const p = value.progress;
  if (!record(p) || !["checkpoint", "provider", "crawl", "enrichment", "rules", "gsc"].includes(String(p.stage)) || !count(p.processed) || !count(p.discovered) || p.processed > p.discovered || typeof p.elapsed_seconds !== "number" || !Number.isFinite(p.elapsed_seconds) || p.elapsed_seconds < 0 || !(p.eta_seconds === null || (typeof p.eta_seconds === "number" && Number.isFinite(p.eta_seconds) && p.eta_seconds >= 0))) return false;
  if (typeof value.cancel_requested !== "boolean" || !(value.error_code === null || (typeof value.error_code === "string" && /^[A-Z0-9_]{1,100}$/.test(value.error_code))) || !date(value.created_at)) return false;
  if (![value.started_at, value.finished_at, value.heartbeat_at, value.deadline_at].every((v) => v === null || date(v)) || !(value.retry_of === null || (typeof value.retry_of === "string" && uuid.test(value.retry_of))) || !(value.result_ref === null || (record(value.result_ref) && Object.values(value.result_ref).every((v) => typeof v === "string" || typeof v === "number")))) return false;
  const c = value.cost;
  return c === null || (record(c) && c.mode === "synthetic" && ["reserved", "unknown", "settled", "released"].includes(String(c.state)) && money(c.reserved_usd) && money(c.held_usd) && (c.actual_usd === null || money(c.actual_usd)));
}
export function isJobPage(value: unknown, project: string): value is JobPage {
  return record(value) && Array.isArray(value.items) && value.items.length <= 50 && value.items.every((row: unknown) => isJob(row, project)) && new Set(value.items.map((row: Job) => row.id)).size === value.items.length && (value.next_cursor === null || (typeof value.next_cursor === "string" && uuid.test(value.next_cursor)));
}
const eventTypes = ["job.queued", "job.started", "job.progress", "job.cancel_requested", "job.retry_wait", "job.finished"];
export function eventCursor(value: unknown, job: string, after: number): number {
  if (!record(value) || !Array.isArray(value.items) || value.items.length > 50) throw Error("INVALID_RESPONSE");
  let cursor = after;
  for (const row of value.items as unknown[]) {
    if (!record(row) || !count(row.seq) || row.seq <= cursor || !eventTypes.includes(String(row.event_type)) || !record(row.payload) || row.payload.job_id !== job) throw Error("INVALID_RESPONSE");
    cursor = row.seq;
  }
  if (!(value.next_cursor === null || value.next_cursor === cursor)) throw Error("INVALID_RESPONSE");
  return cursor;
}
export function sseCursor(body: string, job: string, after: number): number {
  if (body.length > 262144) throw Error("INVALID_RESPONSE");
  const items: unknown[] = [];
  for (const block of body.replaceAll("\r\n", "\n").split("\n\n")) {
    const lines = block.split("\n");
    const data = lines.filter((line) => line.startsWith("data: ")).map((line) => line.slice(6)).join("\n");
    if (!data) continue;
    items.push({ seq: Number(lines.find((line) => line.startsWith("id: "))?.slice(4)), event_type: lines.find((line) => line.startsWith("event: "))?.slice(7), payload: JSON.parse(data) as unknown });
  }
  return eventCursor({ items, next_cursor: null }, job, after);
}
export function usd(value: string | null): string { return value === null ? "—" : `${value} USD`; }

export class JobsError extends Error {
  readonly status: number;
  constructor(status: number) { super("JOBS_REQUEST_FAILED"); this.status = status; }
}
export async function jobsFetch(url: string, signal: AbortSignal, init: RequestInit = {}): Promise<Response> {
  const response = await fetch(url, { ...init, signal, cache: "no-store", credentials: "same-origin", redirect: "error" });
  if (!response.ok) throw new JobsError(response.status);
  return response;
}
