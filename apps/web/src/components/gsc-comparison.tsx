import type { components } from "@seo-optimus/contracts/schema";
import { GscAnomalies } from "./gsc-anomalies";
import { GscFilters } from "./gsc-filters";
import { identityClient } from "../lib/identity";
import { uuid } from "../lib/jobs";
import type { Lang } from "../lib/shell-copy";

type Grain = components["schemas"]["Grain"];
type Values = components["schemas"]["Values"];
const grains: Record<Grain, [string, string]> = {
  total: ["Весь сайт", "Property total"],
  page: ["Страницы", "Pages"],
  query: ["Запросы", "Queries"],
  query_page: ["Запрос и страница", "Query and page"],
  query_page_country_device: ["Запрос, страница, страна и устройство", "Query, page, country and device"],
};
function isGrain(value: unknown): value is Grain {
  return typeof value === "string" && Object.hasOwn(grains, value);
}

export async function GscComparison({project, lang, query}: {
  project: string; lang: Lang; query: Record<string, string | string[] | undefined>;
}) {
  const ru = lang === "ru";
  const {integration, source, start, end} = query;
  const grain = query.grain ?? "total";
  if (typeof integration !== "string" || !uuid.test(integration) ||
      (source !== "fixture" && source !== "google") || !isGrain(grain)) {
    return <p role="alert">{ru ? "Выберите подключение в настройках." : "Choose a connection in settings."}</p>;
  }
  const fixture = source === "fixture";
  const group = query.group_by ?? (grain === "page" ? "page" : "query");
  const after = query.report_cursor;
  const device = query.device || undefined;
  const filters: Record<string, string> = {};
  for (const name of ["page", "query", "country", "device"]) {
    const value = query[name];
    if (typeof value === "string" && value) filters[name] = value;
  }
  if ((group !== "page" && group !== "query") ||
      (grain !== "total" && !grain.split("_").includes(group)) ||
      (device !== undefined && device !== "DESKTOP" && device !== "MOBILE" && device !== "TABLET") ||
      [after, start, end, query.query, query.page, query.country].some(Array.isArray)) {
    return <p role="alert">{ru ? "Проверьте параметры отчёта." : "Check the report parameters."}</p>;
  }
  const params = { path: {project_id: project}, query: {
    integration_id: integration, grain, search_type: "web" as const,
    start: typeof start === "string" ? start : "", end: typeof end === "string" ? end : "",
    ...filters, ...(device ? {device} as const : {}),
  }};
  const client = await identityClient();
  const requested = start !== undefined || end !== undefined;
  const [result, detail] = await Promise.all([
    requested ? client.GET(
      fixture ? "/api/v1/projects/{project_id}/gsc/fixture/metrics" : "/api/v1/projects/{project_id}/gsc/metrics",
      {params, signal: AbortSignal.timeout(10000)},
    ).catch(() => undefined) : null,
    requested && grain !== "total" ? client.GET(
      fixture ? "/api/v1/projects/{project_id}/gsc/fixture/reports" : "/api/v1/projects/{project_id}/gsc/reports",
      {params: {path: params.path, query: {...params.query, group_by: group, limit: 25,
        ...(typeof after === "string" ? {cursor: after} : {})}}, signal: AbortSignal.timeout(10000)},
    ).catch(() => undefined) : null,
  ]);
  const report = result?.data;
  const rows = detail?.data;
  const title = group === "page" ? (ru ? "Страницы" : "Pages") : (ru ? "Поисковые запросы" : "Search queries");
  function pageLink(cursor?: string) {
    const search = new URLSearchParams({integration: params.query.integration_id, source: fixture ? "fixture" : "google",
      lang, start: params.query.start, end: params.query.end, grain: params.query.grain, group_by: String(group), ...filters});
    if (cursor) search.set("report_cursor", cursor);
    return `?${search.toString()}#gsc-rows`;
  }
  const format = new Intl.NumberFormat(ru ? "ru-RU" : "en-US", { maximumFractionDigits: 2 });
  const fields = ["clicks", "impressions", "ctr", "position"] as const;
  function cells(row: Values, delta = false) {
    return fields.map(field => {
      const value = row[field];
      const suffix = field !== "ctr" ? "" : !delta ? "%" : ru ? " п. п." : " pp";
      return <td key={field}>{value == null ? "—" : format.format(field === "ctr" ? 100 * value : value) + suffix}</td>;
    });
  }
  const headings = <><th scope="col">{ru ? "Клики" : "Clicks"}</th><th scope="col">{ru ? "Показы" : "Impressions"}</th>
    <th scope="col">CTR</th><th scope="col">{ru ? "Позиция" : "Position"}</th></>;
  return <section>
    <h2>Google Search Console · Web</h2>
    {fixture && <p className="notice">{ru ? "Тестовые данные" : "Sample data"}</p>}
    <p>{ru ? "Сравнение с предыдущим периодом той же длины. Выберите от 1 до 93 дней." : "Compare with the preceding period of equal length. Select 1 to 93 days."}</p>
    <form className="inline-form">
      <input type="hidden" name="integration" value={integration} />
      <input type="hidden" name="source" value={source} />
      <input type="hidden" name="lang" value={lang} />
      <GscFilters ru={ru} initial={grain} choices={grains} filters={filters} group={group} />
      <label>{ru ? "Начало" : "Start date"}<input required type="date" name="start" defaultValue={params.query.start} /></label>
      <label>{ru ? "Конец" : "End date"}<input required type="date" name="end" defaultValue={params.query.end} /></label>
      <button>{ru ? "Сравнить" : "Compare"}</button>
    </form>
    {result !== null && !report && <p role="alert">{result?.response.status === 422 ?
      (ru ? "Проверьте даты и фильтры." : "Check the date range and filters.") :
      (ru ? "Данные недоступны. Проверьте импорт и права доступа." : "Data unavailable. Check import and access.")}</p>}
    {report && <>
      <p>{ru ? "Показаны сохранённые данные. Прочерк означает, что показатель недоступен." : "Saved data. A dash means the metric is unavailable."}</p>
      {grain !== "total" && <p className="notice">{ru ? "Только строки, возвращённые Google. Это не итог по сайту." : "Only returned rows, not the property total."}</p>}
      <div className="table-scroll" tabIndex={0} role="region" aria-label={ru ? "Сравнение" : "Comparison"}>
        <table><caption>{grains[grain][ru ? 0 : 1]}</caption>
          <thead><tr><th scope="col">{ru ? "Период" : "Period"}</th>{headings}</tr></thead>
          <tbody>{[report, report.previous].map(period =>
            <tr key={period.start}><th scope="row">{period.start} – {period.end}</th>{cells(period.totals)}</tr>)}
            <tr><th scope="row">{ru ? "Изменение" : "Change"}</th>{cells(report.delta, true)}</tr>
          </tbody>
        </table>
      </div>
      <GscAnomalies lang={lang} check={report.anomalies} />
      {[report, report.previous].map(period => <div key={period.start}>
        {period.coverage.missing_dates.length > 0 && <p className="warning">{ru ? "Нет данных" : "Missing data"}: {period.coverage.missing_dates.join(", ")}</p>}
        {period.coverage.partial_dates.length > 0 && <p className="warning">{ru ? "Предварительные данные" : "Provisional data"}: {period.coverage.partial_dates.join(", ")}</p>}
        <details><summary>{ru ? "По дням" : "Daily data"} · {period.start} – {period.end}</summary>
          <div className="table-scroll" tabIndex={0} role="region" aria-label={period.start}>
            <table><thead><tr><th scope="col">{ru ? "Дата" : "Date"}</th>{headings}</tr></thead>
              <tbody>{period.series.map(point => <tr key={point.date}><th scope="row">{point.date}{point.status === "provisional" ? (ru ? " · предварительно" : " · provisional") : ""}</th>{cells(point)}</tr>)}</tbody>
            </table>
          </div>
        </details>
      </div>)}
      {grain !== "total" && <div id="gsc-rows">
        <h3>{title}</h3>
        {!rows ? <p role="alert">{ru ? "Не удалось загрузить строки." : "Could not load rows."} <a href={pageLink()}>{ru ? "Сначала" : "First page"}</a></p>
          : !rows.items.length ? <p role="status">{ru ? "Нет строк по выбранным фильтрам." : "No matching rows."}</p>
          : <>
            <p>{ru ? "Показаны значения за доступные дни. Разница — только для двух полных периодов." : "Values cover observed days. Changes require two complete periods."}</p>
            <div className="table-scroll" role="region" aria-label={title} tabIndex={0}>
              <table>
                <caption>{ru ? "По кликам за текущий период" : "By clicks in the current period"}</caption>
                <thead><tr><th scope="col">{ru ? "Период" : "Period"}</th><th scope="col">{ru ? "Дни" : "Days"}</th>{headings}</tr></thead>
                {rows.items.map(item => <tbody key={item.label}>
                  <tr><th className="gsc-label" scope="rowgroup" colSpan={6}>{item.label}</th></tr>
                  {([item.current, item.previous] as const).map((period, i) =>
                    <tr key={i}><th scope="row">{i ? (ru ? "Предыдущий" : "Previous") : (ru ? "Текущий" : "Current")}</th>
                      <td>{period.status === "missing" ? (ru ? "Нет данных" : "Missing") :
                        `${String(period.observed_days)} / ${String(report.series.length)}`}
                        {period.provisional_days > 0 && (ru ? " · предварительно" : " · provisional")}</td>
                      {cells(period.observed)}</tr>)}
                  <tr><th scope="row">{ru ? "Изменение" : "Change"}</th><td>—</td>{cells(item.delta, true)}</tr>
                  <tr><td colSpan={6}><GscAnomalies lang={lang} check={item.anomalies} compact /></td></tr>
                </tbody>)}
              </table>
            </div>
          </>}
        {(after || rows?.next_cursor) && <nav className="pagination" aria-label={ru ? "Страницы отчёта" : "Report pages"}>
          {after && <a href={pageLink()}>{ru ? "Сначала" : "First page"}</a>}
          {rows?.next_cursor && <a href={pageLink(rows.next_cursor)}>{ru ? "Далее" : "Next page"}</a>}
        </nav>}
      </div>}
    </>}
  </section>;
}
