import type { components } from "@seo-optimus/contracts/schema";
import type { Lang } from "../lib/shell-copy";

type Check = components["schemas"]["AnomalyCheck"];
type Signal = components["schemas"]["Anomaly"];

export function GscAnomalies({check, lang, compact = false}: {
  check: Check; lang: Lang; compact?: boolean;
}) {
  const ru = lang === "ru";
  const names = ru
    ? {clicks: "Клики", impressions: "Показы", ctr: "CTR", position: "Позиция"}
    : {clicks: "Clicks", impressions: "Impressions", ctr: "CTR", position: "Position"};
  const number = new Intl.NumberFormat(ru ? "ru-RU" : "en-US", {maximumFractionDigits: 2});
  const signed = new Intl.NumberFormat(ru ? "ru-RU" : "en-US", {maximumFractionDigits: 2, signDisplay: "exceptZero"});
  function format(signal: Signal, field: "previous" | "current" | "change" | "threshold") {
    const formatter = field === "change" ? signed : number;
    if (signal.metric !== "ctr") return formatter.format(signal[field]);
    const unit = field === "previous" || field === "current" ? "%" : ru ? " п. п." : " pp";
    return formatter.format(signal[field] * 100) + unit;
  }
  const title = ru ? "Аномалии" : "Anomalies";
  const count = check.signals.length;
  const status = {
    incomplete: ru ? "Проверка недоступна: нужны два полных периода без предварительных данных." : "Not evaluated: both periods need complete, final data.",
    invalid_order: ru ? "Период сравнения должен закончиться до начала текущего." : "The comparison period must end before the current period starts.",
    low_volume: ru
      ? `Недостаточно данных: в предыдущем периоде нужно не менее ${String(check.min_impressions)} показов.`
      : `Not enough data: at least ${String(check.min_impressions)} previous impressions are required.`,
    evaluated: count ? (ru ? "Изменения достигли порога" : "Changes reached the threshold")
      : (ru ? "Проверенные показатели не достигли порогов." : "No thresholds reached for evaluated metrics."),
  };
  const message = status[check.status];
  const evidence = <>
    {count > 0 && <ul>
      {check.signals.map(signal => <li key={signal.metric}>
        <strong>{names[signal.metric]} · {signal.impact === "improved"
          ? (ru ? "улучшение" : "improved") : (ru ? "ухудшение" : "declined")}</strong>
        {" "}{format(signal, "previous")} → {format(signal, "current")} ({format(signal, "change")})
        {" · "}{ru ? "порог по модулю" : "absolute threshold"} ≥ {format(signal, "threshold")}
      </li>)}
    </ul>}
    {check.status === "evaluated" && check.skipped.length > 0 &&
      <p>{ru ? "Не оценивались: " : "Not evaluated: "}{check.skipped.map(field => names[field]).join(", ")}.</p>}
  </>;
  if (compact && !count && (check.status !== "evaluated" || !check.skipped.length)) {
    return <span className="gsc-signals">{title} · {message}</span>;
  }
  if (compact) {
    return <details className="gsc-signals">
      <summary>{title} · {count ? check.signals.map(signal => names[signal.metric]).join(", ") : message}</summary>
      {evidence}
    </details>;
  }
  return <div className="notice gsc-signals">
    <h3>{title}</h3>
    <p>{message}</p>
    {evidence}
    <small>{ru ? "Сигналы показывают изменения, а не их причины. Для позиции меньшее число лучше." :
      "Signals describe changes, not causes. A lower position number is better."}</small>
  </div>;
}
