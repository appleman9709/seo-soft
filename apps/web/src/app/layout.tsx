import type { Metadata } from "next";
import type { ReactNode } from "react";
import { cookies } from "next/headers";
import "./globals.css";

export const metadata: Metadata = {
  title: "SEO Optimus AI — локальная среда",
  description: "Состояние локальной среды SEO Optimus AI",
};

export default async function RootLayout({ children }: { children: ReactNode }): Promise<ReactNode> {
  const theme = (await cookies()).get("seo_ui_theme")?.value === "dark" ? "dark" : "light";
  return <html lang="ru" data-theme={theme}><body>{children}</body></html>;
}
