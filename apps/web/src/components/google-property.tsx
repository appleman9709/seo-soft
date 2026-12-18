"use client";

import { InspectionPicker } from "./google-inspection";
import { useRef, useState, useTransition } from "react";
import type { components } from "@seo-optimus/contracts/schema";
import { importSearchDay, loadProperties, selectProperty } from "../lib/google-properties";

export function GoogleProperty({project, row, ru}: {
  project: string; row: components["schemas"]["GrantView"]; ru: boolean;
}) {
  const [saved, setSaved] = useState(row.property_id);
  const [page, setPage] = useState<components["schemas"]["PropertyPage"] | null>(null);
  const [choice, setChoice] = useState("");
  const [failed, setFailed] = useState(false);
  const [busy, start] = useTransition();

  function load(offset: number) {
    start(async () => {
      const result = await loadProperties(project, row.id, offset).catch(() => null);
      setFailed(!result);
      setPage(result);
      setChoice("");
    });
  }

  function save() {
    start(async () => {
      const ok = await selectProperty(project, row.id, choice).catch(() => false);
      setFailed(!ok);
      if (ok) setSaved(choice);
      else setPage(null);
    });
  }

  const [quotaMissing, setQuotaMissing] = useState(false);
  const attempt = useRef<{day: string; key: string} | null>(null);
  function sync(form: FormData) {
    const day = form.get("day");
    if (typeof day !== "string") return;
    if (attempt.current?.day !== day) attempt.current = {day, key: crypto.randomUUID()};
    const {key} = attempt.current;
    setQuotaMissing(false);
    setFailed(false);
    start(async () => {
      const id = await importSearchDay(project, row.id, day, key).catch(() => null);
      if (id === "quota_missing") setQuotaMissing(true);
      else if (!id) setFailed(true);
      else window.location.assign(`/projects/${project}/jobs?lang=${ru ? "ru" : "en"}&job=${id}`);
    });
  }

  if (saved) return <><p>{ru ? "Выбранный сайт" : "Selected property"}: <code>{saved}</code></p>
    <a href={`/projects/${project}/overview?lang=${ru ? "ru" : "en"}&source=google&integration=${row.id}`}>{ru ? "Сравнить периоды" : "Compare periods"}</a>
    <form action={sync}>
      <label>{ru ? "Дата Search Analytics" : "Search Analytics date"}
        <input type="date" name="day" required disabled={busy} />
      </label>
      <button disabled={busy}>{busy ? "…" : ru ? "Импортировать за день" : "Import day"}</button>
    </form>
    <InspectionPicker project={project} integration={row.id} ru={ru} />
    {quotaMissing && <p role="alert">{ru ? "Импорт отключён: лимиты запросов Google не настроены." : "Import is disabled: Google request limits are not configured."}</p>}
    {failed && <p role="alert">{ru ? "Запуск не подтверждён. Проверьте задания и доступ к сайту." : "Import not confirmed. Check jobs and site access."}</p>}
  </>;
  return <div aria-busy={busy}>
    {failed && <p role="alert">{ru ? "Проверьте доступ к сайту и обновите список." : "Check site access and refresh the list."}</p>}
    {busy && <p role="status">{ru ? "Проверяем доступ…" : "Checking access…"}</p>}
    {!page && <button type="button" disabled={busy} onClick={() => { load(0); }}>
      {ru ? "Показать доступные сайты" : "Show available properties"}
    </button>}
    {page && (page.items.length ? <>
      <label>{ru ? "Сайт Search Console" : "Search Console property"}
        <select disabled={busy} value={choice} onChange={event => { setChoice(event.target.value); }}>
          <option value="">{ru ? "Выберите сайт" : "Choose a property"}</option>
          {page.items.map(site => <option key={site} value={site}>{site}</option>)}
        </select>
      </label>
      <p>{ru ? "После привязки сменить сайт в этом подключении нельзя." : "You cannot change the property on this connection later."}</p>
      <button type="button" disabled={!choice || busy} onClick={save}>{ru ? "Привязать сайт" : "Link property"}</button>
    </> : <p role="status">{ru ? "Нет доступных сайтов для адреса проекта." : "No accessible properties match this project URL."}</p>)}
    {page && <button type="button" className="text-button" disabled={busy} onClick={() => { load(page.next_offset ?? 0); }}>
      {page.next_offset === null ? (ru ? "Обновить сайты" : "Refresh properties") : (ru ? "Следующие сайты" : "Next properties")}
    </button>}
  </div>;
}
