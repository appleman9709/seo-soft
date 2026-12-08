import { cookies } from "next/headers";
import { getWebConfig } from "../../../lib/config";

export async function POST(request: Request): Promise<Response> {
  const headers = { "Cache-Control": "no-store" };
  if (request.headers.get("origin") !== `http://127.0.0.1:${String(getWebConfig().webPort)}`) return Response.json({ code: "ORIGIN_INVALID" }, { status: 403, headers });
  const value: unknown = await request.json().catch(() => null);
  if (typeof value !== "object" || value === null || !("theme" in value) || Object.keys(value).length !== 1 || (value.theme !== "light" && value.theme !== "dark")) return Response.json({ code: "INVALID_PREFERENCE" }, { status: 422, headers });
  (await cookies()).set("seo_ui_theme", value.theme, { httpOnly: true, sameSite: "strict", secure: false, path: "/", maxAge: 31536000 });
  return Response.json({ theme: value.theme }, { headers });
}
