import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Me } from "../App";
import { api } from "../api";
import { FINANCIAL_LABELS, money, ru } from "../fmt";
import { useDataMode, useMetrics } from "../data";
import { Empty, Failure, Icon, IconName, Kpi, PageHeading, Risk, Skeleton } from "../ui";

type ListedCompany = {
  company_id: number;
  company_name: string;
  ticker: string | null;
  industry: string;
  revenue: number | null;
  net_profit: number | null;
  risk: string;
};
type MarketValue = { metric_code: string; entity_key: string; source_code: string; name_ru: string;
  unit: string; date: string; value: number };

export default function Overview({ me }: { me: Me }) {
  const live = useDataMode() === "live";
  const metrics = useMetrics();
  const market = useQuery({ queryKey: ["market-snapshot"], enabled: live,
    queryFn: () => api<MarketValue[]>("/analytics/market-snapshot") });
  const [metric, setMetric] = useState("revenue");
  const cs = useQuery({
    queryKey: ["companies", "overview"],
    queryFn: () => api<{ items: ListedCompany[]; total: number }>("/companies?size=6"),
  });
  const first = cs.data?.items.find((c) => c.ticker) ?? cs.data?.items[0];
  const series = useQuery({
    queryKey: ["series", first?.company_id, metric], enabled: !!first,
    queryFn: () => api(`/companies/${first?.company_id}/series?metric=${metric}`),
  });
  const industries = useQuery({ queryKey: ["industries"], queryFn: () => api<string[]>("/industries"), staleTime: 24 * 3600_000 });
  const models = useQuery({ queryKey: ["models"], enabled: me.permissions.includes("models.view"), queryFn: () => api("/models") });
  const active = (models.data ?? []).filter((m: { is_active: boolean }) => m.is_active);
  const mapes = active.map((m: { mape: number | null }) => m.mape).filter((x: number | null) => x != null);
  const actions: [string, string, IconName, boolean][] = [
    ["/companies", "Поиск компаний", "search", true],
    ["/forecast", "Построить прогноз", "trend", me.permissions.includes("forecasts.create")],
    ["/compare", "Сравнить компании", "compare", me.permissions.includes("compare.run")],
    ["/risks", "Аналитика рисков", "shield", me.permissions.includes("forecasts.review")],
  ];
  return <>
    <PageHeading title="Обзор" description="Каталог, финансовые показатели и прогнозы"
      actions={<Link className="btn primary" to="/companies"><Icon name="search" />Найти компанию</Link>} />
    {cs.isLoading ? <Skeleton /> : cs.error ? <Failure error={cs.error} retry={() => cs.refetch()} /> : <>
      <div className="grid g4">
        <Kpi l="Компаний в каталоге" v={cs.data?.total ?? "—"} />
        {industries.data && <Kpi l="Отраслей в каталоге" v={industries.data.length} />}
        <Kpi l="Финансовых показателей" v={Object.keys(metrics).length} />
        {models.data && <Kpi l="Активных моделей" v={active.length}
          n={mapes.length ? `Средняя MAPE: ${ru(mapes.reduce((a: number, b: number) => a + b, 0) / mapes.length, 1)}%` : undefined} />}
      </div>
      <div className="grid dashboard-grid">
        <section className="card chart-panel">
          <div className="card-header"><h2>Динамика показателей</h2>
            <select aria-label="Показатель" value={metric} onChange={(e) => setMetric(e.target.value)}>
              {Object.entries(metrics).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          {first && <p className="muted">{first.company_name} · {live ? "₽ за год · RFSD" : "₽ в месяц"}</p>}
          {series.isLoading ? <Skeleton /> : series.error ? <Failure error={series.error} retry={() => series.refetch()} /> :
            !series.data?.length ? <Empty text="Пока нет наблюдений" /> :
            <ResponsiveContainer height={238}><LineChart data={series.data.slice(-24)}>
              <CartesianGrid vertical={false} stroke="var(--border)" />
              <XAxis dataKey="date" height={42} tickFormatter={(d) => d.slice(0, 7)} tick={{ fontSize: 11 }}
                label={{ value: "Дата", position: "insideBottom", fontSize: 11 }} />
              <YAxis domain={["auto", "auto"]} tickFormatter={(v) => money(v)} width={100} tick={{ fontSize: 11 }}
                label={{ value: "Значение, ₽", angle: -90, position: "insideLeft", fontSize: 11 }} />
              <Tooltip formatter={(v: number) => money(v)} />
              <Line type="linear" dataKey="value" stroke="var(--primary)" dot={false} strokeWidth={2}
                isAnimationActive={false} name={FINANCIAL_LABELS[metric]} />
            </LineChart></ResponsiveContainer>}
        </section>
        <section className="card"><h2>Быстрый доступ</h2>
          <div className="quick-actions">{actions.filter((item) => item[3]).map(([to, label, name]) =>
            <Link className="btn" key={to} to={to}><span className="action-icon"><Icon name={name} /></span>
              <span>{label}</span><Icon name="arrow" size={16} />
            </Link>)}</div>
        </section>
      </div>
      {live && <section className="card table-scroll"><h2>Макроэкономика и биржевые индексы</h2>
        {market.isLoading ? <Skeleton /> : market.error ? <Failure error={market.error} retry={() => market.refetch()} /> :
          !market.data?.length ? <Empty text="Внешние наблюдения ещё не загружены" /> :
          <table><thead><tr><th>Показатель</th><th>Значение</th><th>Дата</th><th>Источник</th></tr></thead>
            <tbody>{market.data.map(row => <tr key={row.metric_code + row.entity_key}>
              <td>{row.source_code === "moex_api" ? row.entity_key : row.name_ru}</td>
              <td>{ru(row.value)} {row.unit}</td><td>{row.date}</td>
              <td>{row.source_code === "moex_api" ? "MOEX" : "Банк России"}</td>
            </tr>)}</tbody></table>}
      </section>}
      <section className="card table-scroll">
        <div className="card-header"><h2>Компании для изучения</h2>
          <Link className="btn compact" to="/companies">Все компании<Icon name="arrow" size={15} /></Link>
        </div>
        <table><thead><tr><th>Компания</th><th>Отрасль</th><th>Выручка</th><th>Чистая прибыль</th><th>Риск</th><th /></tr></thead>
          <tbody>{cs.data?.items.map((c) => <tr key={c.company_id}>
            <td><span className="company-name"><strong>{c.company_name}</strong>{c.ticker && <small>{c.ticker}</small>}</span></td>
            <td>{c.industry}</td><td>{money(c.revenue)}</td><td>{money(c.net_profit)}</td><td><Risk v={c.risk} /></td>
            <td className="action-cell"><Link className="btn compact" to={`/companies/${c.company_id}`}>Открыть<Icon name="arrow" size={15} /></Link></td>
          </tr>)}</tbody>
        </table>
      </section>
    </>}
  </>;
}
