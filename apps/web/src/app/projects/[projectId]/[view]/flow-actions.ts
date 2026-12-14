"use server";

import { redirect } from "next/navigation";
import { parseFlow } from "../../../../lib/audit-flow";
import { checkFormOrigin, identityClient } from "../../../../lib/identity";
import { language } from "../../../../lib/identity-copy";
import { uuid } from "../../../../lib/jobs";

export async function startFlow(form: FormData): Promise<void> {
  await checkFormOrigin();
  const read = (key: string) => { const value = form.get(key); return typeof value === "string" ? value : ""; };
  const project = read("project"); const lang = language(read("lang")); const key = read("key");
  const data = parseFlow(read);
  if (!uuid.test(project) || !uuid.test(key) || !data) redirect("/workspaces");
  const result = await (await identityClient()).POST("/api/v1/projects/{project_id}/audit-flows", { params: { path: { project_id: project }, header: { "Idempotency-Key": key } }, body: data, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  if (!result?.data) redirect(`/projects/${project}/audit?${new URLSearchParams({ lang, flow_error: "1" }).toString()}`);
  redirect(`/projects/${project}/jobs?${new URLSearchParams({ lang, job: result.data.id }).toString()}`);
}
