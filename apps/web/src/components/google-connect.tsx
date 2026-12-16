"use client";
import type { components } from "@seo-optimus/contracts/schema";
import { GoogleProperty } from "./google-property";
import { useState } from "react";

export function GoogleConnect({project, ru, failed, children}: {children: React.ReactNode; project: string; ru: boolean; failed: boolean}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(failed);
  async function connect() {
    setBusy(true);
    setError(false);
    try {
      const response = await fetch("/oauth/gsc/connect?project=" + project, {method: "POST", redirect: "error"});
      if (!response.ok) throw new Error();
      const data: unknown = await response.json();
      if (!data || typeof data !== "object" || !("url" in data) || typeof data.url !== "string" ||
          new URL(data.url).origin !== "https://accounts.google.com") throw new Error();
      window.location.assign(data.url);
    } catch { setBusy(false); setError(true); }
  }
  return <section><h2>Google Search Console</h2>
    <button disabled={busy} onClick={() => { void connect(); }}>{busy ? "…" : ru ? "Подключить Google (только чтение)" : "Connect Google (read only)"}</button>
    {error && <p role="alert">{ru ? "Не удалось подключить Google. Повторите попытку." : "Google connection failed. Try again."}</p>}
  {children}</section>;
}

type Grant = components["schemas"]["GrantView"];

export function GrantRow({project, row, ru}: {project: string; row: Grant; ru: boolean}) {
  const [status, setStatus] = useState(row.status);
  const [step, setStep] = useState<"idle" | "confirm" | "sending" | "unknown">("idle");
  const labels = ru ? {
    active: "Доступ разрешён", pending: "Подключение не подтверждено",
    revoked: "Доступ отозван", quarantined: "Доступ заблокирован локально. Google не подтвердил отзыв.",
  } : {
    active: "Access granted", pending: "Connection not confirmed",
    revoked: "Access revoked", quarantined: "Blocked locally. Google has not confirmed revocation.",
  };
  async function revoke() {
    setStep("sending");
    try {
      const query = new URLSearchParams({project, grant: row.id});
      const response = await fetch("/oauth/gsc/grants?" + query.toString(), {method: "DELETE", redirect: "error"});
      if (!response.ok) throw new Error();
      const data: unknown = await response.json();
      if (!data || typeof data !== "object" || !("id" in data) || data.id !== row.id ||
          !("status" in data) || (data.status !== "revoked" && data.status !== "quarantined")) throw new Error();
      setStatus(data.status);
      setStep("idle");
    } catch { setStep("unknown"); }
  }
  return <li>
    <code>{row.id}</code>
    <p role="status">{step === "unknown" ? (ru ? "Результат отзыва неизвестен. Обновите список." : "Revocation outcome unknown. Refresh the list.") : labels[status]}</p>
    {status === "active" && <div hidden={step !== "idle"}><GoogleProperty project={project} row={row} ru={ru} /></div>}
    {status === "active" && step === "idle" && <button type="button" onClick={() => { setStep("confirm"); }}>
      {ru ? "Отозвать доступ" : "Revoke access"}
    </button>}
    {step === "confirm" && <div className="toolbar">
      <span>{ru ? "Отозвать доступ для этого подключения?" : "Revoke access for this connection?"}</span>
      <button type="button" onClick={() => { void revoke(); }}>{ru ? "Подтвердить отзыв" : "Confirm revocation"}</button>
      <button type="button" className="text-button" onClick={() => { setStep("idle"); }}>{ru ? "Отмена" : "Cancel"}</button>
    </div>}
    {step === "sending" && <p role="status">{ru ? "Отзываем доступ…" : "Revoking access…"}</p>}
  </li>;
}
