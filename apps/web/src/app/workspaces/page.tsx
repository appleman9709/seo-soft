import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { identityClient, sessionCookie } from "../../lib/identity";
import { copy, language } from "../../lib/identity-copy";
import { Shell } from "../../components/shell";
import { createProject, createWorkspace, logout, addDomain, verifyDomain } from "./actions";

export const dynamic = "force-dynamic";

export default async function Workspaces({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const lang = language(params.lang);
  const t = copy[lang];
  if (!(await cookies()).has(sessionCookie)) redirect(`/login?lang=${lang}`);
  const client = await identityClient();
  const me = await client.GET("/api/v1/me", { signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  const result = await client.GET("/api/v1/workspaces", { params: { query: typeof params.workspace_cursor === "string" ? { cursor: params.workspace_cursor } : {} }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  if (result?.response.status === 401) redirect(`/login?lang=${lang}`);
  if (!result?.data) return <main lang={lang}><h1>{t.title}</h1><p role="alert">{t.unavailable}</p><a href="/workspaces">{t.select}</a></main>;
  const requestedWorkspace = typeof params.workspace === "string" && params.workspace ? params.workspace : undefined;
  const directWorkspace = requestedWorkspace && !result.data.items.some((row) => row.id === requestedWorkspace) ? await client.GET("/api/v1/workspaces/{workspace_id}", { params: { path: { workspace_id: requestedWorkspace } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined) : undefined;
  const workspace = result.data.items.find((row) => row.id === requestedWorkspace) ?? directWorkspace?.data ?? (requestedWorkspace ? undefined : result.data.items[0]);
  const workspaceOptions = workspace && !result.data.items.some((row) => row.id === workspace.id) ? [...result.data.items, workspace] : result.data.items;
  const owner = workspace?.owner_id === me?.data?.id;
  const projectResult = workspace ? await client.GET("/api/v1/workspaces/{workspace_id}/projects", { params: { path: { workspace_id: workspace.id }, query: typeof params.project_cursor === "string" ? { cursor: params.project_cursor } : {} }, signal: AbortSignal.timeout(5000) }).catch(() => undefined) : undefined;
  const projects = projectResult?.data?.items ?? [];
  const selected = typeof params.project === "string" ? params.project : projects[0]?.id;
  const detail = selected ? await client.GET("/api/v1/projects/{project_id}", { params: { path: { project_id: selected } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined) : undefined;
  const project = detail?.data?.workspace_id === workspace?.id ? detail?.data : undefined;
  const projectOptions = project && !projects.some((row) => row.id === project.id) ? [...projects, project] : projects;
  const domainResult = project ? await client.GET("/api/v1/projects/{project_id}/domains", { params: { path: { project_id: project.id } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined) : undefined;
  const marketResult = project ? await client.GET("/api/v1/projects/{project_id}/markets", { params: { path: { project_id: project.id } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined) : undefined;
  const hidden = <><input type="hidden" name="lang" value={lang} /><input type="hidden" name="workspace" value={workspace?.id ?? ""} /><input type="hidden" name="project" value={project?.id ?? ""} /></>;
  return <Shell lang={lang} languageHref={`/workspaces?${new URLSearchParams({ lang: lang === "ru" ? "en" : "ru", workspace: workspace?.id ?? "", project: project?.id ?? "" }).toString()}`}>
    <h1>{t.title}</h1>{me?.data?.auth_mode === "local_mock" && <p>{t.mock}</p>}<form action={logout}><button>{t.logout}</button></form>
    {params.error || (params.workspace && !workspace) || (selected && !project) || (workspace && !projectResult?.data) ? <p role="alert">{t.error}</p> : null}
    {result.data.items.length ? <form action="/workspaces"><input type="hidden" name="lang" value={lang} /><label>{t.workspace}<select name="workspace" defaultValue={workspace?.id}>{workspaceOptions.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label><button>{t.select}</button></form> : <p>{t.emptyWorkspace}</p>}
    {result.data.next_cursor ? <a href={`/workspaces?${new URLSearchParams({ lang, workspace_cursor: result.data.next_cursor }).toString()}`}>{t.next}</a> : null}
    <section><h2>{t.createWorkspace}</h2><form action={createWorkspace}>{hidden}<label>{t.name}<input name="name" required maxLength={120} /></label><label>{t.timezone}<input name="timezone" defaultValue="UTC" required /></label><button>{t.createWorkspace}</button></form></section>
    {workspace ? <>
      {projects.length ? <form action="/workspaces"><input type="hidden" name="lang" value={lang} /><input type="hidden" name="workspace" value={workspace.id} /><label>{t.project}<select name="project" defaultValue={project?.id}>{projectOptions.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label><button>{t.select}</button></form> : <p>{t.empty}</p>}
      {projectResult?.data?.next_cursor ? <a href={`/workspaces?${new URLSearchParams({ lang, workspace: workspace.id, project_cursor: projectResult.data.next_cursor }).toString()}`}>{t.next}</a> : null}
      {owner ? <section><h2>{t.createProject}</h2><form action={createProject}>{hidden}<label>{t.name}<input name="name" required maxLength={120} /></label><label>{t.url}<input type="url" name="url" placeholder="https://example.com" required /></label><label>{t.locale}<input name="locale" defaultValue="ru-KZ" required /></label><label>{t.timezone}<input name="timezone" defaultValue={workspace.timezone} required /></label><button>{t.createProject}</button></form></section> : null}
    </> : null}
    {project ? <section aria-label={t.settings}><h2>{project.name}</h2><a href={`/projects/${project.id}/overview?lang=${lang}`}>{lang === "ru" ? "Обзор проекта" : "Project overview"}</a><p>{t.source}</p><dl><div><dt>URL</dt><dd>{project.primary_url}</dd></div><div><dt>{t.locale}</dt><dd>{project.default_locale}</dd></div><div><dt>{t.timezone}</dt><dd>{project.timezone}</dd></div><div><dt>{t.budget}</dt><dd>{project.monthly_budget_usd}</dd></div></dl>
      <h3>{t.domains}</h3>{domainResult?.data ? <ul>{domainResult.data.items.map((row) => <li key={row.id}><strong>{row.hostname}</strong> · {row.verified_at ? t.verified : t.unverified}{owner && row.scope === "owned" ? <><p>{t.proof}: _seo-optimus.{row.hostname}</p><code>seo-optimus-verification={row.verification_token}</code><form action={verifyDomain}>{hidden}<input type="hidden" name="domain" value={row.id} /><button>{t.verify}</button></form></> : null}</li>)}</ul> : <p role="alert">{t.unavailable}</p>}
      {owner ? <form action={addDomain}>{hidden}<label>{t.hostname}<input name="hostname" required /></label><label>{t.scope}<select name="scope"><option value="owned">{t.owned}</option><option value="competitor">{t.competitor}</option></select></label><button>{t.addDomain}</button></form> : null}
      <h3>{t.markets}</h3>{marketResult?.data ? <ul>{marketResult.data.items.map((row) => <li key={row.id}>{row.engine} · {row.country} · {row.location_code} · {row.language} · {row.device}</li>)}</ul> : <p role="alert">{t.unavailable}</p>}
    </section> : null}
  </Shell>;
}
