import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { FINANCIAL_LABELS, money } from "../fmt";
import { useDataMode, useMetrics } from "../data";
import { Empty, Failure, Icon, Kpi, PageHeading, PeriodFields, Risk, Skeleton } from "../ui";
import { FavoriteButton } from "./Favorites";

type Company = {
  company_id: number;
  company_name: string;
  ticker: string | null;
  inn: string;
  industry: string;
  revenue: number | null;
  net_profit: number | null;
  risk: string;
  period_end?: string;
  updated_at?: string;
  market_instrument?: { ticker: string; isin: string; board: string; issuer_name: string };
};
type HistoryPoint = { date: string; value: number; ingested_at?: string };
type ForecastEntry = {
  forecast_id: number;
  metric_code: string;
  algorithm: string;
  status: "approved" | "rejected" | "pending_review";
  base_date: string;
};
const STATUS: Record<ForecastEntry["status"], { label: string; tone: string }> = {
  approved: { label: "Одобрен", tone: "b-pos" },
  rejected: { label: "Отклонён", tone: "b-neg" },
  pending_review: { label: "На проверке", tone: "b-warn" },
};

export default function Companies() {
  const live = useDataMode() === "live";
  const [sp, setSp] = useSearchParams();
  const q = sp.get("q") ?? "", industry = sp.get("industry") ?? "", page = Number(sp.get("page") ?? 1);
  const [text, setText] = useState(q);
  useEffect(() => { setText(q); }, [q]);
  useEffect(() => {
    if (text === q) return;
    const timer = setTimeout(() => setSp((previous) => {
      const next = new URLSearchParams(previous);
      next.set("q", text);
      next.set("page", "1");
      return next;
    }, { replace: true }), 300);
    return () => clearTimeout(timer);
  }, [text, q, setSp]);
  const inds = useQuery({ queryKey: ["industries"], queryFn: () => api<string[]>("/industries"), staleTime: 24 * 3600_000 });
  const list = useQuery({
    queryKey: ["companies", q, industry, page],
    queryFn: () => api<{ items: Company[]; total: number }>(`/companies?${new URLSearchParams({ q, industry, page: String(page), size: "10" })}`),
  });
  function apply(key: "industry" | "page", value: string) {
    const next = new URLSearchParams(sp);
    next.set(key, value);
    if (key === "industry") { next.set("page", "1"); next.set("q", text); }
    setSp(next);
  }
  return <>
    <PageHeading title="Поиск компаний" description="Найдите компанию по названию, тикеру или ИНН" />
    <div className="card filters row">
      <label className="field field-grow">Название, тикер или ИНН
        <span className="search-input"><Icon name="search" size={16} />
          <input value={text} placeholder="Например, Сбербанк" onChange={(e) => setText(e.target.value)} />
        </span>
      </label>
      <label className="field">Отрасль
        <select value={industry} onChange={(e) => apply("industry", e.target.value)}>
          <option value="">Все отрасли</option>{inds.data?.map((i) => <option key={i}>{i}</option>)}
        </select>
      </label>
    </div>
    {list.isLoading ? <Skeleton /> : list.error ? <Failure error={list.error} retry={() => list.refetch()} /> :
      !list.data?.items.length ? <Empty text="По вашему запросу ничего не найдено" /> :
      <div className="card table-scroll">
        <table className="catalog-table"><thead><tr><th>Компания</th><th>ИНН</th><th>Отрасль</th><th>{live ? "Последняя годовая выручка" : "Выручка за 12 мес."}</th><th>Чистая прибыль</th><th>Риск</th><th /></tr></thead>
          <tbody>{list.data.items.map((c) => <tr key={c.company_id}>
            <td><span className="company-name"><strong>{c.company_name}</strong>{c.ticker && <small>{c.ticker}</small>}</span></td>
            <td>{c.inn}</td><td>{c.industry}</td><td>{money(c.revenue)}</td><td>{money(c.net_profit)}</td><td><Risk v={c.risk} /></td>
            <td className="action-cell"><Link className="btn compact" to={`/companies/${c.company_id}`}>Открыть<Icon name="arrow" size={15} /></Link></td>
          </tr>)}</tbody>
        </table>
        <div className="table-footer">
          <span className="muted">Всего компаний: {list.data.total}</span>
          {list.data.total > 10 && <div className="pagination">
            <button className="compact" disabled={page <= 1} onClick={() => apply("page", String(page - 1))}><Icon name="left" size={15} />Назад</button>
            <span className="muted">Стр. {page} из {Math.ceil(list.data.total / 10)}</span>
            <button className="compact" disabled={page * 10 >= list.data.total} onClick={() => apply("page", String(page + 1))}>Далее<Icon name="arrow" size={15} /></button>
          </div>}
        </div>
      </div>}
  </>;
}

