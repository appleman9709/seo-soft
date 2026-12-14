import type { components } from "@seo-optimus/contracts/schema";
import { uuid } from "./jobs.ts";

export type Flow = components["schemas"]["FlowInput"];
type Reader = (name: string) => string;
export function parseFlow(read: Reader): Flow | undefined {
  const mode = read("mode") || "full";
  const strategy = read("strategy") || "mobile";
  if ((mode !== "full" && mode !== "quick") || (strategy !== "mobile" && strategy !== "desktop")) return undefined;
  const number = (name: string, fallback: number, min: number, max: number): number | undefined => {
    const raw = read(name);
    if (!raw) return fallback;
    if (!/^\d{1,9}$/.test(raw)) return undefined;
    const value = Number(raw);
    return Number.isSafeInteger(value) && value >= min && value <= max ? value : undefined;
  };
  const max_urls = number("max_urls", 5000, 1, 50000);
  const max_depth = number("max_depth", 20, 0, 100);
  const max_bytes = number("max_bytes", 67108864, 1024, 536870912);
  const max_documents = number("max_documents", 100, 1, 1000);
  const max_js_pages = number("max_js_pages", 100, 0, 200);
  const max_psi_samples = number("max_psi_samples", 20, 0, 50);
  const page_timeout_ms = number("page_timeout_ms", 5000, 500, 10000);
  const settle_ms = number("settle_ms", 300, 0, 1000);
  if ([max_urls, max_depth, max_bytes, max_documents, max_js_pages, max_psi_samples, page_timeout_ms, settle_ms].some((v) => v === undefined)) return undefined;
  const resumed = read("resume"); const deadline = read("deadline_at"); const retest = read("retest_issue");
  if (resumed && !uuid.test(resumed)) return undefined;
  if (retest && !uuid.test(retest)) return undefined;
  if (deadline && (!/(?:Z|[+-]\d{2}:\d{2})$/.test(deadline) || !Number.isFinite(Date.parse(deadline)))) return undefined;
  if (max_urls === undefined || max_depth === undefined || max_bytes === undefined || max_documents === undefined || max_js_pages === undefined || max_psi_samples === undefined || page_timeout_ms === undefined || settle_ms === undefined) return undefined;
  return { schema_version: 1, type: "audit.flow", synthetic: true, mode, strategy, resumed_from_id: resumed || null, retest_issue_id: retest || null, deadline_at: deadline || null, crawl_limits: { max_urls, max_depth, max_bytes, max_documents }, enrichment_limits: { max_js_pages, max_psi_samples, page_timeout_ms, settle_ms } };
}
