import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Empty, Failure, Icon, PageHeading, Skeleton } from "../ui";

type FavoriteCompany = { company_id: number; company_name: string; ticker: string | null; industry: string };

export function useFavorites(enabled = true) {
  return useQuery({ queryKey: ["favorites"], queryFn: () => api<number[]>("/me/favorites"), enabled });
}

export function FavoriteButton({ companyId }: { companyId: number }) {
  const qc = useQueryClient();
  const favorites = useFavorites();
  const saved = favorites.data?.includes(companyId) ?? false;
  const change = useMutation({
    mutationFn: () => api(`/me/favorites/${companyId}`, { method: saved ? "DELETE" : "PUT" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["favorites"] }),
  });
  return <>
    <button className={saved ? "selected" : undefined} aria-pressed={saved} disabled={!favorites.data || change.isPending}
      onClick={() => change.mutate()}><Icon name="star" size={16} />{saved ? "Убрать из избранного" : "В избранное"}</button>
    {change.error && <Failure error={change.error} />}
  </>;
}

export default function Favorites() {
  const favorites = useFavorites();
  const ids = favorites.data ?? [];
  const companies = useQuery({
    queryKey: ["favorite-companies", ids],
    queryFn: () => Promise.all(ids.map(id => api<FavoriteCompany>(`/companies/${id}`))),
    enabled: ids.length > 0,
  });
  return <>
    <PageHeading title="Избранное" />
    {favorites.isLoading || companies.isLoading ? <Skeleton /> :
      favorites.error ? <Failure error={favorites.error} retry={() => favorites.refetch()} /> :
      companies.error ? <Failure error={companies.error} retry={() => companies.refetch()} /> :
      !ids.length ? <Empty text="Добавьте компанию из каталога или ленты прогнозов" /> :
      <div className="grid g2">{companies.data?.map(company => <article className="card" key={company.company_id}>
        <h2>{company.company_name}</h2><p className="muted">{[company.ticker, company.industry].filter(Boolean).join(" · ")}</p>
        <div className="row">
          <Link className="btn primary" to={`/companies/${company.company_id}`}>Компания<Icon name="arrow" size={15} /></Link>
          <FavoriteButton companyId={company.company_id} />
        </div>
      </article>)}</div>}
  </>;
}
