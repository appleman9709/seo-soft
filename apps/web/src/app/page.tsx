import type { ReactNode } from "react";
import { fetchReadiness } from "../lib/health";
import { contractsPackageName } from "../lib/workspace";

export const dynamic = "force-dynamic";

export default async function Home(): Promise<ReactNode> {
  const health = await fetchReadiness();
  const labels = { up: "Доступен", down: "Недоступен", unknown: "Не проверен" };
  const names = { api: "API", postgres: "PostgreSQL", redis: "Redis", storage: "Хранилище" };

  return (
    <main>
      <p className="eyebrow">Локальная среда · T00</p>
      <h1>SEO Optimus AI</h1>
      <section aria-labelledby="readiness-title">
        <h2 id="readiness-title">Проверка готовности</h2>
        <p className={health.status === "ready" ? "success" : "warning"} role="status">
          {health.status === "ready" ? "Среда готова к работе" : "Среда пока не готова"}
        </p>
        <dl>
          {Object.entries(health.checks).map(([name, state]) => (
            <div key={name}>
              <dt>{names[name as keyof typeof names]}</dt>
              <dd>{labels[state]}</dd>
            </div>
          ))}
        </dl>
        <a className="button" href="/">Проверить снова</a>
      </section>
      <p>Бизнес-функции еще не подключены. Здесь показаны результаты текущей проверки локальных сервисов.</p>
      <span hidden data-contract-package={contractsPackageName} />
    </main>
  );
}
