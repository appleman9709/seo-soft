import type { components } from "@seo-optimus/contracts/schema";
import { getWebConfig } from "../lib/config";
import { identityClient } from "../lib/identity";
import { uuid } from "../lib/jobs";
import { shellCopy, type Lang } from "../lib/shell-copy";

type Comparison = components["schemas"]["Comparison"];
type Query = Record<string, string | string[] | undefined>;

function ClickTrend({report, ru}: {report: Comparison; ru: boolean}) {
  const peak = Math.max(...report.series.map(row => row.clicks ?? -1));
  const max = Math.max(1, peak);
  const width = 600 / report.series.length;
  const title = ru ? "Клики по дням" : "Daily clicks";
  return <figure className="click-trend">
    <figcaption>{title} · {ru ? "максимум" : "peak"}: {peak < 0 ? "—" : peak}</figcaption>
    <svg viewBox="0 0 600 90" role="img" aria-label={title}>
      {report.series.map((row, i) => {
        const x = i * width + width / 2;
        if (row.clicks == null) return <path key={row.date} d={`M${String(x - 2)} 83 l4 4 m0 -4 l-4 4`} stroke="currentColor" />;
        const height = 80 * row.clicks / max;
        const bar = Math.min(width * 0.74, 38);
        return <rect key={row.date} x={x - bar / 2} y={84 - height} width={bar} height={height + 2} rx={1}
          className={row.status === "provisional" ? "provisional" : "final"}>
          <title>{row.date}: {row.clicks}</title>
        </rect>;
      })}
    </svg>
    {report.coverage.missing_dates.length > 0 && <small>{ru ? "× — нет данных" : "× — missing data"}</small>}
    {report.coverage.partial_dates.length > 0 && <p className="warning">{ru ? "Предварительные данные" : "Provisional data"}: {report.coverage.partial_dates.join(", ")}</p>}
    <div className="dash-between muted"><span>{report.start}</span><span>{report.end}</span></div>
  </figure>;
}

