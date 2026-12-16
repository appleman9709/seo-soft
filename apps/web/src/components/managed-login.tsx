"use client";

import { useState } from "react";
import type { Lang } from "../lib/shell-copy";

export function ManagedLogin({lang}: {lang: Lang}) {
  const [state, setState] = useState<"ready" | "busy" | "failed">("ready");
  const ru = lang === "ru";
  async function signIn() {
    setState("busy");
    const result = await fetch("/auth/session", {method: "POST", redirect: "error", cache: "no-store"}).catch(() => null);
    if (result?.status === 204) window.location.replace("/workspaces?lang=" + lang);
    else setState("failed");
  }
  return <>
    <p>{ru ? "Подтвердите вход с помощью многофакторной аутентификации в своей организации." : "Sign in with your organization’s multi-factor authentication."}</p>
    <button type="button" disabled={state === "busy"} onClick={() => { void signIn(); }}>
      {state === "busy" ? "…" : ru ? "Войти через организацию" : "Sign in with your organization"}
    </button>
    {state === "failed" && <p role="alert">{ru ? "Вход не подтверждён. Проверьте сеанс организации и повторите попытку." : "Sign-in failed. Check your organization session and try again."}</p>}
  </>;
}
