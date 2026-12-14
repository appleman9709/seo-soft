import { identityClient } from "../lib/identity";
import { uuid } from "../lib/jobs";
import type { Lang } from "../lib/shell-copy";

type Query = Record<string, string | string[] | undefined>;
const statuses = ["open", "in_progress", "done"] as const;
type Status = typeof statuses[number];

export async function TaskList({ project, lang, query }: { project: string; lang: Lang; query: Query }) {
  const cursor = typeof query.task_cursor === "string" && uuid.test(query.task_cursor) ? query.task_cursor : undefined;
  const status = typeof query.task_status === "string" && statuses.some((s) => s === query.task_status) ? query.task_status as Status : undefined;
  if ((query.task_cursor && !cursor) || (query.task_status && !status)) return <p role="alert">{lang === "ru" ? "Некорректный фильтр" : "Invalid filter"}</p>;
  const client = await identityClient();
  const result = await client.GET("/api/v1/projects/{project_id}/tasks", { params: { path: { project_id: project }, query: { limit: 50, ...(cursor ? { cursor } : {}), ...(status ? { status } : {}) } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  if (!result?.data) return <p role="alert">{lang === "ru" ? "Не удалось загрузить задачи" : "Could not load tasks"}</p>;
  const base = `/projects/${project}/tasks`;
  const href = (next?: string) => `${base}?${new URLSearchParams({ lang, ...(status ? { task_status: status } : {}), ...(next ? { task_cursor: next } : {}) }).toString()}`;
  return <section><form action={base}><input type="hidden" name="lang" value={lang} /><label>{lang === "ru" ? "Статус задачи" : "Task status"}<select name="task_status" defaultValue={status ?? ""}><option value="">{lang === "ru" ? "Все" : "All"}</option>{statuses.map((s) => <option key={s} value={s}>{s}</option>)}</select></label><button>{lang === "ru" ? "Применить" : "Apply"}</button></form>
    {!result.data.items.length ? <p>{lang === "ru" ? "Задач пока нет" : "No tasks yet"}</p> : <div className="table-scroll" tabIndex={0} role="region" aria-label={lang === "ru" ? "Задачи" : "Tasks"}><table><thead><tr><th>{lang === "ru" ? "Правило" : "Rule"}</th><th>{lang === "ru" ? "Статус" : "Status"}</th><th>{lang === "ru" ? "Приоритет" : "Priority"}</th><th>{lang === "ru" ? "Исполнитель" : "Assignee"}</th></tr></thead><tbody>{result.data.items.map((task) => <tr key={task.id}><td><a href={`/projects/${project}/audit?${new URLSearchParams({ lang, audit: task.audit_id, issue: task.issue_id }).toString()}`}>{task.title}</a></td><td>{task.status}</td><td>{task.priority}</td><td>{task.assignee_id ?? "—"}</td></tr>)}</tbody></table></div>}
    {cursor ? <a href={href()}>{lang === "ru" ? "Первая страница" : "First page"}</a> : null}{result.data.next_cursor ? <> · <a href={href(result.data.next_cursor)}>{lang === "ru" ? "Следующая страница" : "Next page"}</a></> : null}
  </section>;
}