export async function ProjectOverview({project, lang, query, canEdit, admin}: {
  project: string; lang: Lang; query: Query; canEdit: boolean; admin: boolean;
}) {
  const ru = lang === "ru";
  const t = shellCopy[lang];
  const fixture = getWebConfig().devAuthEnabled;
  const {site, start, end} = query;
  const base = `/projects/${project}`;
  const reset = `${base}/overview?lang=${lang}`;
  const invalid = (site !== undefined && (typeof site !== "string" || !uuid.test(site))) ||
    (start !== undefined && typeof start !== "string") || (end !== undefined && typeof end !== "string");
  const response = invalid ? null : await (await identityClient()).GET("/api/v1/projects/{project_id}/overview", {
    params: {path: {project_id: project}, query: {
      source: fixture ? "fixture" : "google_search_console",
      ...(typeof site === "string" ? {integration_id: site} : {}),
      ...(typeof start === "string" ? {start} : {}), ...(typeof end === "string" ? {end} : {}),
    }}, signal: AbortSignal.timeout(10000),
  }).catch(() => undefined);
  if (!response?.data || response.data.project_id !== project) return <section>
    <p role="alert">{invalid || response?.response.status === 422 ? (ru ? "Проверьте даты и источник." : "Check the dates and source.") : t.unavailable}</p>
    <a href={reset}>{ru ? "Сбросить фильтры" : "Reset filters"}</a>
  </section>;
  const {gsc, sites, audit, source} = response.data;
  const format = new Intl.NumberFormat(ru ? "ru-RU" : "en-US", {maximumFractionDigits: 2});
  const signed = new Intl.NumberFormat(ru ? "ru-RU" : "en-US", {maximumFractionDigits: 2, signDisplay: "exceptZero"});
  const percent = (n: number | null) => n == null ? "—" : format.format(100 * n) + "%";
  const names = ru ? {clicks:"Клики", impressions:"Показы", ctr:"CTR", position:"Средняя позиция"} :
    {clicks:"Clicks", impressions:"Impressions", ctr:"CTR", position:"Average position"};
  const auditUrl = `${base}/audit?lang=${lang}`;
  return <div className="project-dashboard">
    <div className="dash-between">
      <strong className="badge">{source === "fixture" ? (ru ? "Тестовые данные" : "Sample data") : (ru ? "Сохранённые данные" : "Saved data")}</strong>
      <a className="button" href={auditUrl}>{canEdit ? (ru ? "Запустить аудит" : "Run audit") : t.audit}</a>
    </div>
    <section aria-labelledby="search-performance">
      <h2 id="search-performance">Google Search Console · Web</h2>
      {!gsc ? <>
        <p>{fixture && !admin ? (ru ? "Тестовые подключения доступны владельцу." : "Only the owner can access sample connections.") :
          (ru ? "Нет сохранённых итогов по сайту. Нужен импорт среза «Весь сайт»." : "No saved property totals. Import the property total breakdown.")}</p>
        {admin && <a href={`${base}/settings?lang=${lang}`}>{ru ? "Настроить импорт" : "Manage imports"}</a>}
      </> : <>
        <form className="dashboard-range">
          <input type="hidden" name="lang" value={lang} />
          <label>{ru ? "Подключение" : "Connection"}<select name="site" defaultValue={gsc.integration_id}>
            {sites.map(item => <option key={item.integration_id} value={item.integration_id}>{item.integration_id.slice(0, 8)} · {item.last_day}</option>)}
          </select></label>
          <label>{ru ? "Начало" : "Start date"}<input type="date" name="start" required defaultValue={gsc.start} /></label>
          <label>{ru ? "Конец" : "End date"}<input type="date" name="end" required defaultValue={gsc.end} /></label>
          <button>{ru ? "Применить" : "Apply"}</button>
          <a href={reset}>{ru ? "Последние данные" : "Latest data"}</a>
        </form>
        <p className="muted">{ru ? "Сравнение с периодом" : "Compared with"} {gsc.previous.start} – {gsc.previous.end}</p>
        <dl className="dashboard-metrics">
          {(["clicks","impressions","ctr","position"] as const).map(key => {
            const value = gsc.totals[key];
            const change = gsc.delta[key];
            return <div key={key}><dt>{names[key]}</dt>
              <dd>{value == null ? "—" : key === "ctr" ? percent(value) : format.format(value)}</dd>
              <dd className="muted">Δ {change == null ? "—" : key === "ctr" ? signed.format(change * 100) + (ru ? " п. п." : " pp") : signed.format(change)}</dd>
            </div>;
          })}
        </dl>
        <p>{ru ? "Финальные дни" : "Final days"}: {gsc.series.filter(day => day.status === "final").length} / {gsc.series.length}
          {" · "}{ru ? "Последний финальный день" : "Last final day"}: {gsc.coverage.latest_final_date ?? "—"}</p>
        {gsc.totals.clicks == null && <p className="notice warning">{ru ? "Итоги неполного периода скрыты." : "Incomplete period totals are hidden."}
          {" "}{ru ? "Пропуски" : "Missing"}: {gsc.coverage.missing_dates.length} · {ru ? "Предварительные" : "Provisional"}: {gsc.coverage.partial_dates.length}</p>}
        {gsc.previous.totals.clicks == null && <p className="muted">{ru ? "Недостаточно данных за прошлый период для сравнения." : "Previous period data is incomplete. Changes are unavailable."}</p>}
        <ClickTrend report={gsc} ru={ru} />
        <a href={`${base}/overview?${new URLSearchParams({lang, integration:gsc.integration_id, source:fixture ? "fixture" : "google", grain:"total", start:gsc.start,end:gsc.end}).toString()}`}>
          {ru ? "Сравнение и детализация" : "Compare and explore"}
        </a>
      </>}
    </section>
    <div className="dashboard-audit">
      <section aria-labelledby="recent-audit">
        <h2 id="recent-audit">{ru ? "Последний аудит" : "Latest audit"}</h2>
        {!audit ? <p>{ru ? "Завершённых аудитов пока нет." : "No finished audits yet."}</p> : <>
          <p>{audit.created_at.slice(0,10)} · {audit.mode} · {t.statuses[audit.status]}</p>
          <dl className="facts">
            <div><dt>{ru ? "Покрытие обхода" : "Crawl coverage"}</dt><dd>{percent(audit.crawl_coverage)}</dd></div>
            <div><dt>{ru ? "Покрытие проверок" : "Check coverage"}</dt><dd>{percent(audit.coverage.ratio)}</dd></div>
          </dl>
          <p>{ru ? "Загружено" : "Fetched"}: {audit.fetched} / {audit.discovered} · {ru ? "Заблокировано" : "Blocked"}: {audit.blocked}</p>
          {!audit.coverage.complete && <p className="warning">{ru ? "Неполное покрытие" : "Partial coverage"} · {ru ? "Неизвестно" : "Unknown"}: {audit.coverage.unknown}</p>}
          <a href={auditUrl + "&audit=" + audit.id}>{ru ? "Открыть отчёт" : "Open report"}</a>
        </>}
      </section>
      <section aria-labelledby="open-issues">
        <h2 id="open-issues">{ru ? "Открытые проблемы" : "Open issues"} · {audit?.open_count ?? "—"}</h2>
        {audit?.open_count == null ? <p>{ru ? "Нет итогового списка проблем." : "No grouped issue list available."}</p> : <>
          {audit.top_issues.map(issue => <p className="dash-between" key={issue.id}>
            <a href={auditUrl + "&audit=" + audit.id + "&issue=" + issue.id}>{issue.priority} · {issue.rule_id}</a>
            <span>{issue.affected_count} URL</span></p>)}
          <p className="muted">{ru ? "Группы последнего аудита без завершённой задачи. Исправление подтверждается перепроверкой." : "Latest audit groups without a completed task. Retest to confirm fixes."}</p>
        </>}
        <a href={`${base}/tasks?lang=${lang}`}>{t.tasks}</a>
      </section>
    </div>
  </div>;
}
