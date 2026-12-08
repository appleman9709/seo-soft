import { isStatus, uuid } from "./jobs.ts";

export function jobRoute(project: string, parts: string[], url: URL, method: string): boolean {
  if (!uuid.test(project) || parts.length > 3) return false;
  const [job, action, tail] = parts;
  if (parts.length && (!job || !uuid.test(job))) return false;
  if (method === "POST") return parts.length === 2 && action === "cancel" && !url.search;
  if (method !== "GET" || (parts.length >= 2 && action !== "events") || (parts.length === 3 && tail !== "poll")) return false;
  const allowed = parts.length === 0 ? ["status", "cursor", "limit"] : parts.length >= 2 ? ["limit", ...(tail === "poll" ? ["after"] : [])] : [];
  for (const [key, value] of url.searchParams) {
    if (!allowed.includes(key) || url.searchParams.getAll(key).length !== 1) return false;
    if (key === "status" && !isStatus(value)) return false;
    if (key === "cursor" && !uuid.test(value)) return false;
    if (key === "limit" && value !== "50") return false;
    if (key === "after" && (!/^\d{1,15}$/.test(value) || !Number.isSafeInteger(Number(value)))) return false;
  }
  return true;
}
