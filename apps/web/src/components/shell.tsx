"use client";

import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useRouter } from "next/navigation";
import { JobsPanel } from "./jobs-panel";
import { shellCopy, shellExtras } from "../lib/shell-copy";
import type { Lang } from "../lib/shell-copy";

type ProjectChoice = { id: string; name: string };
export function Shell({ lang, children, project, choices = [], canEdit = false, view = "overview", languageHref }: { lang: Lang; children: ReactNode; project?: ProjectChoice; choices?: ProjectChoice[]; canEdit?: boolean; view?: "overview" | "jobs" | "settings" | "audit" | "tasks"; languageHref?: string }) {
  const t = shellCopy[lang];
  const router = useRouter();
  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const [opened, setOpened] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [theme, setTheme] = useState("light");
  const [themeError, setThemeError] = useState(false);
  useEffect(() => { document.documentElement.lang = lang; setTheme(document.documentElement.dataset.theme === "dark" ? "dark" : "light"); }, [lang]);
  async function changeTheme(next: string): Promise<void> {
    try {
      const response = await fetch("/api/preferences", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ theme: next }), signal: AbortSignal.timeout(5000) });
      if (!response.ok) throw Error("PREFERENCE_FAILED");
      document.documentElement.dataset.theme = next; setTheme(next); setThemeError(false);
    } catch { setThemeError(true); }
  }
  const projectPath = project ? `/projects/${project.id}` : "";
  const languagePath = languageHref ?? (project ? `${projectPath}/${view}?lang=${lang === "ru" ? "en" : "ru"}` : `/workspaces?lang=${lang === "ru" ? "en" : "ru"}`);
  return <div className={`app-shell${collapsed ? " collapsed" : ""}`} lang={lang}>
    <a className="skip-link" href="#content">{t.skip}</a>
    <aside className="sidebar"><a className="brand" href={`/workspaces?lang=${lang}`}><span className="nav-label">SEO Optimus </span><span>AI</span></a><button className="nav-toggle" type="button" aria-label={collapsed ? shellExtras[lang].expand : shellExtras[lang].collapse} aria-expanded={!collapsed} onClick={() => { setCollapsed((value) => !value); }}>{collapsed ? "»" : "«"}</button><nav aria-label={t.navigation}><a href={`/workspaces?lang=${lang}`} title={t.projects}><span className="nav-short" aria-hidden="true">◫</span><span className="nav-label">{t.projects}</span></a>{project ? (["overview", "audit", "tasks", "jobs", "settings"] as const).map((item, index) => <a key={item} title={t[item]} href={`${projectPath}/${item}?lang=${lang}`} aria-current={view === item ? "page" : undefined}><span className="nav-short" aria-hidden="true">{["◉", "⌕", "☑", "≡", "⚙"][index]}</span><span className="nav-label">{t[item]}</span></a>) : null}</nav></aside>
    <div className="shell-body"><header className="topbar">
      {project ? <form className="project-switch" onSubmit={(event) => { event.preventDefault(); const id = new FormData(event.currentTarget).get("project"); if (typeof id === "string" && choices.some((row) => row.id === id)) router.push(`/projects/${id}/${view}?lang=${lang}`); }}><label>{t.project}<select key={project.id} name="project" defaultValue={project.id}>{choices.map((row) => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label><button>{t.open}</button></form> : <span>{t.projects}</span>}
      <div className="toolbar"><a href={languagePath}>{lang === "ru" ? "English" : "Русский"}</a><label>{t.theme}<select value={theme} onChange={(event) => { void changeTheme(event.target.value); }}><option value="light">{t.light}</option><option value="dark">{t.dark}</option></select></label>{project ? <button type="button" ref={trigger} onClick={() => { dialog.current?.showModal(); setOpened(true); }}>{t.drawer}</button> : null}</div>
    </header>{themeError ? <p role="alert">{t.themeError}</p> : null}<main id="content" tabIndex={-1} className="shell-content">{children}</main></div>
    {project ? <dialog ref={dialog} className="jobs-drawer" aria-labelledby="drawer-title" onKeyDown={(event) => {
      if (event.key !== "Tab") return;
      const focusable = [...event.currentTarget.querySelectorAll<HTMLElement>('button:not(:disabled),a[href],select,input,[tabindex="0"]')].filter((element) => element.getClientRects().length > 0 && element.getAttribute("type") !== "hidden");
      const first = focusable[0]; const last = focusable.at(-1);
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    }} onClose={() => { setOpened(false); trigger.current?.focus(); }}><div className="drawer-heading"><h2 id="drawer-title">{t.drawer}</h2><button type="button" onClick={() => { dialog.current?.close(); }}>{t.close}</button></div>{opened ? <JobsPanel key={project.id} project={project.id} lang={lang} canEdit={canEdit} /> : null}</dialog> : null}
  </div>;
}
