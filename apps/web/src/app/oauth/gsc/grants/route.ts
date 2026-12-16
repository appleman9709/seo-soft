import type { NextRequest } from "next/server";
import { identityClient, sessionCookie } from "../../../../lib/identity";
import { googleOrigin, rejected, revokeGrant } from "../../../../lib/google-bff";

export async function DELETE(request: NextRequest) {
  const origin = googleOrigin();
  if (!origin || request.nextUrl.protocol !== "https:" || request.headers.get("origin") !== origin ||
      request.headers.get("host") !== new URL(origin).host || !request.cookies.has(sessionCookie)) return rejected(403);
  const params = request.nextUrl.searchParams;
  if (params.getAll("project").length !== 1 || params.getAll("grant").length !== 1) return rejected();
  return revokeGrant(await identityClient(), params.get("project") ?? "", params.get("grant") ?? "");
}
