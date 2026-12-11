import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { HORIZONS, FINANCIAL_LABELS, money, ru } from "../fmt";
import { useMetrics } from "../data";
import { Empty, Failure, Icon, Kpi, PageHeading, Risk, Skeleton } from "../ui";
import { ForecastResult } from "./Forecast";

function Review({ id, onDone }: { id: number; onDone: () => void }) {
  const f = useQuery({ queryKey: ["forecast", id], queryFn: () => api(`/forecasts/${id}`) });
  const [reason, setReason] = useState("");
  const decide = useMutation({ mutationFn: (ok: boolean) => api(`/forecasts/${id}/${ok ? "approve" : "reject"}`, { method: "POST", json: ok ? undefined : { reason } }), onSuccess: onDone });
  if (f.isLoading) return <Skeleton />;
  if (f.error) return <Failure error={f.error} retry={() => f.refetch()} />;
  return (<><ForecastResult f={f.data} />
    <div className="card row"><div className="field" style={{ flex: 1 }}><label htmlFor="r">Причина отклонения</label><input id="r" value={reason} onChange={(e) => setReason(e.target.value)} /></div>
      <button className="primary" disabled={decide.isPending} onClick={() => decide.mutate(true)}><Icon name="shield" size={16} />Одобрить и опубликовать</button>
      <button className="danger" disabled={decide.isPending || reason.length < 3} onClick={() => decide.mutate(false)}>Отклонить</button></div>
    {decide.error && <Failure error={decide.error} />}</>);
}

export default function Risks() {
  const metrics = useMetrics();
  const qc = useQueryClient(); const [open, setOpen] = useState<number | null>(null);
  const [selection, setSelection] = useState(""), [metric, setMetric] = useState("revenue");
  const companies = useQuery({ queryKey: ["companies", "all"], queryFn: () => api("/companies?size=100") });
  const company = selection || companies.data?.items[0]?.company_id;
  const scope = `company_id=${company}&metric=${metric}`;
  const q = useQuery({ queryKey: ["pending"], queryFn: () => api("/forecasts/pending-review"), staleTime: 0 });
  const models = useQuery({ queryKey: ["models", company], queryFn: () => api(`/models?company_id=${company}`), enabled: !!company });
  const vol = useQuery({ queryKey: ["volatility", scope], queryFn: () => api(`/analytics/volatility?${scope}`), enabled: !!company });
  const retro = useQuery({ queryKey: ["retro", scope], queryFn: () => api(`/analytics/retro-accuracy?${scope}`), enabled: !!company, staleTime: 0 });
  const versions = models.data?.filter((m: any) => m.metric_code === metric) ?? [];
  return (<>
    <PageHeading title="Аналитика рисков" description="Экспертная проверка прогнозов, волатильность и качество моделей" />
    <div className="card table-scroll"><h2>Проверка прогнозов</h2>
      {q.isLoading ? <Skeleton /> : q.error ? <Failure error={q.error} /> : !q.data.length ? <Empty text="Очередь проверки пуста" /> :
        <table><thead><tr><th>Компания</th><th>Показатель</th><th>Горизонт</th><th>Модель</th><th>MAPE</th><th /></tr></thead><tbody>
          {q.data.map((f: any) => <tr key={f.forecast_id}><td>{f.company_name}</td><td>{FINANCIAL_LABELS[f.metric_code]}</td><td>{HORIZONS[f.horizon]}</td><td>{f.algorithm}</td><td>{f.mape == null ? "н/п" : `${ru(f.mape, 1)}%`}</td><td className="action-cell"><button className="compact" onClick={() => setOpen(f.forecast_id)}>Проверить<Icon name="arrow" size={15} /></button></td></tr>)}</tbody></table>}</div>
    {open && <Review key={open} id={open} onDone={() => {
      setOpen(null);
      for (const key of [["pending"], ["retro"], ["forecast", open], ["company-forecasts"], ["feed"]]) {
        qc.invalidateQueries({ queryKey: key });
      }
    }} />}
    <div className="card filters row">
      {companies.error && <Failure error={companies.error} retry={() => companies.refetch()} />}
      <label className="field">Компания<select value={company ?? ""} onChange={(e) => setSelection(e.target.value)}>
        {companies.data?.items.map((c: any) => <option key={c.company_id} value={c.company_id}>{c.company_name}</option>)}
      </select></label>
      <label className="field">Показатель<select value={metric} onChange={(e) => setMetric(e.target.value)}>
        {Object.entries(metrics).map(([key, value]) => <option key={key} value={key}>{value}</option>)}
      </select></label>
    </div>
    {vol.isLoading ? <Skeleton /> : vol.error ? <Failure error={vol.error} retry={() => vol.refetch()} /> :
      vol.data && <div className="grid g4"><Kpi l="Волатильность" v={vol.data.volatility == null ? "н/д" : `${ru(vol.data.volatility * 100, 1)}%`} n="СКО годового изменения" />
        <Kpi l="Категория риска" v={<Risk v={vol.data.category} />} /></div>}
    <div className="card table-scroll"><h2>Версии моделей</h2>
      {models.isLoading ? <Skeleton /> : models.error ? <Failure error={models.error} retry={() => models.refetch()} /> :
        !versions.length ? <Empty text="Версий для этого показателя пока нет" /> :
        <table><thead><tr><th>Алгоритм</th><th>Версия</th><th>MAE</th><th>RMSE</th><th>MAPE</th><th>Статус</th></tr></thead><tbody>
          {versions.map((m: any) => <tr key={`${m.model_id}-${m.version_no}`}><td>{m.algorithm}</td><td>{m.version_no}</td><td>{money(m.mae)}</td>
            <td>{money(m.rmse)}</td><td>{m.mape == null ? "н/п" : `${ru(m.mape, 1)}%`}</td><td>{m.is_active ? "Активна" : m.reject_reason ?? "Архивная"}</td></tr>)}
        </tbody></table>}
    </div>
    <div className="card"><h2>Ретроспективная точность</h2>
      {retro.isLoading ? <Skeleton /> : retro.error ? <Failure error={retro.error} retry={() => retro.refetch()} /> :
        !retro.data?.length ? <Empty text="Пока нет фактических значений за период одобренного прогноза" /> :
        <ResponsiveContainer height={280}><LineChart data={retro.data}><CartesianGrid stroke="var(--border)" />
          <XAxis dataKey="date" height={42} tick={{ fontSize: 11 }} label={{ value: "Дата", position: "insideBottom", fontSize: 11 }} />
          <YAxis width={100} tickFormatter={money} tick={{ fontSize: 11 }}
            label={{ value: "Значение, ₽", angle: -90, position: "insideLeft", fontSize: 11 }} />
          <Tooltip formatter={(v: number) => money(v)} /><Legend />
          <Line dataKey="fact" name="Факт" stroke="var(--primary)" /><Line dataKey="forecast" name="Прогноз" stroke="var(--fc)" strokeDasharray="6 4" />
        </LineChart></ResponsiveContainer>}
    </div>
  </>);
}
