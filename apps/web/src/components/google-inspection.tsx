"use client";

import { useRef, useState, useTransition } from "react";
import type { components } from "@seo-optimus/contracts/schema";
import { inspectionPages, inspectionResults, inspectUrls } from "../lib/google-properties";

export function InspectionPicker({project, integration, ru}: {project: string; integration: string; ru: boolean}) {
  const [page, setPage] = useState<components["schemas"]["Candidates"]>();
  const [selected, setSelected] = useState<string[]>([]);
  const [busy, start] = useTransition();
  const [error, setError] = useState<"disabled" | "load" | "send">();
  const attempt = useRef<string | null>(null);
  function load(after?: string) {
    start(async () => {
      setError(undefined);
      const result = await inspectionPages(project, integration, after).catch(() => null);
      if (result) setPage(result);
      else { setPage(undefined); setError("load"); }
    });
  }
  function submit() {
    const key = attempt.current ?? crypto.randomUUID();
    attempt.current = key;
    start(async () => {
      setError(undefined);
      const job = await inspectUrls(project, integration, selected, key).catch(() => null);
      if (!job || job === "disabled") setError(job === "disabled" ? "disabled" : "send");
      else window.location.assign(`/projects/${project}/jobs?lang=${ru ? "ru" : "en"}&job=${job}`);
    });
  }
  return <section aria-busy={busy}>
    <h3>URL Inspection</h3>
    <p>{ru ? "Проверка сохранённого статуса в Google. Не отправляет URL на индексацию." : "Check Google’s recorded status. This does not request indexing."}</p>
    {page && <fieldset disabled={busy} className="inspect-pages">
      <legend>{ru ? "Выбрано" : "Selected"}: {selected.length} / 100</legend>
      {!page.items.length && <p role="status">{ru ? "На этой странице нет доступных URL. Проверьте импорт страниц." : "No eligible URLs on this page. Check the page import."}</p>}
      {page.items.map(({page_id, url}) => <label key={page_id}>
        <input type="checkbox" checked={selected.includes(page_id)}
          disabled={selected.length >= 100 && !selected.includes(page_id)}
          onChange={event => {
            attempt.current = null;
            setSelected(event.target.checked ? [...selected, page_id] : selected.filter(id => id !== page_id));
          }} />
        <span>{url}</span>
      </label>)}
    </fieldset>}
    <div className="toolbar">
      <button type="button" disabled={busy} onClick={() => { load(); }}>
        {page ? (ru ? "К началу" : "First page") : (ru ? "Выбрать страницы" : "Choose pages")}
      </button>
      {page?.next_cursor && <button type="button" disabled={busy} onClick={() => { load(page.next_cursor ?? undefined); }}>{ru ? "Далее" : "Next page"}</button>}
      {page && <button type="button" disabled={busy || !selected.length} onClick={submit}>{ru ? "Проверить URL" : "Inspect URLs"}</button>}
    </div>
    {error && <p role="alert">{error === "disabled" ? (ru ? "Проверки отключены. Проверьте настройку квот." : "Inspections disabled. Check quota configuration.") :
      error === "send" ? (ru ? "Запуск не подтверждён. Проверьте задания." : "Submission unconfirmed. Check jobs.") : (ru ? "Не удалось загрузить страницы." : "Could not load pages.")}</p>}
  </section>;
}

export function InspectionOutput({project, job, ru}: {project: string; job: string; ru: boolean}) {
  const [rows, setRows] = useState<components["schemas"]["InspectionView"][] | null>();
  const [busy, start] = useTransition();
  const labels = ru ? {observed: "Ответ Google", unknown: "Нет вердикта", deferred: "Квота исчерпана", already_reserved: "Уже зарезервировано", error: "Ошибка проверки"} :
    {observed: "Google response", unknown: "Unknown verdict", deferred: "Quota exhausted", already_reserved: "Already reserved", error: "Inspection failed"};
  function show() {
    start(async () => {
      setRows(await inspectionResults(project, job).catch(() => null));
    });
  }
  return <div aria-busy={busy}>
    <button type="button" disabled={busy} onClick={show}>{ru ? "Результаты проверки URL" : "Show inspection results"}</button>
    {rows === null && <p role="alert">{ru ? "Результаты недоступны." : "Results unavailable."}</p>}
    {rows?.length === 0 && <p role="status">{ru ? "Нет сохранённых результатов." : "No saved results."}</p>}
    {rows?.map(row => <article key={row.page_id}>
      <h3 className="mono">{row.url}</h3>
      <p>{labels[row.status]} · {row.verdict ?? row.error_code ?? "—"}</p>
      <dl className="facts">
        <div><dt>{ru ? "Проверено" : "Inspected"}</dt><dd>{row.inspected_at ?? "—"}</dd></div>
        <div><dt>{ru ? "Покрытие" : "Coverage"}</dt><dd>{row.coverage_state ?? "—"}</dd></div>
        <div><dt>{ru ? "Последний обход Google" : "Last Google crawl"}</dt><dd>{row.last_crawl_time ?? "—"}</dd></div>
        <div><dt>Google canonical</dt><dd>{row.google_canonical ?? "—"}</dd></div>
        <div><dt>{ru ? "Заявленный canonical" : "User canonical"}</dt><dd>{row.user_canonical ?? "—"}</dd></div>
      </dl>
    </article>)}
  </div>;
}
