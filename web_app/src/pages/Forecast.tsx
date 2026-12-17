import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { Area, CartesianGrid, ComposedChart, ErrorBar, Legend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import * as XLSX from "xlsx";
import { ApiError, api, wait } from "../api";
import { DISCLAIMER, HORIZONS, FINANCIAL_LABELS, money, ru } from "../fmt";
import { useDataMode, useMetrics } from "../data";
import { rememberForecast } from "../offline";
import { Delta, Failure, Icon, Kpi, PageHeading, Skeleton } from "../ui";

export function ForecastChart({ f }: { f: any }) {
  const hist = f.history.slice(-36).map((h: any) => ({ date: h.date, fact: h.value }));
  const last = f.history[f.history.length - 1];
  const annual = f.step_unit === "year";
  const fc = f.points.map((p: any, index: number) => ({ date: p.date, forecast: p.value,
    band: p.lower == null ? undefined : [p.lower, p.upper], error: p.lower == null ? undefined : [p.value - p.lower, p.upper - p.value], bridge: index === 0 ? p.value : undefined }));
  const data = last ? [...hist.slice(0, -1), { ...hist[hist.length - 1], bridge: last.value,
    band: annual ? undefined : [last.value, last.value] }, ...fc] : fc;
  return <ResponsiveContainer height={340}><ComposedChart data={data}><CartesianGrid stroke="var(--border)" />
    <XAxis dataKey="date" tickFormatter={annual ? (day: string) => day.slice(0, 4) : undefined} tick={{ fontSize: 11 }} label={{ value: "Дата", position: "insideBottomRight", offset: -4, fontSize: 11 }} />
    <YAxis domain={["auto", "auto"]} tickFormatter={(v) => money(v)} width={90} tick={{ fontSize: 11 }} label={{ value: (f.step_unit === "year" ? "₽ за год" : "₽ в месяц"), angle: -90, position: "insideLeft", fontSize: 11 }} />
    <Tooltip formatter={(v: any) => Array.isArray(v) ? `${money(v[0])} – ${money(v[1])}` : money(v)} /><Legend />
    {!annual && <Area isAnimationActive={false} dataKey="band" name={`Интервал прогнозирования (${f.interval_level}%)`} fill="var(--fc)" fillOpacity={0.15} stroke="none" />}
    <Line isAnimationActive={false} dataKey="fact" name="Факт" stroke="var(--primary)" dot={false} strokeWidth={2} />
    <Line isAnimationActive={false} dataKey="bridge" legendType="none" tooltipType="none" stroke="var(--fc)" strokeDasharray="6 4" dot={false} />
    <Line isAnimationActive={false} dataKey="forecast" name="Прогноз" stroke="var(--fc)" strokeDasharray="6 4" dot={{ r: 4, fill: "var(--surface)" }} strokeWidth={2}>
      {annual && <ErrorBar dataKey="error" width={6} stroke="var(--fc)" />}
    </Line>
    {last && <ReferenceLine x={last.date} stroke="var(--muted)" label={{ value: "Последний факт", fontSize: 11, fill: "var(--muted)" }} />}
  </ComposedChart></ResponsiveContainer>;
}

export function ForecastResult({ f, canExport = true }: { f: any; canExport?: boolean }) {
  const status = f.status === "approved" ? "Одобрен" : f.status === "rejected" ? "Отклонён" : "Ожидает решения риск-менеджера";
  const statusClass = f.status === "approved" ? "b-pos" : f.status === "rejected" ? "b-neg" : "b-warn";
  const filename = `FFS_${f.ticker ?? f.inn}_${f.metric_code}_${f.created_at.slice(0, 10)}`;
  const interval = f.algorithm === "ARIMA" ? (f.step_unit === "year" ? "интервал модели ARIMA" : "интервал модели SARIMA") : "эмпирические квантили на калибровочном периоде";
  const annual = f.step_unit === "year";
  const calculationYear = new Date(f.created_at).toLocaleString("ru-RU", { year: "numeric", timeZone: "Europe/Moscow" });
  const annualRows = annual ? f.points.map((point: { date: string; value: number; lower: number | null; upper: number | null }, index: number) => {
    const year = point.date.slice(0, 4);
    const quality = f.horizon_scores?.[index + 1] ?? (index === 0 ? { mape: f.mape, n_test: f.n_test } : undefined);
    return { ...point, year, name: year === calculationYear ? "Оценка итога года" : "Прогноз", quality };
  }) : [];
  const horizonLabel = annual ? annualRows.map((point: { year: string }) => point.year).join(", ") : HORIZONS[f.horizon];
  function exportXlsx() {
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([["Компания", f.company_name], ["Показатель", FINANCIAL_LABELS[f.metric_code]], ["Модель", f.algorithm],
      ["Версия", f.version_no], ["Горизонт", horizonLabel], ["Базовая дата", f.base_date], ["Статус проверки", status],
      ["Данные", f.is_demo ? "Синтетические данные" : "Годовая отчётность РСБУ (RFSD)"], ["Уровень интервала, %", f.interval_level], ["Метод интервала", interval], [DISCLAIMER]]), "Параметры");
    XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([["MAE, ₽", f.mae], ["RMSE, ₽", f.rmse], ["MAPE, %", f.mape], ["Размер тестовой выборки", f.n_test],
      ...annualRows.map((point: { year: string; quality?: { mape: number | null; n_test: number } }, index: number) =>
        [`MAPE · ${point.year} · шаг ${index + 1}`, point.quality?.mape ?? null, point.quality?.n_test ?? null])]), "Метрики");
    XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([["Дата", "Значение, ₽"],
      ...f.history.map(({ date, value }: { date: string; value: number }) => [date, value])]), "История");
    XLSX.utils.book_append_sheet(wb, XLSX.utils.json_to_sheet(f.points), "Прогноз");
    XLSX.writeFile(wb, `${filename}.xlsx`);
  }
  return (<article className="forecast-print">
    <h1 className="print-only">Отчёт о финансовом прогнозе</h1>
    <div className="card">
      <div className="card-header"><h2>{f.company_name} · {FINANCIAL_LABELS[f.metric_code]} · {horizonLabel}</h2>
        <span className={`badge ${statusClass}`}>{status}</span>
      </div>
      {f.status === "pending_review" && <p className="muted">Расчёт готов. Инвесторы увидят прогноз после одобрения.</p>}
      {annual && <p>Последний годовой факт — {f.base_date.slice(0, 4)}.</p>}
      {f.served_from_cache && <p className="notice" role="status">Сохранённый прогноз от {new Date(f.created_at).toLocaleString("ru-RU")}{f.stale_reason ? `. ${f.stale_reason}` : ""}</p>}
      <p className="muted">{annual ? "Изменение первого прогнозного года к последнему факту" : "Изменение к сопоставимому периоду"} <Delta v={f.delta_pct} /></p>
      <p className="print-only">Дата расчёта: {new Date(f.created_at).toLocaleString("ru-RU")} · данные по {f.base_date}</p>
      <p className={f.is_demo ? "print-only" : "muted"}>Источник {f.is_demo ? "синтетические данные" : "RFSD · годовая отчётность РСБУ"}</p>
      <ForecastChart f={f} />
      <p className="muted">Метод расчёта интервала {f.interval_level}% · {interval}.</p>
      {annual && <div className="table-scroll"><table>
        <thead><tr><th>Год</th><th>Период</th><th>Значение</th><th>Интервал {f.interval_level}%</th><th>MAPE на истории</th></tr></thead>
        <tbody>{annualRows.map((point: { year: string; name: string; value: number; lower: number | null; upper: number | null;
          quality?: { mape: number | null; n_test: number } }) => <tr key={point.year}>
          <td>{point.year}</td><td>{point.name}</td><td>{money(point.value)}</td>
          <td>{point.lower == null || point.upper == null ? "—" : `${money(point.lower)} – ${money(point.upper)}`}</td>
          <td>{point.quality?.mape == null ? "Недостаточно проверок" : `${ru(point.quality.mape, 1)}% · ${point.quality.n_test} проверок`}</td>
        </tr>)}</tbody></table></div>}

    </div>
    <div className="grid g4"><Kpi l="Модель" v={f.algorithm} n={`версия ${f.version_no}`} /><Kpi l="MAE" v={money(f.mae)} n="средняя абсолютная ошибка" />
      <Kpi l="RMSE" v={money(f.rmse)} n="среднеквадратичная ошибка" /><Kpi l="MAPE" v={f.mape == null ? "н/п" : `${ru(f.mape, 1)}%`} n={f.mape == null ? "мало наблюдений" : "средняя процентная ошибка"} /></div>
    <p className="muted">Метрики получены на исторической тестовой выборке ({annual ? "показатели модели за один шаг, более длинные горизонты — в таблице" : "скользящий прогноз на 12 мес."}, {f.n_test} точек) и не являются ошибкой данного прогноза.</p>
    <div className="card"><h2>Рекомендация: {f.recommendation.label}</h2><ul>{f.recommendation.rationale.map((r: string) => <li key={r}>{r}</li>)}</ul><p className="muted">{DISCLAIMER}</p></div>
    {!annual && <div className="print-only"><h2>Прогнозные значения, ₽</h2><table>
      <thead><tr><th>Дата</th><th>Прогноз</th><th>Нижняя граница</th><th>Верхняя граница</th></tr></thead>
      <tbody>{f.points.map((p: { date: string; value: number; lower: number; upper: number }) =>
        <tr key={p.date}><td>{p.date}</td><td>{money(p.value)}</td><td>{money(p.lower)}</td><td>{money(p.upper)}</td></tr>)}</tbody>
    </table></div>}
    {canExport && <div className="row no-print">
      <button onClick={() => window.print()}><Icon name="download" size={16} />Экспорт PDF</button>
      <button onClick={exportXlsx}><Icon name="download" size={16} />Экспорт Excel</button>
    </div>}
  </article>);
}

