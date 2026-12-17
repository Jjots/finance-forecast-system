import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api, logout, restore } from "./api";
import Admin from "./pages/Admin";
import Companies, { CompanyCard } from "./pages/Companies";
import Compare from "./pages/Compare";
import Forecast, { ForecastDetail } from "./pages/Forecast";
import Feed from "./pages/Feed";
import Favorites from "./pages/Favorites";
import Login from "./pages/Login";
import OfflineInvestor from "./pages/OfflineInvestor";
import Overview from "./pages/Overview";
import Risks from "./pages/Risks";
import { Brand, Icon, IconName, PageHeading, Skeleton } from "./ui";
import { offlineAccount, rememberOfflineAccount } from "./offline";

export type Me = { email: string; role_code: string; permissions: string[]; data_mode: "demo" | "live" };
const ROLE: Record<string, string> = { analyst: "Аналитик", investor: "Инвестор", risk_manager: "Риск-менеджер", admin: "Администратор" };

export default function App() {
  const qc = useQueryClient();
  const { pathname } = useLocation();
  const [ready, setReady] = useState(false);
  const [online, setOnline] = useState(navigator.onLine);
  const me = useQuery<Me>({ queryKey: ["me"], queryFn: () => api("/auth/me"), enabled: ready, retry: false });
  useEffect(() => { restore().finally(() => { setReady(true); qc.invalidateQueries({ queryKey: ["me"] }); }); }, [qc]);
  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);
  const namespace = me.data?.role_code === "investor" ? `${me.data.data_mode}:${me.data.email}` : undefined;
  useEffect(() => {
    if (me.data) rememberOfflineAccount(namespace ?? null);
    else if (online && me.error) rememberOfflineAccount(null);
  }, [me.data, me.error, online, namespace]);
  const cachedAccount = offlineAccount();
  if (!online && cachedAccount) return <OfflineInvestor account={cachedAccount} />;
  if (!ready || me.isLoading) return <main><Skeleton /></main>;
  if (!me.data) return <Login onDone={() => qc.invalidateQueries({ queryKey: ["me"] })} />;
  const p = me.data.permissions, can = (x: string) => p.includes(x);
  const investor = me.data.role_code === "investor";
  const nav: [string, string, IconName, boolean][] = [
    ["/", investor ? "Лента прогнозов" : "Обзор", "dashboard", true],
    ["/companies", "Компании", "search", true],
    ["/favorites", "Избранное", "star", investor],
    ["/forecast", "Прогнозирование", "trend", can("forecasts.create")],
    ["/compare", "Сравнение", "compare", can("compare.run")],
    ["/risks", "Аналитика рисков", "shield", can("forecasts.review")],
    ["/admin", "Администрирование", "settings", can("users.manage")],
    ["/profile", "Профиль", "settings", investor],
  ];
  const section = pathname.startsWith("/forecasts/") ? "Прогноз" : nav.find(([to]) => pathname === to || pathname.startsWith(to + "/"))?.[1];
  const role = ROLE[me.data.role_code];
  return (
    <div className={`app${investor ? " investor-app" : ""}`}>
      <aside className="sidebar">
        <Brand />
        <div className="role-box"><span>Текущая роль</span><strong>{role}</strong></div>
        <nav className="side-nav" aria-label="Разделы">
          {nav.filter((n) => n[3]).map(([to, label, icon]) => <NavLink key={to} to={to} end={to === "/"} title={label}
            className={({ isActive }) => isActive ? "active" : ""}><Icon name={icon} size={17} /><span>{label}</span></NavLink>)}
        </nav>
        <button className="signout" aria-label="Выйти" title="Выйти"
          onClick={async () => { await logout(); rememberOfflineAccount(null); qc.clear(); location.href = "/"; }}><Icon name="logout" /><span>Выйти</span></button>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <div className="breadcrumbs"><span>Finance Forecast</span><span aria-hidden="true">/</span><strong>{section}</strong></div>
          <div className="account"><div className="account-details"><strong>{role}</strong><span>{me.data.email}</span></div>
            <span className="avatar" aria-hidden="true">{role?.[0]}</span></div>
        </header>
        <main>
          {me.data.data_mode === "demo" && <p className="muted">Синтетические данные</p>}
          <Routes>
            <Route path="/" element={investor ? <Feed /> : <Overview me={me.data} />} />
            <Route path="/companies" element={<Companies />} />
            <Route path="/companies/:id" element={<CompanyCard can={can} />} />
            <Route path="/favorites" element={investor ? <Favorites /> : <Forbidden />} />
            <Route path="/profile" element={investor ? <>
              <PageHeading title="Профиль" />
              <section className="card"><dl className="company-meta">
                <dt>Email</dt><dd>{me.data.email}</dd><dt>Роль</dt><dd>{role}</dd>
              </dl><button onClick={async () => { await logout(); rememberOfflineAccount(null); qc.clear(); location.href = "/"; }}>
                <Icon name="logout" />Выйти</button></section>
            </> : <Forbidden />} />
            <Route path="/forecast" element={can("forecasts.create") ? <Forecast /> : <Forbidden />} />
            <Route path="/forecasts/:id" element={can("forecasts.read") ?
              <ForecastDetail canExport={can("reports.export")} offlineEmail={namespace} /> : <Forbidden />} />
            <Route path="/compare" element={can("compare.run") ? <Compare /> : <Forbidden />} />
            <Route path="/risks" element={can("forecasts.review") ? <Risks /> : <Forbidden />} />
            <Route path="/admin" element={can("users.manage") ? <Admin /> : <Forbidden />} />
            <Route path="*" element={<Navigate to="/" />} />
          </Routes>
        </main>
      </div>
      {investor && <nav className="investor-tabs" aria-label="Навигация инвестора">
        {nav.filter(([to]) => ["/", "/favorites", "/compare", "/profile"].includes(to)).map(([to, label, icon]) =>
          <NavLink to={to} end key={to}><Icon name={icon} /><span>{to === "/" ? "Лента" : label}</span></NavLink>)}
      </nav>}
    </div>
  );
}
const Forbidden = () => <div className="card err" role="alert"><h2>403</h2>Недостаточно прав для просмотра этого раздела.</div>;
