import { ProjectOverview } from "../../../../components/project-overview";
import { GscComparison } from "../../../../components/gsc-comparison";
import { GoogleGrants } from "../../../../components/google-grants";
import { GoogleConnect } from "../../../../components/google-connect";
import { googleOrigin } from "../../../../lib/google-bff";
import { GscFixture } from "../../../../components/gsc-fixture";
import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { identityClient, sessionCookie } from "../../../../lib/identity";
import { language } from "../../../../lib/identity-copy";
import { shellCopy } from "../../../../lib/shell-copy";
import { isStatus, uuid } from "../../../../lib/jobs";
import { Shell } from "../../../../components/shell";
import { JobsPanel } from "../../../../components/jobs-panel";
import { logout } from "../../../workspaces/actions";
import { shellExtras } from "../../../../lib/shell-copy";
import { AuditReport } from "../../../../components/audit-report";
import { AuditStart } from "../../../../components/audit-start";
import { TaskList } from "../../../../components/task-list";

export const dynamic = "force-dynamic";
export default async function ProjectPage({ params, searchParams }: { params: Promise<{ projectId: string; view: string }>; searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { projectId, view } = await params;
  if (!uuid.test(projectId) || (view !== "overview" && view !== "jobs" && view !== "settings" && view !== "audit" && view !== "tasks")) notFound();
  const query = await searchParams;
  const lang = language(query.lang); const t = shellCopy[lang];
  if (!(await cookies()).has(sessionCookie)) redirect(`/login?lang=${lang}`);
  const client = await identityClient();
  const result = await client.GET("/api/v1/projects/{project_id}", { params: { path: { project_id: projectId } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  if (result?.response.status === 401) redirect(`/login?lang=${lang}`);
  if (!result?.data) return <Shell lang={lang}><h1>{t.overview}</h1><p role="alert">{result?.response.status === 404 || result?.response.status === 403 ? t.forbidden : t.unavailable}</p><a href={`/projects/${projectId}/${view}?lang=${lang}`}>{t.retry}</a></Shell>;
  const project = result.data;
  const [access, projects] = await Promise.all([
    client.GET("/api/v1/projects/{project_id}/access", { params: { path: { project_id: projectId } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined),
    client.GET("/api/v1/workspaces/{workspace_id}/projects", { params: { path: { workspace_id: project.workspace_id }, query: { limit: 50 } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined),
  ]);
  if (!access?.data) return <Shell lang={lang}><h1>{t.overview}</h1><p role="alert">{t.unavailable}</p></Shell>;
  const choices = projects?.data?.items ?? [];
  const selectedChoices = choices.some((row) => row.id === project.id) ? choices : [...choices, project];
  const status = typeof query.status === "string" && isStatus(query.status) ? query.status : undefined;
  const cursor = typeof query.cursor === "string" && uuid.test(query.cursor) ? query.cursor : undefined;
  const job = typeof query.job === "string" && uuid.test(query.job) ? query.job : undefined;
  const invalid = Boolean((query.status && !status) || (query.cursor && !cursor) || (query.job && !job));
  const canEdit = access.data.permissions.includes("edit");
  const comparison = view === "overview" && query.integration !== undefined;
  const comparisonParams = new URLSearchParams();
  if (view === "overview") for (const key of ["site", "integration", "source", "grain", "start", "end", "group_by", "page", "query", "country", "device", "report_cursor"]) {
    const value = query[key];
    if (typeof value === "string") comparisonParams.set(key, value);
  }
  const languageHref = `/projects/${project.id}/${view}?${new URLSearchParams({ ...Object.fromEntries(comparisonParams), lang: lang === "ru" ? "en" : "ru", ...(status ? { status } : {}), ...(cursor ? { cursor } : {}), ...(job ? { job } : {}) }).toString()}`;
  return <Shell key={project.id} lang={lang} project={project} choices={selectedChoices} canEdit={canEdit} view={view} languageHref={languageHref}>
    <div className="page-heading"><p className="eyebrow">{project.name}</p><h1>{t[view]}</h1></div>
    <form className="account-action" action={logout}><input type="hidden" name="lang" value={lang} /><button className="text-button">{shellExtras[lang].logout}</button></form>
    {view === "settings" && access.data.permissions.includes("admin") && googleOrigin() ? <GoogleConnect project={project.id} ru={lang === "ru"} failed={query.gsc_error === "1"}><GoogleGrants project={project.id} ru={lang === "ru"} cursor={query.grant_after} /></GoogleConnect> : null}
    {view === "settings" && access.data.permissions.includes("admin") ? <GscFixture project={project.id} lang={lang} failed={query.fixture_error === "1"} /> : null}
    {!projects?.data ? <p role="alert">{t.unavailable}</p> : null}
    {view === "audit" ? <><AuditStart project={project.id} lang={lang} query={query} canEdit={canEdit} /><AuditReport project={project.id} lang={lang} query={query} canEdit={canEdit} /></> : view === "tasks" ? <TaskList project={project.id} lang={lang} query={query} /> : view === "jobs" ? <JobsPanel key={`${project.id}:${status ?? ""}:${cursor ?? ""}:${job ?? ""}`} project={project.id} lang={lang} canEdit={canEdit} {...(status ? { status } : {})} {...(cursor ? { cursor } : {})} {...(job ? { initialJob: job } : {})} invalid={invalid} /> : <>
      {comparison ? <GscComparison project={project.id} lang={lang} query={query} /> : view === "overview" ? <ProjectOverview project={project.id} lang={lang} query={query} canEdit={canEdit} admin={access.data.permissions.includes("admin")} /> : null}
      <section><h2>{project.name}</h2><p className="muted">{t.source}</p><dl className="facts"><div><dt>URL</dt><dd>{project.primary_url}</dd></div><div><dt>{t.locale}</dt><dd>{project.default_locale}</dd></div><div><dt>{t.timezone}</dt><dd>{project.timezone}</dd></div><div><dt>{t.budget}</dt><dd>{project.monthly_budget_usd} USD</dd></div><div><dt>{t.role}</dt><dd>{access.data.role}</dd></div></dl><a href={`/workspaces?${new URLSearchParams({ lang, workspace: project.workspace_id, project: project.id }).toString()}`}>{t.manage}</a></section>
    </>}
  </Shell>;
}
