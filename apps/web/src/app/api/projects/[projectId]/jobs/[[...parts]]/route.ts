import { identityClient } from "../../../../../../lib/identity";
import { getWebConfig } from "../../../../../../lib/config";
import { jobRoute } from "../../../../../../lib/jobs-route";
import { isStatus } from "../../../../../../lib/jobs";

type Context = { params: Promise<{ projectId: string; parts?: string[] }> };
const options = { "Cache-Control": "no-store" };
function problem(status: number): Response { return Response.json({ code: status === 422 ? "INVALID_REQUEST" : "JOBS_UNAVAILABLE" }, { status, headers: options }); }
async function handle(request: Request, context: Context): Promise<Response> {
  const { projectId, parts = [] } = await context.params;
  const url = new URL(request.url);
  if (!jobRoute(projectId, parts, url, request.method)) return problem(422);
  if (request.method === "POST" && request.headers.get("origin") !== `http://127.0.0.1:${String(getWebConfig().webPort)}`) return problem(403);
  const client = await identityClient();
  const path = { project_id: projectId, job_id: parts[0] ?? "" };
  const signal = AbortSignal.any([request.signal, AbortSignal.timeout(5000)]);
  try {
    if (request.method === "POST") {
      const result = await client.POST("/api/v1/projects/{project_id}/jobs/{job_id}/cancel", { params: { path }, signal });
      return result.data ? Response.json(result.data, { headers: options }) : problem(result.response.status);
    }
    if (!parts.length) {
      const status = url.searchParams.get("status");
      const cursor = url.searchParams.get("cursor");
      const result = await client.GET("/api/v1/projects/{project_id}/jobs", { params: { path, query: { limit: 50, ...(status && isStatus(status) ? { status } : {}), ...(cursor ? { cursor } : {}) } }, signal });
      return result.data ? Response.json(result.data, { headers: options }) : problem(result.response.status);
    }
    if (parts.length === 1) {
      const result = await client.GET("/api/v1/projects/{project_id}/jobs/{job_id}", { params: { path }, signal });
      return result.data ? Response.json(result.data, { headers: options }) : problem(result.response.status);
    }
    if (parts[2] === "poll") {
      const result = await client.GET("/api/v1/projects/{project_id}/jobs/{job_id}/events/poll", { params: { path, query: { after: Number(url.searchParams.get("after") ?? "0"), limit: 50 } }, signal });
      return result.data ? Response.json(result.data, { headers: options }) : problem(result.response.status);
    }
    const last = request.headers.get("last-event-id") ?? "0";
    if (!/^\d{1,15}$/.test(last)) return problem(422);
    const result = await client.GET("/api/v1/projects/{project_id}/jobs/{job_id}/events", { params: { path, query: { limit: 50 }, header: { "Last-Event-ID": Number(last) } }, signal, parseAs: "text" });
    return result.response.ok && typeof result.data === "string" ? new Response(result.data, { headers: { ...options, "Content-Type": "text/event-stream", "X-Accel-Buffering": "no" } }) : problem(result.response.status);
  } catch { return problem(503); }
}
export const GET = handle;
export const POST = handle;
