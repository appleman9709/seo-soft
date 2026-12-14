import { identityClient } from "../../../../../../../lib/identity";
import { uuid } from "../../../../../../../lib/jobs";

const severities = ["critical", "high", "medium", "low", "info"] as const;
type Severity = typeof severities[number];
const priorities = ["P0", "P1", "P2", "P3"] as const;
type Priority = typeof priorities[number];
const statuses = ["open", "in_progress", "done"] as const;
type Status = typeof statuses[number];
type Context = { params: Promise<{ projectId: string; auditId: string }> };

export async function GET(request: Request, context: Context): Promise<Response> {
  const { projectId, auditId } = await context.params;
  const query = new URL(request.url).searchParams;
  const cursor = query.get("cursor");
  const severity = query.get("severity");
  const priority = query.get("priority"); const rule = query.get("rule_id"); const url = query.get("url"); const taskStatus = query.get("task_status");
  if (!uuid.test(projectId) || !uuid.test(auditId) || [...query.keys()].some((key) => !["cursor", "severity", "priority", "rule_id", "url", "task_status"].includes(key) || query.getAll(key).length !== 1) || (cursor !== null && !uuid.test(cursor)) || (severity !== null && !severities.some((s) => s === severity)) || (priority !== null && !priorities.some((s) => s === priority)) || (rule !== null && (!/^[a-z]+\.[a-z]+$/.test(rule) || rule.length > 64)) || (url !== null && (!url || url.length > 2048 || Array.from(url).some((c) => c.charCodeAt(0) < 32))) || (taskStatus !== null && !statuses.some((s) => s === taskStatus))) {
    return Response.json({ code: "INVALID_REQUEST" }, { status: 422, headers: { "Cache-Control": "no-store" } });
  }
  try {
    const client = await identityClient();
    const result = await client.GET("/api/v1/projects/{project_id}/audits/{audit_id}/export", {
      params: { path: { project_id: projectId, audit_id: auditId }, query: { limit: 50, ...(cursor ? { cursor } : {}), ...(severity ? { severity: severity as Severity } : {}), ...(priority ? { priority: priority as Priority } : {}), ...(rule ? { rule_id: rule } : {}), ...(url ? { url } : {}), ...(taskStatus ? { task_status: taskStatus as Status } : {}) } },
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(5000)]), parseAs: "text",
    });
    if (!result.response.ok || typeof result.data !== "string") return Response.json({ code: "EXPORT_UNAVAILABLE" }, { status: result.response.status, headers: { "Cache-Control": "no-store" } });
    return new Response(result.data, { headers: { "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": 'attachment; filename="audit-issues.csv"', "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" } });
  } catch { return Response.json({ code: "EXPORT_UNAVAILABLE" }, { status: 503, headers: { "Cache-Control": "no-store" } }); }
}
