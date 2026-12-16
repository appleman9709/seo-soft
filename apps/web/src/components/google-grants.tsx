import { identityClient } from "../lib/identity";
import { listGrants } from "../lib/google-bff";
import { GrantRow } from "./google-connect";

export async function GoogleGrants({project, ru, cursor}: {project: string; ru: boolean; cursor: unknown}) {
  const base = `/projects/${project}/settings?lang=${ru ? "ru" : "en"}`;
  const page = await listGrants(await identityClient(), project, typeof cursor === "string" ? cursor : undefined);
  if (!page) return <p role="alert">
    {ru ? "Не удалось загрузить подключения." : "Could not load connections."} <a href={base}>{ru ? "Обновить" : "Refresh"}</a>
  </p>;
  return <>
    {page.items.length ? <ul>{page.items.map(row =>
      <GrantRow key={row.id + row.status} project={project} row={row} ru={ru} />
    )}</ul> : <p>{ru ? "Подключений нет." : "No connections."}</p>}
    <div className="toolbar">
      <a href={base}>{ru ? "Обновить список" : "Refresh list"}</a>
      {page.next_cursor && <a href={base + "&grant_after=" + page.next_cursor}>{ru ? "Следующие подключения" : "Next connections"}</a>}
    </div>
  </>;
}
