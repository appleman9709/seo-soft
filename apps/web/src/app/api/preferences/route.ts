import { cookies } from "next/headers";
import { getWebConfig } from "../../../lib/config";

export async function POST(request: Request): Promise<Response> {
  const headers = { "Cache-Control": "no-store" };
  if (request.headers.get("origin") !== `http://127.0.0.1:${String(getWebConfig().webPort)}`) return Response.json({ code: "ORIGIN_INVALID" }, { status: 403, headers });
  const reader = request.body?.getReader();
  if (!reader) return Response.json({ code: "INVALID_PREFERENCE" }, { status: 422, headers });
  const chunks: Uint8Array[] = []; let size = 0;
  try {
    for (;;) {
      const chunk = await reader.read(); if (chunk.done) break;
      size += chunk.value.byteLength;
      if (size > 1024) { await reader.cancel(); return Response.json({ code: "REQUEST_TOO_LARGE" }, { status: 413, headers }); }
      chunks.push(chunk.value);
    }
  } finally { reader.releaseLock(); }
  const body = new Uint8Array(size); let offset = 0;
  for (const chunk of chunks) { body.set(chunk, offset); offset += chunk.byteLength; }
  let value: unknown;
  try { value = JSON.parse(new TextDecoder().decode(body)) as unknown; } catch { value = null; }
  if (typeof value !== "object" || value === null || !("theme" in value) || Object.keys(value).length !== 1 || (value.theme !== "light" && value.theme !== "dark")) return Response.json({ code: "INVALID_PREFERENCE" }, { status: 422, headers });
  (await cookies()).set("seo_ui_theme", value.theme, { httpOnly: true, sameSite: "strict", secure: false, path: "/", maxAge: 31536000 });
  return Response.json({ theme: value.theme }, { headers });
}
