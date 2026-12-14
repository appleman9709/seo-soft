"use server";

import { redirect } from "next/navigation";
import { checkFormOrigin, identityClient } from "../../../../lib/identity";
import { language } from "../../../../lib/identity-copy";
import { uuid } from "../../../../lib/jobs";

function field(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}
function destination(form: FormData, failed: boolean): string {
  const project = field(form, "project");
  if (!uuid.test(project)) return "/workspaces";
  const query = new URLSearchParams({ lang: language(field(form, "lang")) });
  for (const key of ["audit", "issue"]) if (uuid.test(field(form, key))) query.set(key, field(form, key));
  if (failed) query.set("task_error", "1");
  return `/projects/${project}/audit?${query.toString()}`;
}

export async function createTask(form: FormData): Promise<void> {
  await checkFormOrigin();
  const project = field(form, "project"); const issue = field(form, "issue");
  if (!uuid.test(project) || !uuid.test(issue)) redirect(destination(form, true));
  const result = await (await identityClient()).POST("/api/v1/projects/{project_id}/tasks", { params: { path: { project_id: project } }, body: { issue_id: issue }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  redirect(destination(form, !result?.data));
}

export async function updateTask(form: FormData): Promise<void> {
  await checkFormOrigin();
  const project = field(form, "project"); const task = field(form, "task");
  const status = field(form, "status"); const assignee = field(form, "assignee"); const version = field(form, "version");
  if (!uuid.test(project) || !uuid.test(task) || !["open", "in_progress", "done"].includes(status) || (assignee !== "" && !uuid.test(assignee)) || !/^[1-9]\d{0,8}$/.test(version)) redirect(destination(form, true));
  const typedStatus = status as "open" | "in_progress" | "done";
  const result = await (await identityClient()).PATCH("/api/v1/projects/{project_id}/tasks/{task_id}", { params: { path: { project_id: project, task_id: task }, header: { "If-Match": `"${version}"` } }, body: { status: typedStatus, assignee_id: assignee || null }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  redirect(destination(form, !result?.data));
}

export async function addTaskComment(form: FormData): Promise<void> {
  await checkFormOrigin();
  const project = field(form, "project"); const task = field(form, "task"); const key = field(form, "key"); const body = field(form, "body");
  if (!uuid.test(project) || !uuid.test(task) || !uuid.test(key) || !body.trim() || body.length > 4000) redirect(destination(form, true));
  const result = await (await identityClient()).POST("/api/v1/projects/{project_id}/tasks/{task_id}/comments", { params: { path: { project_id: project, task_id: task }, header: { "Idempotency-Key": key } }, body: { body }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  redirect(destination(form, !result?.data));
}
