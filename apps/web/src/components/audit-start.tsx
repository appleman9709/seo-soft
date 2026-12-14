import { startFlow } from "../app/projects/[projectId]/[view]/flow-actions";
import { parseFlow } from "../lib/audit-flow";
import { identityClient } from "../lib/identity";
import type { Lang } from "../lib/shell-copy";

type Query = Record<string, string | string[] | undefined>;
const copy = {
  ru: { title: "Запустить аудит fixture", mode: "Режим", full: "Полный", quick: "Быстрый", strategy: "Устройство PSI", urls: "Максимум HTML URL", depth: "Максимальная глубина", bytes: "Максимум байт", documents: "Максимум sitemap/robots", js: "Максимум JS страниц", psi: "Максимум PSI шаблонов", timeout: "Таймаут страницы, мс", settle: "Ожидание рендера, мс", deadline: "Общий deadline ISO 8601 с часовым поясом (необязательно)", resume: "ID задания для продолжения (необязательно)", quote: "Оценить охват", launch: "Запустить", preview: "Предварительная оценка fixture", noCost: "Синтетические данные; платные провайдеры отключены. Тариф отсутствует.", error: "Не удалось оценить или запустить. Проверьте задания перед повтором: результат отправки мог быть неизвестен.", limits: "Эффективные лимиты HTML / JS / PSI" },
  en: { title: "Start fixture audit", mode: "Mode", full: "Full", quick: "Quick", strategy: "PSI device", urls: "Maximum HTML URLs", depth: "Maximum depth", bytes: "Maximum bytes", documents: "Maximum sitemap/robots documents", js: "Maximum JS pages", psi: "Maximum PSI templates", timeout: "Page timeout, ms", settle: "Render settle time, ms", deadline: "Overall deadline ISO 8601 with timezone (optional)", resume: "Flow job ID to resume (optional)", quote: "Estimate scope", launch: "Start", preview: "Fixture scope estimate", noCost: "Synthetic data; paid providers are disabled. No rate applies.", error: "Could not estimate or start. Check jobs before retrying: the submission outcome may be unknown.", limits: "Effective HTML / JS / PSI limits" },
} as const;

export async function AuditStart({ project, lang, query, canEdit }: { project: string; lang: Lang; query: Query; canEdit: boolean }) {
  if (!canEdit) return null;
  const t = copy[lang];
  const read = (name: string) => typeof query[name] === "string" ? query[name] : "";
  const data = parseFlow(read);
  const requested = read("quote") === "1";
  const estimate = requested && data ? await (await identityClient()).POST("/api/v1/projects/{project_id}/audit-flows/quote", { params: { path: { project_id: project } }, body: data, signal: AbortSignal.timeout(5000) }).catch(() => undefined) : undefined;
  const values = data ?? parseFlow(() => "");
  if (!values?.crawl_limits || !values.enrichment_limits) return null;
  const fields = [
    ["max_urls", t.urls, values.crawl_limits.max_urls, 1, 50000], ["max_depth", t.depth, values.crawl_limits.max_depth, 0, 100], ["max_bytes", t.bytes, values.crawl_limits.max_bytes, 1024, 536870912], ["max_documents", t.documents, values.crawl_limits.max_documents, 1, 1000],
    ["max_js_pages", t.js, values.enrichment_limits.max_js_pages, 0, 200], ["max_psi_samples", t.psi, values.enrichment_limits.max_psi_samples, 0, 50], ["page_timeout_ms", t.timeout, values.enrichment_limits.page_timeout_ms, 500, 10000], ["settle_ms", t.settle, values.enrichment_limits.settle_ms, 0, 1000],
  ] as const;
  return <section><h2>{t.title}</h2><p>{t.noCost}</p>
    {(requested && (!data || !estimate?.data)) || read("flow_error") ? <p role="alert">{t.error}</p> : null}
    <form action={`/projects/${project}/audit`}><input type="hidden" name="lang" value={lang} /><input type="hidden" name="quote" value="1" />
      <label>{t.mode}<select name="mode" defaultValue={values.mode}><option value="full">{t.full}</option><option value="quick">{t.quick}</option></select></label>
      <label>{t.strategy}<select name="strategy" defaultValue={values.strategy}><option value="mobile">mobile</option><option value="desktop">desktop</option></select></label>
      {fields.map(([name, label, value, min, max]) => <label key={name}>{label}<input type="number" name={name} min={min} max={max} defaultValue={value} required /></label>)}
      {values.retest_issue_id ? <><input type="hidden" name="retest_issue" value={values.retest_issue_id} /><p>{lang === "ru" ? "Повторная проверка находки" : "Retesting issue"}: {values.retest_issue_id}</p></> : null}<label>{t.resume}<input name="resume" defaultValue={values.resumed_from_id ?? ""} /></label><label>{t.deadline}<input name="deadline_at" defaultValue={values.deadline_at ?? ""} placeholder="2027-01-01T00:00:00Z" /></label><button>{t.quote}</button>
    </form>
    {requested && data && estimate?.data ? <><h3>{t.preview}</h3><p>{t.limits}: {estimate.data.max_html_urls} / {estimate.data.max_js_pages} / {estimate.data.max_psi_samples}</p><p>{t.noCost}</p>
      <form action={startFlow}><input type="hidden" name="project" value={project} /><input type="hidden" name="lang" value={lang} /><input type="hidden" name="key" value={crypto.randomUUID()} /><input type="hidden" name="mode" value={data.mode} /><input type="hidden" name="strategy" value={data.strategy} /><input type="hidden" name="resume" value={data.resumed_from_id ?? ""} /><input type="hidden" name="retest_issue" value={data.retest_issue_id ?? ""} /><input type="hidden" name="deadline_at" value={data.deadline_at ?? ""} />{fields.map(([name,, value]) => <input key={name} type="hidden" name={name} value={value} />)}<button>{t.launch}</button></form>
    </> : null}
  </section>;
}
