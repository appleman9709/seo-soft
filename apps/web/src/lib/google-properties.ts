"use server";

import { headers } from "next/headers";
import { identityClient, checkFormOrigin } from "./identity";
import { googleOrigin } from "./google-bff";
import { uuid } from "./jobs";

async function authorized(project: string, grant: string) {
  const origin = googleOrigin();
  const source = await headers();
  if (!origin || source.get("host") !== new URL(origin).host ||
      source.get("x-forwarded-proto") !== "https" || typeof project !== "string" ||
      typeof grant !== "string" || !uuid.test(project) || !uuid.test(grant)) return null;
  await checkFormOrigin();
  return identityClient();
}

export async function loadProperties(project: string, grant: string, offset: number) {
  const client = await authorized(project, grant);
  if (!client || !Number.isSafeInteger(offset) || offset < 0) return null;
  const result = await client.GET("/api/v1/projects/{project_id}/integrations/gsc/grants/{grant_id}/properties", {
    params: {path: {project_id: project, grant_id: grant}, query: {offset}},
    signal: AbortSignal.timeout(25000),
  });
  return result.data ?? null;
}

export async function selectProperty(project: string, grant: string, property: string) {
  const client = await authorized(project, grant);
  if (!client || typeof property !== "string" || !property || property.length > 2048) return false;
  const result = await client.PATCH("/api/v1/projects/{project_id}/integrations/gsc/grants/{grant_id}/property", {
    params: {path: {project_id: project, grant_id: grant}}, body: {property_id: property},
    signal: AbortSignal.timeout(25000),
  });
  return result.data?.property_id === property;
}

export async function importSearchDay(project: string, grant: string, day: string, key: string) {
  const client = await authorized(project, grant);
  if (!client || typeof key !== "string" || !uuid.test(key) ||
      typeof day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return null;
  const {data, error} = await client.POST("/api/v1/projects/{project_id}/gsc/sync", {
    params: {path: {project_id: project}, header: {"Idempotency-Key": key}},
    body: {schema_version: 1, type: "gsc.sync", synthetic: false, integration_id: grant,
      start_date: day, end_date: day, grains: ["total", "page", "query", "query_page"]},
    signal: AbortSignal.timeout(10000),
  });
  if (error && "code" in error && error.code === "GSC_QUOTA_NOT_CONFIGURED") return "quota_missing";
  return data && data.project_id === project && data.type === "gsc.sync" && !data.synthetic && uuid.test(data.id) ? data.id : null;
}

export async function inspectionPages(project: string, integration: string, after?: string) {
  const client = await authorized(project, integration);
  if (!client || (after && !uuid.test(after))) return null;
  const result = await client.GET("/api/v1/projects/{project_id}/gsc/inspection-pages", {
    params: {path: {project_id: project}, query: {integration_id: integration, ...(after ? {after} : {})}},
    signal: AbortSignal.timeout(10000),
  });
  return result.data ?? null;
}

export async function inspectUrls(project: string, integration: string, ids: string[], key: string) {
  const client = await authorized(project, integration);
  if (!client || !Array.isArray(ids) || !ids.length || ids.length > 100 ||
      !ids.every(id => typeof id === "string" && uuid.test(id)) || typeof key !== "string" || !uuid.test(key)) return null;
  const {data, error} = await client.POST("/api/v1/projects/{project_id}/gsc/inspect", {
    params: {path: {project_id: project}, header: {"Idempotency-Key": key}},
    body: {schema_version: 1, type: "gsc.inspect", synthetic: false, integration_id: integration, page_ids: ids},
    signal: AbortSignal.timeout(10000),
  });
  if (error && "code" in error && error.code === "GSC_INSPECTION_DISABLED") return "disabled";
  return data && data.project_id === project && data.type === "gsc.inspect" && !data.synthetic && uuid.test(data.id) ? data.id : null;
}

export async function inspectionResults(project: string, job: string) {
  const client = await authorized(project, job);
  if (!client) return null;
  const result = await client.GET("/api/v1/projects/{project_id}/gsc/inspections/{job_id}", {
    params: {path: {project_id: project, job_id: job}}, signal: AbortSignal.timeout(10000),
  });
  return result.data?.job_id === job ? result.data.items : null;
}
