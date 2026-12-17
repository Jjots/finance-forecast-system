import { useState } from "react";
import { HORIZONS, METRICS } from "../fmt";
import { savedForecasts } from "../offline";
import { Empty, Icon, PageHeading } from "../ui";
import { ForecastResult } from "./Forecast";

export default function OfflineInvestor({ account }: { account: string }) {
  const [selected, setSelected] = useState<number | null>(null);
  const saved = savedForecasts(account);
  const forecast = saved.find((f) => f.id === selected);
  return <main>
    <PageHeading title="Сохранённые прогнозы" description="Нет подключения к сети" />
    {forecast ? <>
      <button onClick={() => setSelected(null)}><Icon name="left" size={15} />К списку</button>
      <ForecastResult f={forecast.result} canExport={false} />
    </> : saved.length ? <div className="grid g2">{saved.map(({ id, result, savedAt }) =>
      <article className="card" key={id}>
        <h2>{result.company_name}</h2>
        <p>{METRICS[result.metric_code]} · {HORIZONS[result.horizon]}</p>
        <p className="muted">Сохранён {new Date(savedAt).toLocaleString("ru-RU")}</p>
        <button className="primary" onClick={() => setSelected(id)}>Открыть<Icon name="arrow" size={15} /></button>
      </article>)}</div> : <Empty text="В этой вкладке пока нет сохранённых прогнозов за последние 30 минут" />}
  </main>;
}
