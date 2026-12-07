import createClient from "openapi-fetch";
import type { paths } from "./schema.ts";

// Internal fixed-loopback client. BFF adds Bearer auth server-side for T01 routes.
export function createOperationalClient(port: number) {
  if (!Number.isInteger(port) || port < 1024 || port > 65535) {
    throw new Error("CLIENT_CONFIG_INVALID");
  }
  return createClient<paths>({
    baseUrl: `http://127.0.0.1:${String(port)}`,
    fetch: (request) => globalThis.fetch(request),
    cache: "no-store",
    redirect: "error",
    credentials: "omit",
  });
}