export function CompanyCard({ can }: { can: (p: string) => boolean }) {
  const live = useDataMode() === "live";
  const metrics = useMetrics();
  const { id } = useParams();
  const [metric, setMetric] = useState("revenue");
  const [from, setFrom] = useState(""), [to, setTo] = useState("");
  const invalidPeriod = Boolean(from && to && from > to);
  const params = new URLSearchParams({ metric });
  if (from) params.set("from", from);
  if (to) params.set("to", to);
  const c = useQuery({ queryKey: ["company", id], queryFn: () => api<Company>(`/companies/${id}`) });
  const s = useQuery({ queryKey: ["series", id, params.toString()], enabled: !invalidPeriod,
    queryFn: () => api<HistoryPoint[]>(`/companies/${id}/series?${params}`) });
  const history = useQuery({ queryKey: ["company-forecasts", id], queryFn: () => api<ForecastEntry[]>(`/forecasts?company_id=${id}`), staleTime: 0 });
  if (c.isLoading) return <Skeleton />;
  if (c.error) return <Failure error={c.error} retry={() => c.refetch()} />;
  const d = c.data!;
  return <>
    <PageHeading title={d.company_name}
      description={<><span>{[d.ticker, `ИНН ${d.inn}`, d.industry].filter(Boolean).join(" · ")}</span><Risk v={d.risk} /></>}
      actions={<Link className="btn" to="/companies"><Icon name="left" size={16} />К каталогу</Link>} />
    <div className="grid g4">
      <Kpi l="ИНН" v={d.inn} /><Kpi l="Отрасль" v={d.industry} />
      <Kpi l={live ? "Последняя годовая выручка" : "Выручка за 12 месяцев"} v={money(d.revenue)} /><Kpi l={live ? "Последняя годовая чистая прибыль" : "Чистая прибыль за 12 месяцев"} v={money(d.net_profit)} />
    </div>
    <div className="grid company-grid">
      <section className="card chart-panel">
        <h2>История показателя</h2>
        {live && <p className="muted">RFSD · годовая отчётность РСБУ{s.data?.length ? ` · по ${s.data.at(-1)?.date}` : ""}
          {s.data?.at(-1)?.ingested_at ? ` · загружено ${new Date(s.data.at(-1)!.ingested_at!).toLocaleString("ru-RU")}` : ""}</p>}
        <div className="row"><label className="field">Показатель
          <select value={metric} onChange={(e) => setMetric(e.target.value)}>
            {Object.entries(metrics).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label><PeriodFields from={from} to={to} setFrom={setFrom} setTo={setTo} /></div>
        {invalidPeriod ? <p className="err" role="alert">Начало периода должно быть раньше окончания.</p> :
          s.isLoading ? <Skeleton /> : s.error ? <Failure error={s.error} retry={() => s.refetch()} /> :
          !s.data?.length ? <Empty text="Нет наблюдений за выбранный период" /> :
          <><ResponsiveContainer height={300}><LineChart data={s.data}><CartesianGrid vertical={false} stroke="var(--border)" />
            <XAxis dataKey="date" height={42} tickFormatter={(date) => date.slice(0, 7)} tick={{ fontSize: 11 }}
              label={{ value: "Дата", position: "insideBottom", fontSize: 11 }} />
            <YAxis domain={["auto", "auto"]} tickFormatter={(v) => money(v)} width={100} tick={{ fontSize: 11 }}
              label={{ value: "Значение, ₽", angle: -90, position: "insideLeft", fontSize: 11 }} />
            <Tooltip formatter={(v: number) => money(v)} /><Line dataKey="value" stroke="var(--primary)" strokeWidth={2} dot={false}
              isAnimationActive={false} name={FINANCIAL_LABELS[metric]} />
          </LineChart></ResponsiveContainer><details><summary>Таблица значений</summary><table>
            <thead><tr><th>Дата</th><th>Значение, ₽</th></tr></thead><tbody>
              {s.data.map((p) => <tr key={p.date}><td>{p.date}</td><td>{money(p.value)}</td></tr>)}
            </tbody></table></details></>}
      </section>
      <section className="card"><h2>Информация о компании</h2>
        <dl className="company-meta"><dt>Тикер</dt><dd>{live ? (d.market_instrument?.ticker ?? "Не подтверждён") : d.ticker || "—"}</dd>
          {live && d.market_instrument && <><dt>Источник тикера</dt><dd>MOEX · {d.market_instrument.board}</dd></>}
          <dt>Отрасль</dt><dd>{d.industry}</dd>
          <dt>Риск</dt><dd><Risk v={d.risk} /></dd></dl>
        <div className="company-actions">
          {can("favorites.manage") && <FavoriteButton companyId={d.company_id} />}
          {can("forecasts.create") && <Link className="btn primary" to={`/forecast?company=${id}&metric=${metric}`}>
            <Icon name="trend" size={16} />Построить прогноз</Link>}
          {can("compare.run") && <Link className="btn" to={`/compare?company=${id}`}><Icon name="compare" size={16} />К сравнению</Link>}
        </div>
      </section>
    </div>
    <section className="card table-scroll"><h2>История прогнозов</h2>
      {history.isLoading ? <Skeleton /> : history.error ? <Failure error={history.error} retry={() => history.refetch()} /> :
        !history.data?.length ? <Empty text="Доступных прогнозов пока нет" /> :
        <table><thead><tr><th>Показатель</th><th>Модель</th><th>Базовая дата</th><th>Статус</th><th /></tr></thead>
          <tbody>{history.data.map((f) => <tr key={f.forecast_id}>
            <td><strong>{FINANCIAL_LABELS[f.metric_code]}</strong></td><td>{f.algorithm}</td><td>{f.base_date}</td>
            <td><span className={`badge ${STATUS[f.status].tone}`}>{STATUS[f.status].label}</span></td>
            <td className="action-cell"><Link className="btn compact" to={`/forecasts/${f.forecast_id}`}>Открыть прогноз<Icon name="arrow" size={15} /></Link></td>
          </tr>)}</tbody>
        </table>}
    </section>
  </>;
}
