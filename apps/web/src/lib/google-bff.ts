import type { createOperationalClient } from "@seo-optimus/contracts/client";

type Client = ReturnType<typeof createOperationalClient>;
export const cookieName = "__Host-gsc-session";
const headers = { "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" };
const nonce = /^[a-zA-Z0-9_-]{43}$/;
const uuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;
export function googleOrigin(value = process.env.GSC_WEB_ORIGIN) {
  if (!value || !URL.canParse(value)) return null;
  const url = new URL(value);
  return url.protocol === "https:" && url.origin === value ? value : null;
}

export function rejected(status = 400) {
  return new Response(null, {status, headers});
}

export async function startGoogle(client: Client, project: string, origin: string) {
  if (!uuid.test(project)) return rejected();
  const result = await client.POST("/api/v1/projects/{project_id}/integrations/gsc/connect", {
    params: {path: {project_id: project}}, signal: AbortSignal.timeout(5000),
  });
  const raw = result.response.headers.get("set-cookie")?.split(";")[0];
  const prefix = cookieName + "=" + project + ".";
  const url = result.data?.authorization_url;
  if (!raw?.startsWith(prefix) || !nonce.test(raw.slice(prefix.length)) || !url || !URL.canParse(url)) return rejected(502);
  const target = new URL(url);
  const redirects = target.searchParams.getAll("redirect_uri");
  if (target.origin !== "https://accounts.google.com" || target.username || target.password ||
    target.pathname !== "/o/oauth2/v2/auth" || redirects.length !== 1 ||
    redirects[0] !== origin + "/oauth/gsc/callback") return rejected(502);
  return Response.json({url: target.href}, {headers: {...headers,
    "Set-Cookie": raw + "; Path=/; Max-Age=600; Secure; HttpOnly; SameSite=Lax"}});
}

export async function finishGoogle(client: Client, params: URLSearchParams, cookie: string) {
  const [project, challenge, ...extra] = cookie.split(".");
  if (!project || !uuid.test(project) || !challenge || !nonce.test(challenge) || extra.length) return rejected();
  const back = "/projects/" + project + "/settings";
  const state = params.get("state");
  const code = params.get("code");
  let success = false;
  if (!params.has("error") && state && nonce.test(state) && code && code.length <= 4096 &&
      params.getAll("state").length === 1 && params.getAll("code").length === 1) {
    const result = await client.GET("/api/v1/oauth/gsc/callback", {
      params: {query: {state, code}}, headers: {Cookie: cookieName + "=" + cookie},
      redirect: "manual", signal: AbortSignal.timeout(15000),
    }).catch(() => undefined);
    success = result?.response.status === 303 && result.response.headers.get("location") === back;
  }
  return new Response(null, {status: 303, headers: {...headers,
    Location: success ? back : back + "?gsc_error=1",
    "Set-Cookie": cookieName + "=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Lax"}});
}

const grants = "/api/v1/projects/{project_id}/integrations/gsc/grants" as const;
type Grant = import("@seo-optimus/contracts/schema").components["schemas"]["GrantView"];

function validGrant(row: Grant | null) {
  return row && uuid.test(row.id) && ["pending", "active", "quarantined", "revoked"].includes(row.status);
}

export async function listGrants(client: Client, project: string, after?: string) {
  if (!uuid.test(project) || (after !== undefined && !uuid.test(after))) return null;
  const result = await client.GET(grants, {
    params: {path: {project_id: project}, query: after ? {after} : {}},
    signal: AbortSignal.timeout(5000),
  }).catch(() => undefined);
  const page = result?.data;
  if (!page || !Array.isArray(page.items) || page.items.length > 25 ||
      !page.items.every(validGrant) || (page.next_cursor !== null && !uuid.test(page.next_cursor))) return null;
  return {items: page.items.map(({id, status, property_id}) => ({id, status, ...(property_id ? {property_id} : {})})), next_cursor: page.next_cursor};
}

export async function revokeGrant(client: Client, project: string, id: string) {
  if (!uuid.test(project) || !uuid.test(id)) return rejected();
  const result = await client.DELETE("/api/v1/projects/{project_id}/integrations/gsc/grants/{grant_id}", {
    params: {path: {project_id: project, grant_id: id}}, signal: AbortSignal.timeout(15000),
  }).catch(() => undefined);
  const row = result?.data;
  if (!row || row.id !== id || !["revoked", "quarantined"].includes(row.status)) return rejected(502);
  return Response.json({id, status: row.status}, {headers});
}
