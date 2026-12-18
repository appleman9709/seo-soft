import { createHash, randomBytes } from "node:crypto";
import { redirect } from "next/navigation";
import { checkFormOrigin, identityClient } from "../lib/identity";
import type { Lang } from "../lib/shell-copy";

const endpoint = "/api/v1/projects/{project_id}/gsc/fixture" as const;
const resource = "/api/v1/projects/{project_id}/gsc/fixture/{integration_id}" as const;

export async function GscFixture({ project, lang, failed }: {project:string; lang:Lang; failed:boolean}) {
  const path = { project_id: project };
  const client = await identityClient();
  const result = await client.GET(endpoint, { params: { path }, signal: AbortSignal.timeout(5000) }).catch(() => undefined);
  if (result?.response.status === 404) return null;
  const data = result?.data;
  const ru = lang === "ru";
  const back = `/projects/${project}/settings?lang=${lang}`;
  const error = back + "&fixture_error=1";
  const id = data?.id;
  const version = data?.version;

  async function connect() {
    "use server";
    await checkFormOrigin();
    const api = await identityClient();
    const verifier = randomBytes(32).toString("base64url");
    const challenge = createHash("sha256").update(verifier).digest("base64url");
    const grant = await api.POST("/api/v1/projects/{project_id}/gsc/fixture/connect", {
      params: { path }, body: {challenge}, signal: AbortSignal.timeout(5000),
    }).catch(() => undefined);
    if (!grant?.data) redirect(error);
    const {state, code} = grant.data;
    const response = await api.POST("/api/v1/projects/{project_id}/gsc/fixture/callback", {
      params: { path }, body: {state, code, verifier}, signal: AbortSignal.timeout(5000),
    }).catch(() => undefined);
    redirect(response?.data ? back : error);
  }

  async function syncDay(form: FormData) {
    "use server";
    await checkFormOrigin();
    const day = form.get("day");
    const key = form.get("key");
    if (!id || typeof day !== "string" || typeof key !== "string") redirect(error);
    const api = await identityClient();
    const job = await api.POST("/api/v1/projects/{project_id}/gsc/fixture/sync", {
      params: { path, header: { "Idempotency-Key": key } },
      body: {
        integration_id: id, start_date: day, end_date: day,
        grains: ["total", "page", "query", "query_page"],
        schema_version: 1, type: "gsc.fixture.sync", synthetic: true,
      },
      signal: AbortSignal.timeout(5000),
    }).catch(() => undefined);
    if (!job?.data) redirect(error);
    redirect(`/projects/${project}/jobs?lang=${lang}&job=${job.data.id}`);
  }

  async function change(form: FormData) {
    "use server";
    await checkFormOrigin();
    if (!id || !version) redirect(error);
    const api = await identityClient();
    const params = {path: {...path, integration_id: id}, header: {"If-Match": `"${String(version)}"`}};
    const property = form.get("property");
    if (typeof property === "string") {
      const saved = await api.PATCH(resource, {params, body:{property_id: property}, signal: AbortSignal.timeout(5000)}).catch(() => undefined);
      redirect(saved?.data ? back : error);
    }
    if (form.get("disconnect") !== "yes") redirect(error);
    const removed = await api.DELETE(resource, {params, signal: AbortSignal.timeout(5000)}).catch(() => undefined);
    redirect(removed?.response.ok ? back : error);
  }

  return <section>
    <h2>Google Search Console</h2>
    <p>{ru ? "Локальная симуляция. Используются только тестовые ресурсы." : "Local simulation. Only sample properties are available."}</p>
    {failed || !data ? <p role="alert">{ru ? "Обновите настройки и повторите попытку." : "Refresh settings and try again."}</p> : null}
    {data && !id ? <form action={connect}><button>{ru ? "Подключить тестовый аккаунт" : "Connect sample account"}</button></form> : null}
    {id && !data.property_id ? <form action={change}>
      <label>{ru ? "Ресурс" : "Search Console property"}
        <select name="property" required defaultValue="">
          <option value="" disabled>{ru ? "Выберите ресурс" : "Choose a property"}</option>
          {(data.properties ?? []).map(value => <option key={value}>{value}</option>)}
        </select>
      </label>
      <button>{ru ? "Сохранить ресурс" : "Save property"}</button>
    </form> : null}
    {data?.property_id ? <p>{data.property_id}</p> : null}
    {data?.property_id && id && <a href={`/projects/${project}/overview?lang=${lang}&source=fixture&integration=${id}`}>{ru ? "Сравнить периоды" : "Compare periods"}</a>}
    {data?.property_id ? <form action={syncDay}>
      <input type="hidden" name="key" value={crypto.randomUUID()} />
      <label>{ru ? "Дата тестового импорта" : "Sample import date"}
        <input type="date" name="day" required />
      </label>
      <button>{ru ? "Импортировать тестовые данные" : "Import sample data"}</button>
    </form> : null}
    {id ? <form action={change}>
      <label><input type="checkbox" name="disconnect" value="yes" required />{ru ? "Подтверждаю отключение" : "Confirm disconnection"}</label>
      <button>{ru ? "Отключить" : "Disconnect"}</button>
    </form> : null}
  </section>;
}
