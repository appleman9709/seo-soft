import { cookies, headers } from "next/headers";
import { createOperationalClient } from "@seo-optimus/contracts/client";
import { getWebConfig } from "./config";

export const sessionCookie = "seo_local_session";

export async function identityClient() {
  const config = getWebConfig();
  const token = (await cookies()).get(sessionCookie)?.value;
  const client = createOperationalClient(config.apiPort);
  client.use({ onRequest({ request }) {
    if (token) request.headers.set("Authorization", `Bearer ${token}`);
    return request;
  } });
  return client;
}

export async function checkFormOrigin(): Promise<void> {
  const source = await headers();
  if (source.get("origin") !== `http://127.0.0.1:${String(getWebConfig().webPort)}`) {
    throw new Error("FORM_ORIGIN_INVALID");
  }
}
