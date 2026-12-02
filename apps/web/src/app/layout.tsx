import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";

export const metadata: Metadata = {
  title: "SEO Optimus AI — локальная среда",
  description: "Состояние локальной среды SEO Optimus AI",
};

export default function RootLayout({ children }: { children: ReactNode }): ReactNode {
  return <html lang="ru"><body>{children}</body></html>;
}
