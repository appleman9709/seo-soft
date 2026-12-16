import type { NextRequest } from "next/server";
import { identityClient, sessionCookie } from "../../../../lib/identity";
import { cookieName, finishGoogle, googleOrigin, rejected } from "../../../../lib/google-bff";

function trusted(request: NextRequest) {
  const origin = googleOrigin();
  return origin && request.nextUrl.protocol === "https:" && request.headers.get("host") === new URL(origin).host &&
    request.cookies.has(cookieName);
}

// Commit a same-site document before posting: the login cookie stays Strict.
export function GET(request: NextRequest) {
  const nonce = request.headers.get("x-nonce");
  if (!trusted(request) || !nonce || !/^[a-zA-Z0-9+/=]+$/.test(nonce)) return rejected(403);
  return new Response(`<!doctype html><meta charset="utf-8"><title>Google Search Console</title>
    <form method="post" action="/oauth/gsc/callback"><button>Continue / Продолжить</button></form>
    <script nonce="${nonce}">
      const params = new URLSearchParams(location.search);
      history.replaceState(null, "", location.pathname);
      const policy = document.createElement("meta");
      policy.name = "referrer"; policy.content = "same-origin";
      document.head.append(policy);
      const form = document.forms[0];
      for (const [name, value] of params) {
        if (!["state","code","error"].includes(name)) continue;
        const field = document.createElement("input");
        field.type = "hidden"; field.name = name; field.value = value;
        form.append(field);
      }
      form.submit();
    </script>`, {headers: {"Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store","Referrer-Policy":"no-referrer"}});
}

export async function POST(request: NextRequest) {
  if (!trusted(request) || request.headers.get("origin") !== googleOrigin() ||
      !request.cookies.has(sessionCookie) || request.headers.get("content-type") !== "application/x-www-form-urlencoded" ||
      !request.headers.has("content-length") || Number(request.headers.get("content-length")) > 8192) return rejected(403);
  try {
    return await finishGoogle(await identityClient(), new URLSearchParams(await request.text()), request.cookies.get(cookieName)?.value ?? "");
  } catch { return rejected(502); }
}
