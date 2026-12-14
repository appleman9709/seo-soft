import { identityClient } from "../lib/identity";
import { uuid } from "../lib/jobs";
import type { Lang } from "../lib/shell-copy";
import { addTaskComment, createTask, updateTask } from "../app/projects/[projectId]/[view]/task-actions";

const copy = {
  ru: { source: "Синтетические данные fixture", history: "Отчёты", empty: "Отчётов пока нет", unavailable: "Не удалось загрузить отчёт", coverage: "Охват проверок", unknown: "Неизвестно", issues: "Проблемы", noIssues: "Сохранённых групп проблем пока нет", rule: "Правило", severity: "Важность", priority: "Приоритет", affected: "URL", detail: "Доказательства", recommendation: "Рекомендация", next: "Следующая страница", first: "Первая страница", export: "Скачать эту страницу CSV", partial: "Отчёт неполный: проверьте причины и завершение задания.", pending: "Группы проблем появятся после завершения проверок.", received: "Проверено", all: "Все", filter: "Фильтр важности", apply: "Применить", expected: "Ожидалось", observed: "Наблюдение", time: "Время наблюдения", none: "Не указано" },
  en: { source: "Synthetic fixture data", history: "Reports", empty: "No reports yet", unavailable: "Could not load report", coverage: "Check coverage", unknown: "Unknown", issues: "Issues", noIssues: "No saved issue groups yet", rule: "Rule", severity: "Severity", priority: "Priority", affected: "URLs", detail: "Evidence", recommendation: "Recommendation", next: "Next page", first: "First page", export: "Download this page as CSV", partial: "Report is incomplete: review the reasons and job status.", pending: "Issue groups appear after rule traversal finishes.", received: "Checked", all: "All", filter: "Severity filter", apply: "Apply", expected: "Expected", observed: "Observed", time: "Observed at", none: "Not available" },
} as const;
const severities = ["critical", "high", "medium", "low", "info"] as const;
type Severity = typeof severities[number];
const priorities = ["P0", "P1", "P2", "P3"] as const;
type Priority = typeof priorities[number];
const taskStatuses = ["open", "in_progress", "done"] as const;
type TaskStatus = typeof taskStatuses[number];
type Query = Record<string, string | string[] | undefined>;
function textValue(value: unknown, fallback: string): string { return typeof value === "string" ? value : fallback; }

