import type { NextRequest } from "next/server";
import { identityClient, sessionCookie } from "../../../../lib/identity";
import { googleOrigin, rejected, startGoogle } from "../../../../lib/google-bff";

export async function POST(request: NextRequest) {
  const origin = googleOrigin();
  if (!origin || request.nextUrl.protocol !== "https:" || request.headers.get("origin") !== origin ||
      request.headers.get("host") !== new URL(origin).host || !request.cookies.has(sessionCookie)) return rejected(403);
  try {
    return await startGoogle(await identityClient(), request.nextUrl.searchParams.get("project") ?? "", origin);
  } catch { return rejected(502); }
}