export function ForecastDetail({ canExport, offlineEmail }: { canExport: boolean; offlineEmail?: string }) {
  const { id } = useParams();
  const forecast = useQuery({ queryKey: ["forecast", Number(id)], queryFn: () => api(`/forecasts/${id}`),
    staleTime: 15 * 60_000, gcTime: 15 * 60_000 });
  useEffect(() => {
    if (offlineEmail && forecast.isSuccess) rememberForecast(offlineEmail, forecast.data);
  }, [offlineEmail, forecast.isSuccess, forecast.data]);
  if (forecast.isLoading) return <Skeleton />;
  if (forecast.error) return <Failure error={forecast.error} retry={() => forecast.refetch()} />;
  return <ForecastResult f={forecast.data} canExport={canExport} />;
}

export default function Forecast() {
  const live = useDataMode() === "live";
  const allMetrics = useMetrics();
  const [sp] = useSearchParams();
  const [requestedCompany, setCompany] = useState(sp.get("company") ?? "1"), [requestedMetric, setMetric] = useState(sp.get("metric") ?? "revenue"), [h, setH] = useState("quarter"), [annualScope, setAnnualScope] = useState("2"), [requestedAlgorithm, setAlg] = useState("");
  const cs = useQuery({ queryKey: ["companies", "all"], queryFn: () => api("/companies?size=100") });
  const companies: { company_id: number; company_name: string; forecast_options?: Record<string, string[]> }[] = cs.data?.items ?? [];
  const selected = companies.find(item => String(item.company_id) === requestedCompany) ?? companies[0];
  const company = selected ? String(selected.company_id) : "";
  const options = selected?.forecast_options ?? {};
  const metrics = live ? Object.fromEntries(Object.keys(options).map(key => [key, FINANCIAL_LABELS[key] ?? key])) : allMetrics;
  const metric = requestedMetric in metrics ? requestedMetric : "revenue" in metrics ? "revenue" : Object.keys(metrics)[0] ?? "";
  const algorithms = live ? options[metric] ?? [] : ["XGBoost", "ARIMA"];
  const alg = algorithms.includes(requestedAlgorithm) ? requestedAlgorithm : "";
  const run = useMutation({
    mutationFn: async () => {
      const { job_id } = await api<{ job_id: string }>("/forecast-jobs", { method: "POST",
        json: { company_id: Number(company), metric_code: metric, horizon_unit: live ? "year" : h, steps: live ? Number(annualScope) : 1, algorithm: alg || null } });
      const deadline = Date.now() + 115_000;
      while (Date.now() < deadline) {
        const job = await api<{ status: string; result?: unknown; error_message?: string }>(`/forecast-jobs/${job_id}`);
        if (job.status === "done") return job.result;
        if (job.status === "failed") throw new ApiError(422, "CALCULATION_FAILED", job.error_message ?? "Не удалось рассчитать прогноз");
        await wait(1000);
      }
      throw new ApiError(408, "CALCULATION_TIMEOUT", "Время ожидания прогноза истекло");
    },
  });
  return (<>
    <PageHeading title="Прогнозирование" description="Риск-менеджер проверяет прогноз перед публикацией" />
    <div className="card filters row">
      <div className="field"><label htmlFor="c">Компания</label><select id="c" value={company} disabled={run.isPending} onChange={(e) => { setCompany(e.target.value); setAlg(""); run.reset(); }}>{companies.map((c) => <option key={c.company_id} value={c.company_id}>{c.company_name}</option>)}</select></div>
      <div className="field"><label htmlFor="m">Показатель</label><select id="m" value={metric} disabled={run.isPending} onChange={(e) => { setMetric(e.target.value); setAlg(""); run.reset(); }}>{Object.entries(metrics).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
      <div className="field"><label htmlFor="h">Горизонт</label>
        {live ? <select id="h" value={annualScope} disabled={run.isPending} onChange={(e) => { setAnnualScope(e.target.value); run.reset(); }}>
          <option value="2">Два следующих календарных года</option><option value="1">Год после последнего отчёта</option>
        </select> : <select id="h" value={h} disabled={run.isPending} onChange={(e) => { setH(e.target.value); run.reset(); }}>
          {Object.entries(HORIZONS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>}
      </div>
      <div className="field"><label htmlFor="a">Алгоритм</label><select id="a" value={alg} disabled={run.isPending} onChange={(e) => { setAlg(e.target.value); run.reset(); }}><option value="">Авто (лучшая MAPE)</option>{algorithms.map(name => <option key={name}>{name}</option>)}</select></div>
      <button className="primary" disabled={run.isPending || !company || !metric} onClick={() => run.mutate()}><Icon name="trend" size={16} />Построить прогноз</button>
    </div>
    {cs.error && <Failure error={cs.error} retry={() => cs.refetch()} />}
    {cs.isSuccess && !companies.length && <p className="muted">Пока нет компаний с доступным прогнозом.</p>}
    {run.isPending && <><p role="status">Загрузка данных → расчёт → сохранение…</p><Skeleton /></>}
    {run.error && <Failure error={run.error} retry={() => run.mutate()} />}
    {run.data && <ForecastResult f={run.data} />}
  </>);
}