export async function AuditReport({ project, lang, query, canEdit }: { project: string; lang: Lang; query: Query; canEdit: boolean }) {
  const t = copy[lang];
  const client = await identityClient();
  const requested = typeof query.audit === "string" && uuid.test(query.audit) ? query.audit : undefined;
  const historyCursor = typeof query.history_cursor === "string" && uuid.test(query.history_cursor) ? query.history_cursor : undefined;
  const cursor = typeof query.issue_cursor === "string" && uuid.test(query.issue_cursor) ? query.issue_cursor : undefined;
  const commentCursor = typeof query.comment_cursor === "string" && uuid.test(query.comment_cursor) ? query.comment_cursor : undefined;
  const affectedCursor = typeof query.affected_cursor === "string" && uuid.test(query.affected_cursor) ? query.affected_cursor : undefined;
  const issue = typeof query.issue === "string" && uuid.test(query.issue) ? query.issue : undefined;
  const baseline = typeof query.baseline === "string" && uuid.test(query.baseline) ? query.baseline : undefined;
  const compareCursor = typeof query.compare_cursor === "string" && /^[0-9a-f]{64}$/.test(query.compare_cursor) ? query.compare_cursor : undefined;
  const severity = typeof query.severity === "string" && severities.some((s) => s === query.severity) ? query.severity as Severity : undefined;
  const priority = typeof query.priority === "string" && priorities.some((s) => s === query.priority) ? query.priority as Priority : undefined;
  const rule = typeof query.rule_id === "string" && /^[a-z]+\.[a-z]+$/.test(query.rule_id) && query.rule_id.length <= 64 ? query.rule_id : undefined;
  const url = typeof query.url === "string" && query.url.length <= 2048 && !Array.from(query.url).some((c) => c.charCodeAt(0) < 32) ? query.url || undefined : undefined;
  const taskStatus = typeof query.task_status === "string" && taskStatuses.some((s) => s === query.task_status) ? query.task_status as TaskStatus : undefined;
  const invalid = Boolean((query.audit && !requested) || (query.history_cursor && !historyCursor) || (query.issue_cursor && !cursor) || (query.comment_cursor && !commentCursor) || (query.comment_cursor && !issue) || (query.affected_cursor && (!affectedCursor || !issue)) || (query.issue && !issue) || (query.severity && !severity) || (query.priority && !priority) || (query.rule_id && !rule) || (query.url && !url) || (query.task_status && !taskStatus) || (query.baseline && !baseline) || (query.compare_cursor && (!compareCursor || !baseline)));
  const path = { project_id: project };
  const history = await client.GET("/api/v1/projects/{project_id}/audits", { params: { path, query: { limit: 50, ...(historyCursor ? { cursor: historyCursor } : {}) } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  const audit = requested ?? history?.data?.items[0]?.id;
  const base = `/projects/${project}/audit`;
  function href(values: Record<string, string | undefined>) {
    const params = new URLSearchParams({ lang });
    for (const [key, value] of Object.entries(values)) if (value) params.set(key, value);
    return `${base}?${params.toString()}`;
  }
  if (invalid || !history?.data) return <p role="alert">{t.unavailable}</p>;
  if (!audit) return <section><p>{t.source}</p><h2>{t.history}</h2><p>{t.empty}</p></section>;
  const reportPath = { project_id: project, audit_id: audit };
  const [report, issues, details, job] = await Promise.all([
    client.GET("/api/v1/projects/{project_id}/audits/{audit_id}", { params: { path: reportPath }, signal: AbortSignal.timeout(5000) }).catch(() => undefined),
    client.GET("/api/v1/projects/{project_id}/audits/{audit_id}/issues", { params: { path: reportPath, query: { limit: 50, ...(cursor ? { cursor } : {}), ...(severity ? { severity } : {}), ...(priority ? { priority } : {}), ...(rule ? { rule_id: rule } : {}), ...(url ? { url } : {}), ...(taskStatus ? { task_status: taskStatus } : {}) } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined),
    issue ? client.GET("/api/v1/projects/{project_id}/audits/{audit_id}/issues/{issue_id}", { params: { path: { ...reportPath, issue_id: issue } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined) : undefined,
    client.GET("/api/v1/projects/{project_id}/jobs/{job_id}", { params: { path: { project_id: project, job_id: audit } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined),
  ]);
  if (!report?.data || !issues?.data || (issue && !details?.data) || !job?.data) return <p role="alert">{t.unavailable}</p>;
  const affected = details?.data ? await client.GET("/api/v1/projects/{project_id}/audits/{audit_id}/findings", { params: { path: reportPath, query: { limit: 50, result: "fail", rule_id: details.data.rule_id, ...(affectedCursor ? { cursor: affectedCursor } : {}) } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined) : undefined;
  if (issue && !affected?.data) return <p role="alert">{t.unavailable}</p>;
  const taskResult = issue ? await client.GET("/api/v1/projects/{project_id}/tasks", { params: { path, query: { issue_id: issue, limit: 50 } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined) : undefined;
  if (issue && !taskResult?.data) return <p role="alert">{t.unavailable}</p>;
  const task = taskResult?.data?.items[0];
  const comments = task ? await client.GET("/api/v1/projects/{project_id}/tasks/{task_id}/comments", { params: { path: { project_id: project, task_id: task.id }, query: { limit: 50, ...(commentCursor ? { cursor: commentCursor } : {}) } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined) : undefined;
  if (task && !comments?.data) return <p role="alert">{t.unavailable}</p>;
  const comparison = baseline ? await client.GET("/api/v1/projects/{project_id}/audits/{audit_id}/compare/{baseline_id}", { params: { path: { ...reportPath, baseline_id: baseline }, query: { limit: 50, ...(compareCursor ? { cursor: compareCursor } : {}) } }, signal: AbortSignal.timeout(5000) }).catch(() => undefined) : undefined;
  const data = report.data;
  const filters = { severity, priority, rule_id: rule, url, task_status: taskStatus };
  const exportQuery = new URLSearchParams({ ...(cursor ? { cursor } : {}), ...Object.fromEntries(Object.entries(filters).filter((entry): entry is [string, string] => typeof entry[1] === "string")) });
  return <>
    <p className="muted">{t.source}</p>
    <section><h2>{t.history}</h2><ul>{history.data.items.map((row) => <li key={row.id}><a href={href({ audit: row.id, history_cursor: historyCursor })}>{row.created_at} · {row.mode} · {row.status}</a></li>)}</ul><a href={href({ audit })}>{t.first}</a>{history.data.next_cursor ? <> · <a href={href({ audit, history_cursor: history.data.next_cursor })}>{t.next}</a></> : null}</section>
    <section><h2>{t.coverage}</h2><p>{data.mode} · {data.status} · {job.data.progress.stage}</p>
      {!data.coverage.complete ? <p role="status">{t.partial} {data.coverage.reasons.join(", ")}</p> : null}
      <dl className="facts"><div><dt>{t.received}</dt><dd>{data.coverage.evaluated} / {data.coverage.expected}</dd></div><div><dt>{t.unknown}</dt><dd>{data.coverage.unknown}</dd></div><div><dt>{lang === "ru" ? "Прошло, сек" : "Elapsed, seconds"}</dt><dd>{job.data.progress.elapsed_seconds}</dd></div><div><dt>ETA</dt><dd>{job.data.progress.eta_seconds ?? t.unknown}</dd></div></dl>
      {data.coverage.processed < data.coverage.subjects ? <p>{t.pending}</p> : null}
    </section>
    <section><h2>{lang === "ru" ? "Сравнить отчёты" : "Compare reports"}</h2><form action={base}><input type="hidden" name="lang" value={lang} /><input type="hidden" name="audit" value={audit} /><label>{lang === "ru" ? "ID базового отчёта" : "Baseline audit ID"}<input name="baseline" defaultValue={baseline ?? ""} required /></label><button>{lang === "ru" ? "Сравнить" : "Compare"}</button></form>
      {baseline && !comparison?.data ? <p role="alert">{t.unavailable}</p> : null}
      {comparison?.data ? <><p>{comparison.data.comparable ? (lang === "ru" ? "Сопоставимые настройки" : "Comparable settings") : comparison.data.reasons.join(", ")}</p><p>{lang === "ru" ? "Неизвестные или отсутствующие наблюдения не считаются исправленными." : "Unknown or missing observations are not counted as resolved."}</p><div className="table-scroll" tabIndex={0} role="region" aria-label={lang === "ru" ? "Сравнение" : "Comparison"}><table><thead><tr><th>{t.rule}</th><th>URL</th><th>{lang === "ru" ? "Было" : "Before"}</th><th>{lang === "ru" ? "Стало" : "After"}</th><th>{lang === "ru" ? "Изменение" : "Change"}</th></tr></thead><tbody>{comparison.data.items.map((row) => <tr key={row.fingerprint}><td>{row.rule_id}</td><td>{row.url}</td><td>{row.before ?? t.unknown}</td><td>{row.after ?? t.unknown}</td><td>{row.change}</td></tr>)}</tbody></table></div><a href={href({ audit, baseline })}>{t.first}</a>{comparison.data.next_cursor ? <> · <a href={href({ audit, baseline, compare_cursor: comparison.data.next_cursor })}>{t.next}</a></> : null}</> : null}
    </section>
    <section><h2>{t.issues}</h2><form action={base}><input type="hidden" name="lang" value={lang} /><input type="hidden" name="audit" value={audit} /><label>{t.filter}<select name="severity" defaultValue={severity ?? ""}><option value="">{t.all}</option>{severities.map((s) => <option key={s} value={s}>{s}</option>)}</select></label><label>{t.priority}<select name="priority" defaultValue={priority ?? ""}><option value="">{t.all}</option>{priorities.map((s) => <option key={s} value={s}>{s}</option>)}</select></label><label>{t.rule}<input name="rule_id" maxLength={64} defaultValue={rule ?? ""} /></label><label>URL<input name="url" maxLength={2048} defaultValue={url ?? ""} /></label><label>{lang === "ru" ? "Фильтр статуса задачи" : "Issue task status"}<select name="task_status" defaultValue={taskStatus ?? ""}><option value="">{t.all}</option>{taskStatuses.map((s) => <option key={s} value={s}>{s}</option>)}</select></label><button>{t.apply}</button></form>
      {issues.data.items.length ? <div className="table-scroll"><table><thead><tr><th>{t.rule}</th><th>{t.severity}</th><th>{t.priority}</th><th>{t.affected}</th></tr></thead><tbody>{issues.data.items.map((row) => <tr key={row.id}><td><a href={href({ audit, ...filters, issue_cursor: cursor, issue: row.id })}>{row.rule_id}</a></td><td>{row.severity}</td><td>{row.priority} · {row.score}</td><td>{row.affected_count}</td></tr>)}</tbody></table></div> : <p>{t.noIssues}</p>}
      <a href={href({ audit, ...filters })}>{t.first}</a>{issues.data.next_cursor ? <> · <a href={href({ audit, ...filters, issue_cursor: issues.data.next_cursor })}>{t.next}</a></> : null} · <a href={`/api/projects/${project}/audits/${audit}/export?${exportQuery.toString()}`}>{t.export}</a>
    </section>
    {details?.data && issue ? <section><h2>{t.detail}: {details.data.rule_id}</h2><p>{t.recommendation}: {details.data.recommendation}</p>{details.data.evidence.map((evidence, index) => <dl key={index}><div><dt>URL</dt><dd>{textValue(evidence.url, t.none)}</dd></div><div><dt>{t.expected}</dt><dd>{textValue(evidence.expected, t.none)}</dd></div><div><dt>{t.observed}</dt><dd><pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{JSON.stringify(evidence.observed, null, 2)}</pre></dd></div><div><dt>{t.time}</dt><dd>{textValue(evidence.observed_at, t.none)}</dd></div></dl>)}
      <h3>{lang === "ru" ? "Затронутые URL" : "Affected URLs"}</h3><ul>{affected?.data?.items.map((row) => <li key={row.id} style={{ overflowWrap: "anywhere" }}>{row.url} · {row.observed_at ?? t.unknown}</li>)}</ul><a href={href({ audit, issue, ...filters, issue_cursor: cursor })}>{t.first}</a>{affected?.data?.next_cursor ? <> · <a href={href({ audit, issue, ...filters, issue_cursor: cursor, affected_cursor: affected.data.next_cursor })}>{t.next}</a></> : null}
      {canEdit ? <p><a href={href({ retest_issue: issue, mode: data.mode })}>{lang === "ru" ? "Повторно проверить находку" : "Retest issue"}</a></p> : null}
      <h3>{lang === "ru" ? "Задача" : "Task"}</h3>
      {query.task_error ? <p role="alert">{lang === "ru" ? "Не удалось сохранить. Обновите данные перед повтором." : "Could not save. Refresh before trying again."}</p> : null}
      {!task && canEdit ? <form action={createTask}><input type="hidden" name="project" value={project} /><input type="hidden" name="audit" value={audit} /><input type="hidden" name="issue" value={issue} /><input type="hidden" name="lang" value={lang} /><button>{lang === "ru" ? "Создать задачу" : "Create task"}</button></form> : null}
      {task ? <><p>{task.title} · {task.status} · {task.priority}</p>{canEdit ? <form action={updateTask}><input type="hidden" name="project" value={project} /><input type="hidden" name="audit" value={audit} /><input type="hidden" name="issue" value={issue} /><input type="hidden" name="lang" value={lang} /><input type="hidden" name="task" value={task.id} /><input type="hidden" name="version" value={task.version} /><label>{lang === "ru" ? "Статус задачи" : "Task status"}<select name="status" defaultValue={task.status}><option value="open">open</option><option value="in_progress">in_progress</option><option value="done">done</option></select></label><label>{lang === "ru" ? "UUID исполнителя (необязательно)" : "Assignee UUID (optional)"}<input name="assignee" defaultValue={task.assignee_id ?? ""} /></label><button>{lang === "ru" ? "Сохранить задачу" : "Save task"}</button></form> : null}
        <h4>{lang === "ru" ? "Комментарии" : "Comments"}</h4><ul>{comments?.data?.items.map((row) => <li key={row.id}>{row.body} · {row.created_at}</li>)}</ul><a href={href({ audit, issue, severity, issue_cursor: cursor })}>{t.first}</a>{comments?.data?.next_cursor ? <> · <a href={href({ audit, issue, severity, issue_cursor: cursor, comment_cursor: comments.data.next_cursor })}>{t.next}</a></> : null}
        {canEdit ? <form action={addTaskComment}><input type="hidden" name="project" value={project} /><input type="hidden" name="audit" value={audit} /><input type="hidden" name="issue" value={issue} /><input type="hidden" name="lang" value={lang} /><input type="hidden" name="task" value={task.id} /><input type="hidden" name="key" value={crypto.randomUUID()} /><label>{lang === "ru" ? "Комментарий" : "Comment"}<textarea name="body" required maxLength={4000} /></label><button>{lang === "ru" ? "Добавить комментарий" : "Add comment"}</button></form> : null}</> : null}
    </section> : null}
  </>;
}
