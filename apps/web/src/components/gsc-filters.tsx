"use client";

import { useState } from "react";
import type { components } from "@seo-optimus/contracts/schema";

type Grain = components["schemas"]["Grain"];

export function GscFilters({ru, initial, choices, filters, group}: {
  ru: boolean; initial: Grain; choices: Record<Grain, [string, string]>;
  filters: Record<string, string>; group: "query" | "page";
}) {
  const [grain, setGrain] = useState<Grain>(initial);
  const dimensions = grain.split("_");
  return <>
    <label>{ru ? "Срез" : "Breakdown"}
      <select name="grain" value={grain} onChange={event => { setGrain(event.target.value as Grain); }}>
        {Object.entries(choices).map(([key, labels]) => <option key={key} value={key}>{labels[ru ? 0 : 1]}</option>)}
      </select>
    </label>
    {grain.startsWith("query_page") && <label>{ru ? "Группировать по" : "Group by"}
      <select name="group_by" defaultValue={group}>
        <option value="query">{ru ? "Запрос" : "Query"}</option>
        <option value="page">{ru ? "Страница" : "Page"}</option>
      </select>
    </label>}
    {dimensions.includes("query") && <label>{ru ? "Точный запрос" : "Exact query"}
      <input name="query" maxLength={2048} defaultValue={filters.query} />
    </label>}
    {dimensions.includes("page") && <label>{ru ? "Точный URL" : "Exact URL"}
      <input name="page" maxLength={8192} defaultValue={filters.page} />
    </label>}
    {grain === "query_page_country_device" && <>
      <label>{ru ? "Страна (3 буквы)" : "Country (3 letters)"}
        <input name="country" pattern="[a-z]{3}" placeholder="kaz" defaultValue={filters.country} />
      </label>
      <label>{ru ? "Устройство" : "Device"}
        <select name="device" defaultValue={filters.device ?? ""}>
          <option value="">{ru ? "Все" : "All"}</option>
          <option value="DESKTOP">{ru ? "Компьютер" : "Desktop"}</option>
          <option value="MOBILE">{ru ? "Телефон" : "Mobile"}</option>
          <option value="TABLET">{ru ? "Планшет" : "Tablet"}</option>
        </select>
      </label>
    </>}
  </>;
}
