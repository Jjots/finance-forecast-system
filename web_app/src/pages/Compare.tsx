import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { money, ru } from "../fmt";
import { useMetrics } from "../data";
import { Empty, Failure, Icon, PageHeading, PeriodFields, Risk, Skeleton } from "../ui";

const COLORS = ["#3B5BDB", "#0EA5A4", "#B7791F", "#C0392B", "#7048E8"];
type Point = { date: string; value: number };
type Compared = {
  company: { company_id: number; company_name: string };
  series: Point[];
  forecast: Point[];
  forecast_year: number | null;
  mape: number | null;
  risk: string;
};

function plot(rows: Compared[], indexed: boolean) {
  const points = new Map<string, Record<string, number | string>>();
  const assign = (date: string, key: string, value: number) => {
    const entry = points.get(date) ?? { date };
    entry[key] = value;
    points.set(date, entry);
  };
  for (const row of rows) {
    const key = String(row.company.company_id);
    const base = row.series.find((point) => point.value !== 0);
    if (indexed && !base) continue;
    for (const point of row.series) {
      if (!indexed || point.date >= base!.date) assign(point.date, key, indexed ? point.value / base!.value * 100 : point.value);
    }
    if (!indexed) {
      for (const point of row.forecast) assign(point.date, key + "f", point.value);
    }
  }
  return [...points.values()].sort((a, b) => String(a.date).localeCompare(String(b.date)));
}

function ComparisonChart({ rows, indexed }: { rows: Compared[]; indexed: boolean }) {
  const data = plot(rows, indexed);
  return <div className="card"><h2>{indexed ? "Индекс (первое ненулевое значение = 100)" : "История и одобренные прогнозы, ₽"}</h2>
    {!data.length ? <Empty text="Нет данных за выбранный период" /> :
      <ResponsiveContainer height={290}><LineChart data={data}>
        <CartesianGrid stroke="var(--border)" />
        <XAxis dataKey="date" height={42} tick={{ fontSize: 11 }} label={{ value: "Дата", position: "insideBottom", fontSize: 11 }} />
        <YAxis tick={{ fontSize: 11 }} width={indexed ? 58 : 100} tickFormatter={indexed ? (v) => ru(v, 0) : money}
          label={{ value: indexed ? "Индекс" : "Значение, ₽", angle: -90, position: "insideLeft", fontSize: 11 }} />
        <Tooltip formatter={(v: number) => indexed ? ru(v, 1) : money(v)} /><Legend />
        {rows.flatMap((r, i) => {
          const key = r.company.company_id;
          const fact = <Line key={key} dataKey={String(key)} name={r.company.company_name} stroke={COLORS[i]} dot={false} connectNulls={false} />;
          return indexed || !r.forecast.length ? [fact] : [fact, <Line key={key + "f"} dataKey={key + "f"} name={r.company.company_name + " · прогноз"}
            stroke={COLORS[i]} strokeDasharray="6 4" dot={{ r: 2 }} connectNulls={false} />];
        })}
      </LineChart></ResponsiveContainer>}
  </div>;
}

export default function Compare() {
  const metrics = useMetrics();
  const limit = 5;
  const [params] = useSearchParams();
  const fromCompany = Number(params.get("company"));
  const [sel, setSel] = useState<number[]>(Number.isSafeInteger(fromCompany) && fromCompany > 0 ? [fromCompany] : []);
  const [metric, setMetric] = useState("revenue");
  const [from, setFrom] = useState(""), [to, setTo] = useState("");
  const cs = useQuery({ queryKey: ["companies", "all"], queryFn: () => api("/companies?size=100") });
  const run = useMutation({ mutationFn: () => api<Compared[]>("/compare", { method: "POST", json: { company_ids: sel, metric, from: from || null, to: to || null } }) });
  const toggle = (id: number) => setSel((s) => s.includes(id) ? s.filter((x) => x !== id) : s.length < limit ? [...s, id] : s);
  const rows = run.data ?? [];
  const invalidPeriod = Boolean(from && to && from > to);
  return <>
    <PageHeading title="Сравнение компаний" description={`Выберите от 2 до ${limit} компаний и период анализа`} />
    <div className="card">
      {cs.isLoading && <Skeleton />}{cs.error && <Failure error={cs.error} retry={() => cs.refetch()} />}
      <div className="row">{cs.data?.items.map((c: Compared["company"]) => <label className="choice" key={c.company_id}>
        <input type="checkbox" checked={sel.includes(c.company_id)} disabled={sel.length >= limit && !sel.includes(c.company_id)}
          onChange={() => toggle(c.company_id)} /> {c.company_name}
      </label>)}</div>
      <p role="status" className={sel.length >= limit ? "attention" : "muted"}>Выбрано {sel.length} из {limit}{sel.length >= limit ? " · достигнут лимит" : ""}</p>
      <div className="row">
        <label className="field">Показатель<select value={metric} onChange={(e) => setMetric(e.target.value)}>
          {Object.entries(metrics).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select></label>
        <PeriodFields from={from} to={to} setFrom={setFrom} setTo={setTo} />
        <button className="primary" disabled={sel.length < 2 || invalidPeriod || run.isPending} onClick={() => run.mutate()}><Icon name="compare" size={16} />Сравнить</button>
        <button disabled={run.isPending} onClick={() => { setSel([]); run.reset(); }}>Очистить</button>
      </div>
      {invalidPeriod && <p className="err" role="alert">Начало периода должно быть раньше окончания.</p>}
    </div>
    {run.isPending && <Skeleton />}
    {run.error && <Failure error={run.error} />}
    {rows.length > 0 && <>
      <ComparisonChart rows={rows} indexed={false} /><ComparisonChart rows={rows} indexed />
      <div className="card table-scroll"><table>
        <thead><tr><th>Компания</th><th>Последнее значение за период</th><th>Одобренный прогноз на год</th><th>MAPE</th><th>Риск</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.company.company_id}><td>{r.company.company_name}</td><td>{money(r.series.at(-1)?.value)}</td>
          <td>{r.forecast_year == null ? "Нет одобренного прогноза" : money(r.forecast_year)}</td>
          <td>{r.mape == null ? "—" : `${ru(r.mape, 1)}%`}</td><td><Risk v={r.risk} /></td></tr>)}</tbody>
      </table></div>
    </>}
  </>;
}
