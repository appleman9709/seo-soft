"use client";

import { InspectionOutput } from "./google-inspection";
import { useEffect, useState } from "react";
import { eventCursor, isJob, isJobPage, jobsFetch, JobsError, sseCursor, statuses, terminal, usd, uuid } from "../lib/jobs";
import type { Job, JobPage, Status } from "../lib/jobs";
import { shellCopy, shellExtras } from "../lib/shell-copy";
import type { Lang } from "../lib/shell-copy";

export function JobsPanel({ project, lang, canEdit, status, cursor, initialJob, invalid = false }: { project: string; lang: Lang; canEdit: boolean; status?: Status; cursor?: string; initialJob?: string; invalid?: boolean }) {
  const t = shellCopy[lang];
  const base = `/api/projects/${project}/jobs`;
  const [page, setPage] = useState<JobPage>();
  const [selected, setSelected] = useState(initialJob);
  const [detail, setDetail] = useState<Job>();
  const [child, setChild] = useState<Job>();
  const [fault, setFault] = useState<number>();
  const [stale, setStale] = useState(false);
  const [mode, setMode] = useState<"sse" | "poll">("sse");
  const [checked, setChecked] = useState<string>();
  const [generation, setGeneration] = useState(0);
  const [cancelState, setCancelState] = useState<"idle" | "pending" | "unknown">("idle");
  useEffect(() => {
    if (invalid) return;
    const controller = new AbortController();
    const stopped = () => controller.signal.aborted;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let sequence = 0;
    let polling = false;
    let ticks = 0;
    async function update(): Promise<void> {
      if (stopped()) return;
      try {
        const query = new URLSearchParams({ limit: "50", ...(status ? { status } : {}), ...(cursor ? { cursor } : {}) });
        const result: unknown = await (await jobsFetch(`${base}?${query.toString()}`, controller.signal)).json();
        if (!isJobPage(result, project)) throw Error("INVALID_RESPONSE");
        let snapshot: Job | undefined;
        let childSnapshot: Job | undefined;
        if (selected) {
          const value: unknown = await (await jobsFetch(`${base}/${selected}`, controller.signal)).json();
          if (!isJob(value, project) || value.id !== selected) throw Error("INVALID_RESPONSE");
          snapshot = value;
          if (value.type === "audit.flow") {
            const childKey = value.progress.stage === "crawl" ? "crawl_id" : value.progress.stage === "enrichment" ? "enrichment_id" : "audit_id";
            const childId = value.result_ref?.[childKey];
            if (typeof childId === "string" && uuid.test(childId)) {
              const candidate: unknown = await (await jobsFetch(`${base}/${childId}`, controller.signal)).json();
              if (!isJob(candidate, project) || candidate.id !== childId) throw Error("INVALID_RESPONSE");
              childSnapshot = candidate;
            }
          }
          if (!polling || ticks % 5 === 0) {
            try {
              const events = await jobsFetch(`${base}/${selected}/events`, controller.signal, { headers: { "Last-Event-ID": String(sequence) } });
              sequence = sseCursor(await events.text(), selected, sequence);
              polling = false;
            } catch (error) {
              if (error instanceof JobsError && [401, 403, 404].includes(error.status)) throw error;
              if (stopped()) return;
              polling = true;
            }
          }
          if (polling) {
            const events: unknown = await (await jobsFetch(`${base}/${selected}/events/poll?after=${String(sequence)}&limit=50`, controller.signal)).json();
            sequence = eventCursor(events, selected, sequence);
          }
        }
        if (stopped()) return;
        setPage(result); setDetail(snapshot); setChild(childSnapshot); setStale(false); setFault(undefined);
        setMode(polling ? "poll" : "sse"); setChecked(new Date().toISOString());
      } catch (error) {
        if (stopped()) return;
        if (error instanceof JobsError && [401, 403, 404].includes(error.status)) {
          setPage(undefined); setDetail(undefined); setChild(undefined); setFault(error.status); setStale(false);
          return;
        }
        setStale(true);
      }
      ticks += 1;
      timer = setTimeout(() => { void update(); }, 2000);
    }
    void update();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [base, project, selected, status, cursor, generation, invalid]);

  function selectJob(id: string): void {
    setDetail(undefined); setChild(undefined); setSelected(id); setCancelState("idle");
    const url = new URL(location.href); url.searchParams.set("job", id);
    history.replaceState(null, "", `${url.pathname}${url.search}`);
  }
  async function cancelJob(): Promise<void> {
    if (!detail || !canEdit || terminal(detail) || cancelState !== "idle") return;
    setCancelState("pending");
    try {
      const result: unknown = await (await jobsFetch(`${base}/${detail.id}/cancel`, AbortSignal.timeout(6000), { method: "POST" })).json();
      if (!isJob(result, project) || result.id !== detail.id) throw Error("INVALID_RESPONSE");
      setDetail(result); setCancelState("idle"); setGeneration((v) => v + 1);
    } catch (error) {
      if (error instanceof JobsError && [401, 403, 404].includes(error.status)) { setPage(undefined); setDetail(undefined); setFault(error.status); }
      setCancelState("unknown");
    }
  }
  const pageLink = (next?: string) => `/projects/${project}/jobs?${new URLSearchParams({ lang, ...(status ? { status } : {}), ...(next ? { cursor: next } : {}) }).toString()}`;
  if (invalid) return <div role="alert"><p>{t.invalidFilter}</p><a href={pageLink()}>{t.reset}</a></div>;
  return <div className="jobs-panel">
    {!page?.items.some(row => !row.synthetic) && <p className="notice">{t.synthetic}</p>}
    <form className="inline-form" action={`/projects/${project}/jobs`}>
      <input type="hidden" name="lang" value={lang} />
      <label>{t.status}<select name="status" defaultValue={status ?? ""}><option value="">{t.all}</option>{statuses.map((s) => <option key={s} value={s}>{t.statuses[s]}</option>)}</select></label>
      <button>{t.apply}</button><a href={`/projects/${project}/jobs?lang=${lang}`}>{t.reset}</a>
    </form>
    {fault ? <div role="alert"><p>{fault === 401 ? t.expired : t.forbidden}</p>{fault === 401 ? <a href={`/login?lang=${lang}`}>{t.login}</a> : null}</div> : null}
    {stale ? <p role="alert">{page ? t.stale : t.error}</p> : null}
    <div className="connection"><span role="status">{checked && !fault ? (selected ? mode === "sse" ? t.sse : t.poll : shellExtras[lang].listUpdates) : !fault && !stale ? t.loading : ""}</span><button type="button" onClick={() => { setGeneration((v) => v + 1); }}>{t.retry}</button></div>
    {checked && !fault ? <p className="muted">{t.updated}: <time dateTime={checked}>{checked}</time></p> : null}
    {page && !page.items.length ? <p role="status">{status ? t.filtered : t.empty}</p> : null}
    {page?.items.length ? <div className="table-scroll" tabIndex={0} role="region" aria-label={t.jobs}><table>
      <caption>{t.jobs} · {project}</caption>
      <thead><tr><th scope="col">ID</th><th scope="col">{t.type}</th><th scope="col">{t.status}</th><th scope="col">{t.progress}</th><th scope="col">{t.created}</th></tr></thead>
      <tbody>{page.items.map((row) => <tr key={row.id} aria-selected={selected === row.id}><td><button className="text-button" type="button" aria-label={`${t.detail}: ${row.id}`} onClick={() => { selectJob(row.id); }}>{row.id.slice(0, 8)}</button></td><td>{row.type === "gsc.inspect" ? "URL Inspection" : row.type === "gsc.sync" ? "Google Search Console" : row.type === "gsc.fixture.sync" ? "GSC (fixture)" : row.type === "system.checkpoint" ? t.checkpoint : row.type === "crawl.html" ? shellExtras[lang].crawl : row.type === "crawl.enrich" ? shellExtras[lang].enrichment : row.type === "audit.rules" ? shellExtras[lang].audit : row.type === "audit.flow" ? shellExtras[lang].flow : t.provider}</td><td><span className={`badge ${row.status}`}>{t.statuses[row.status]}</span></td><td>{row.progress.processed} / {row.progress.discovered}</td><td><time dateTime={row.created_at}>{row.created_at}</time></td></tr>)}</tbody>
    </table></div> : null}
    {cursor || page?.next_cursor ? <nav className="pagination" aria-label={t.jobs}>{cursor ? <a href={pageLink()}>{t.first}</a> : null}{page?.next_cursor ? <a href={pageLink(page.next_cursor)}>{t.next}</a> : null}</nav> : null}
    {selected && !fault ? <section className="job-detail" aria-label={t.detail} aria-busy={!detail}>
      <h2>{t.detail}</h2><p className="mono">{selected}</p>
      {detail ? <><p><strong>{t.statuses[detail.status]}</strong></p>
        {detail.status === "partial" ? <p className="notice warning">{t.partial}</p> : null}
        {detail.status === "succeeded" ? <p>{t.success}</p> : null}
        {detail.error_code === "GSC_IMPORT_LIMITED" ? <p role="status">{lang === "ru" ? "Достигнут лимит запросов импорта. Данные незавершённого среза не заменены." : "Import request limit reached. The incomplete slice did not replace saved data."}</p>
          : detail.error_code === "GSC_QUOTA_UNAVAILABLE" ? <p role="alert">{lang === "ru" ? "Не удалось проверить квоту. Импорт остановлен." : "Quota check unavailable. Import stopped."}</p>
          : detail.error_code ? <p>{detail.error_code}</p> : null}
        <dl className="facts"><div><dt>{t.progress}</dt><dd>{detail.progress.processed} / {detail.progress.discovered}</dd></div><div><dt>{t.elapsed}</dt><dd>{detail.progress.elapsed_seconds.toFixed(1)}</dd></div><div><dt>{t.eta}</dt><dd>{detail.progress.eta_seconds ?? t.unknown}</dd></div></dl>
        {detail.type === "gsc.inspect" && terminal(detail) && !stale && <InspectionOutput key={detail.id} project={project} job={detail.id} ru={lang === "ru"} />}
        {detail.type === "audit.flow" && child ? <p>{lang === "ru" ? "Прогресс этапа" : "Stage progress"}: {child.progress.processed} / {child.progress.discovered} · {t.statuses[child.status]}</p> : null}
        {detail.type === "audit.flow" ? <><p>{shellExtras[lang].stage}: {detail.progress.stage}</p>{typeof detail.result_ref?.audit_id === "string" && uuid.test(detail.result_ref.audit_id) ? <a href={`/projects/${project}/audit?${new URLSearchParams({ lang, audit: detail.result_ref.audit_id, ...(typeof detail.result_ref.baseline_audit_id === "string" && uuid.test(detail.result_ref.baseline_audit_id) ? { baseline: detail.result_ref.baseline_audit_id } : {}) }).toString()}`}>{shellExtras[lang].report}</a> : null}{canEdit && ["partial", "failed", "canceled"].includes(detail.status) && detail.result_ref ? <p><a href={`/projects/${project}/audit?${new URLSearchParams({ lang, resume: detail.id, ...(typeof detail.result_ref.retest_issue_id === "string" && uuid.test(detail.result_ref.retest_issue_id) ? { retest_issue: detail.result_ref.retest_issue_id } : {}), ...Object.fromEntries(["mode", "strategy", "max_urls", "max_depth", "max_bytes", "max_documents", "max_js_pages", "max_psi_samples", "page_timeout_ms", "settle_ms"].flatMap((key) => { const value = detail.result_ref?.[key]; return typeof value === "string" || typeof value === "number" ? [[key, String(value)]] : []; })) }).toString()}`}>{shellExtras[lang].resumeFlow}</a></p> : null}</> : null}
        {detail.cost ? <><dl className="facts"><div><dt>{t.reserved}</dt><dd>{usd(detail.cost.reserved_usd)}</dd></div><div><dt>{t.held}</dt><dd>{usd(detail.cost.held_usd)}</dd></div><div><dt>{t.actual}</dt><dd>{detail.cost.actual_usd === null ? t.unknown : usd(detail.cost.actual_usd)}</dd></div></dl>{detail.cost.state === "unknown" ? <p className="notice warning">{t.costUnknown}</p> : null}</> : <p className="muted">{t.noCost}</p>}
        {detail.cancel_requested ? <p role="status">{t.canceling}</p> : null}
        {canEdit && !terminal(detail) && !detail.cancel_requested ? <button type="button" className="danger" disabled={cancelState !== "idle" || stale} onClick={() => { void cancelJob(); }}>{cancelState === "pending" ? t.loading : t.cancel}</button> : null}
      </> : <p>{t.loading}</p>}
      {cancelState === "unknown" ? <p role="alert">{t.cancelUnknown}</p> : null}
    </section> : null}
  </div>;
}
