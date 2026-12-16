"use server";

import { googleOrigin } from "../../lib/google-bff";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { checkFormOrigin, identityClient, managedLogin, sessionCookie } from "../../lib/identity";
import { language } from "../../lib/identity-copy";
import { getWebConfig } from "../../lib/config";

function field(form: FormData, name: string): string {
  const value = form.get(name);
  return typeof value === "string" ? value : "";
}

function destination(form: FormData, values: Record<string, string> = {}): string {
  return `/workspaces?${new URLSearchParams({ lang: language(field(form, "lang")), workspace: field(form, "workspace"), project: field(form, "project"), ...values }).toString()}`;
}

export async function login(form: FormData): Promise<void> {
  await checkFormOrigin();
  const account = field(form, "account");
  if (managedLogin || !getWebConfig().devAuthEnabled || (account !== "owner" && account !== "colleague")) redirect("/login?error=1");
  const result = await (await identityClient()).POST("/api/v1/auth/dev-session", { body: { account }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  if (!result?.data) redirect("/login?error=1");
  (await cookies()).set(sessionCookie, result.data.access_token, { httpOnly: true, sameSite: "strict", secure: Boolean(googleOrigin()), path: "/", maxAge: 1800 });
  redirect(destination(form));
}

export async function logout(): Promise<void> {
  await checkFormOrigin();
  const jar = await cookies();
  if (managedLogin) {
    const result = await (await identityClient()).DELETE("/api/v1/auth/session", {
      signal: AbortSignal.timeout(5000),
    }).catch(() => undefined);
    for (const name of [sessionCookie, "__Host-gsc-session"]) {
      jar.set(name, "", {path: "/", maxAge: 0, httpOnly: true, secure: true, sameSite: "strict"});
    }
    if (result?.response.status !== 204 && result?.response.status !== 401) redirect("/login?error=logout");
  } else jar.delete(sessionCookie);
  redirect("/login");
}

export async function createWorkspace(form: FormData): Promise<void> {
  await checkFormOrigin();
  const result = await (await identityClient()).POST("/api/v1/workspaces", { body: { name: field(form, "name"), timezone: field(form, "timezone"), monthly_budget_usd: "0" }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  redirect(result?.data ? destination(form, { workspace: result.data.id, project: "" }) : destination(form, { error: "1" }));
}

export async function createProject(form: FormData): Promise<void> {
  await checkFormOrigin();
  const result = await (await identityClient()).POST("/api/v1/workspaces/{workspace_id}/projects", { params: { path: { workspace_id: field(form, "workspace") } }, body: { name: field(form, "name"), primary_url: field(form, "url"), timezone: field(form, "timezone"), default_locale: field(form, "locale"), monthly_budget_usd: "0" }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  redirect(result?.data ? destination(form, { project: result.data.id }) : destination(form, { error: "1" }));
}

export async function addDomain(form: FormData): Promise<void> {
  await checkFormOrigin();
  const scope = field(form, "scope");
  if (scope !== "owned" && scope !== "competitor") redirect(destination(form, { error: "1" }));
  const result = await (await identityClient()).POST("/api/v1/projects/{project_id}/domains", { params: { path: { project_id: field(form, "project") } }, body: { hostname: field(form, "hostname"), scope }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  redirect(destination(form, result?.data ? {} : { error: "1" }));
}

export async function verifyDomain(form: FormData): Promise<void> {
  await checkFormOrigin();
  const result = await (await identityClient()).POST("/api/v1/projects/{project_id}/domains/{domain_id}/verify", { params: { path: { project_id: field(form, "project"), domain_id: field(form, "domain") } }, signal: AbortSignal.timeout(6000) }).catch(() => undefined);
  redirect(destination(form, result?.data ? {} : { error: "1" }));
}
