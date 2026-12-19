import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { DISCLAIMER, FINANCIAL_LABELS, money, ru } from "../fmt";
import { Empty, Failure, Icon, PageHeading, Skeleton } from "../ui";
import { FavoriteButton } from "./Favorites";

type Published = {
  forecast_id: number;
  company_id: number;
  company_name: string;
  ticker: string | null;
  industry: string;
  metric_code: string;
  mape: number | null;
  forecast_year: number;
};

export default function Feed() {
  const [search, setSearch] = useState("");
  const feed = useQuery({ queryKey: ["feed"], queryFn: () => api<Published[]>("/feed"), staleTime: 0 });
  const term = search.trim().toLocaleLowerCase("ru");
  const entries = feed.data?.filter((f) =>
    `${f.company_name} ${f.ticker ?? ""} ${f.industry} ${FINANCIAL_LABELS[f.metric_code] ?? f.metric_code}`.toLocaleLowerCase("ru").includes(term)) ?? [];
  return <>
    <PageHeading title="Лента прогнозов" description="Одобренные годовые прогнозы по финансовым показателям" />
    <div className="card filters row">
      <label className="field field-grow">Поиск по ленте<span className="search-input"><Icon name="search" size={16} />
        <input value={search} onChange={(e) => setSearch(e.target.value)} /></span></label>
    </div>
    {feed.isLoading ? <Skeleton /> : feed.error ? <Failure error={feed.error} retry={() => feed.refetch()} /> :
      !entries.length ? <Empty text={!feed.data?.length ? "Прогнозы появятся после одобрения риск-менеджером." : "Подходящих прогнозов нет."} /> :
      <div className="grid g2">{entries.map((f) => {
        return <article className="card" key={f.forecast_id}>
          <div className="card-header"><h2>{f.company_name}</h2>
            <Link className="btn compact" to={`/companies/${f.company_id}`}>Компания<Icon name="arrow" size={15} /></Link>
          </div>
          <p className="muted">{f.ticker ? `${f.ticker} · ` : ""}{f.industry}</p>
          <p>{FINANCIAL_LABELS[f.metric_code] ?? f.metric_code} · годовой прогноз <strong>{money(f.forecast_year)}</strong></p>
          {f.mape != null && <p className="muted">MAPE на исторической выборке {ru(f.mape, 1)}%</p>}
          <div className="row"><Link className="btn primary" to={`/forecasts/${f.forecast_id}`}>Открыть прогноз<Icon name="arrow" size={15} /></Link>
            <FavoriteButton companyId={f.company_id} />
          </div>
        </article>;
      })}</div>}
    <p className="muted">{DISCLAIMER}</p>
  </>;
}
