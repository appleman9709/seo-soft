import { googleOrigin } from "./google-bff";
import { cookies, headers } from "next/headers";
import { createOperationalClient } from "@seo-optimus/contracts/client";
import { getWebConfig } from "./config";

export const managedLogin = process.env.GSC_OIDC_ISSUER !== undefined;
export const sessionCookie = managedLogin ? "__Host-seo-session" : "seo_local_session";

export function validFormOrigin(source: Pick<Headers, "get">) {
  const origin = googleOrigin();
  if (managedLogin && (!origin || source.get("host") !== new URL(origin).host ||
      source.get("x-forwarded-proto") !== "https")) return false;
  return source.get("origin") === (origin ?? `http://127.0.0.1:${String(getWebConfig().webPort)}`);
}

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
  if (!validFormOrigin(source)) {
    throw new Error("FORM_ORIGIN_INVALID");
  }
}
