import type { NextRequest } from "next/server";
import { createOperationalClient } from "@seo-optimus/contracts/client";
import { getWebConfig } from "../../../lib/config";
import { googleOrigin, rejected } from "../../../lib/google-bff";
import { managedLogin, sessionCookie } from "../../../lib/identity";

// Only the trusted TLS gateway adds this assertion. No browser-supplied body,
// query parameter or existing session is ever exchanged for a login.
export async function POST(request: NextRequest) {
  const origin = googleOrigin();
  if (!managedLogin || !origin || getWebConfig().devAuthEnabled ||
      request.nextUrl.protocol !== "https:" || request.headers.get("host") !== new URL(origin).host ||
      request.headers.get("origin") !== origin) return rejected(403);
  const assertion = request.headers.get("x-seo-oidc-assertion");
  if (!assertion || assertion.length > 8192 || !/^[\w-]+\.[\w-]+\.[\w-]+$/.test(assertion)) return rejected(401);
  const client = createOperationalClient(getWebConfig().apiPort);
  const result = await client.POST("/api/v1/auth/session", {
    headers: { Authorization: "Bearer " + assertion }, signal: AbortSignal.timeout(5000),
  }).catch(() => undefined);
  const session = result?.data;
  if (!session || !/^[0-9a-f]{64}$/.test(session.handle) ||
      !Number.isSafeInteger(session.expires_in) || session.expires_in < 1 || session.expires_in > 1800) {
    return rejected(result?.response.status === 401 ? 401 : result?.response.status === 429 ? 429 : 503);
  }
  return new Response(null, {status: 204, headers: {
    "Cache-Control": "no-store",
    "Set-Cookie": sessionCookie + "=" + session.handle + "; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=" + String(session.expires_in),
  }});
}
