import { ReactNode, useEffect, useState } from "react";
import { ActivityIndicator, Pressable, ScrollView, StatusBar, StyleSheet, Text, TextInput, View } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { api, Company, Comparison, Forecast, ForecastRecord, isFreshForecast, Published, refreshDataMode, RequestError, restoreSession,
  SavedForecast, savedForecasts, saveForecast, Session, registerInvestor, signIn, signOut } from "./client";

const BLUE = "#4269e1";
const INK = "#182230";
const MUTED = "#5e7088";
const METRICS: Record<string, string> = { revenue: "Выручка", net_profit: "Чистая прибыль", assets: "Активы", cash_flow: "Денежный поток", equity: "Капитал и резервы",
  cost_of_sales: "Себестоимость продаж", operating_profit: "Прибыль от продаж",
  cash_operating: "Денежный поток от текущих операций", cash_investing: "Денежный поток от инвестиционных операций",
  cash_financing: "Денежный поток от финансовых операций" };
const HORIZONS: Record<string, string> = { month: "Месяц", quarter: "Квартал", year: "Год" };
const TABS = ["Лента", "Избранное", "Сравнение", "Профиль"] as const;
type Tab = typeof TABS[number];
const money = (v: number | null | undefined) => v == null ? "—" :
  `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 }).format(v / 1e9)} млрд ₽`;

function Button({ label, onPress, primary = false, disabled = false }: {
  label: string; onPress: () => void; primary?: boolean; disabled?: boolean;
}) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
    style={({ pressed }) => [s.button, primary && s.primary, (disabled || pressed) && s.dim]}>
    <Text style={[s.buttonText, primary && s.white]}>{label}</Text>
  </Pressable>;
}

function Card({ title, children }: { title: string; children: ReactNode }) {
  return <View style={s.card}><Text style={s.h2}>{title}</Text>{children}</View>;
}

function Login({ onSession }: { onSession: (s: Session) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [registering, setRegistering] = useState(false);
  const [registered, setRegistered] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit() {
    setBusy(true);
    setError("");
    try {
      if (registering) {
        await registerInvestor(email.trim(), password);
        setRegistering(false);
        setRegistered(true);
        setPassword("");
      } else {
        onSession(await signIn(email.trim(), password));
      }
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Не удалось выполнить запрос"); }
    finally { setBusy(false); }
  }
  return <View style={s.login}>
    <Card title="Finance Forecast">
      <Text style={s.muted}>{registering ? "Регистрация инвестора" : "Вход инвестора"}</Text>
      <TextInput accessibilityLabel="Email" autoCapitalize="none" autoComplete="email" keyboardType="email-address"
        placeholder="Email" style={s.input} value={email} onChangeText={setEmail} />
      <TextInput accessibilityLabel="Пароль" autoComplete={registering ? "new-password" : "current-password"} secureTextEntry={!showPassword}
        placeholder="Пароль" style={s.input} value={password} onChangeText={setPassword} />
      <Button label={showPassword ? "Скрыть пароль" : "Показать пароль"} onPress={() => setShowPassword(value => !value)} />
      {error ? <Text accessibilityRole="alert" style={s.error}>{error}</Text> : null}
      {registering && <Text style={s.muted}>Пароль от 8 символов.</Text>}
      {registered && <Text style={s.muted}>Аккаунт создан. Войдите с новым паролем.</Text>}
      <Button label={registering ? "Зарегистрироваться" : "Войти"} primary
        disabled={busy || !email || password.length < (registering ? 8 : 1)} onPress={submit} />
      <Button label={registering ? "Вернуться ко входу" : "Создать аккаунт инвестора"} disabled={busy}
        onPress={() => { setRegistering(!registering); setRegistered(false); setError(""); setPassword(""); setShowPassword(false); }} />
    </Card>
  </View>;
}

function ForecastCard({ forecast, savedAt }: { forecast: Forecast; savedAt?: number }) {
  return <Card title={forecast.company_name}>
    <Text style={s.muted}>{METRICS[forecast.metric_code]} · {HORIZONS[forecast.horizon]} · {forecast.algorithm}</Text>
    <Text style={s.muted}>По данным на {forecast.base_date}{savedAt ? ` · сохранён в ${new Date(savedAt).toLocaleTimeString("ru-RU")}` : ""}</Text>
    {savedAt && !isFreshForecast(savedAt) ? <Text style={s.muted}>Срок актуальности истёк</Text> : null}
    <Text>MAE {money(forecast.mae)} · RMSE {money(forecast.rmse)}</Text>
    <Text>MAPE {forecast.mape?.toFixed(2) ?? "—"}{forecast.mape != null ? "%" : ""}</Text>
    <Text style={s.h2}>Прогноз</Text>
    {forecast.points.map((point, index) => <View key={point.date} style={s.line}>
      <Text>{point.date} · {money(point.value)}</Text>
      {point.lower != null && point.upper != null && <Text style={s.muted}>
        Интервал {forecast.interval_level}% · {money(point.lower)} – {money(point.upper)}
      </Text>}
      {forecast.horizon_scores?.[index + 1]?.mape != null && <Text style={s.muted}>
        MAPE на истории · {forecast.horizon_scores[index + 1].mape!.toFixed(2)}%
      </Text>}
    </View>)}
  </Card>;
}

function Workspace({ session, onExit }: { session: Session; onExit: () => void }) {
  const [mode, setMode] = useState(session.data_mode ?? "demo");
  const [tab, setTab] = useState<Tab>("Лента");
  const [feed, setFeed] = useState<Published[]>([]);
  const [catalog, setCatalog] = useState<Company[]>([]);
  const [favoriteIds, setFavoriteIds] = useState<number[]>([]);
  const [cached, setCached] = useState<SavedForecast[]>([]);
  const [company, setCompany] = useState<Company | null>(null);
  const [companyForecasts, setCompanyForecasts] = useState<ForecastRecord[]>([]);
  const [forecast, setForecast] = useState<Forecast | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const [metric, setMetric] = useState("revenue");
  const [comparison, setComparison] = useState<Comparison[] | null>(null);
  const [search, setSearch] = useState("");
  const [offline, setOffline] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function clearDetail() { setCompany(null); setCompanyForecasts([]); setForecast(null); }

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await action(); setOffline(false); }
    catch (failure) {
      if (failure instanceof RequestError && failure.status === 401) {
        await signOut();
        onExit();
      } else if (failure instanceof RequestError && failure.status === 0) {
        setOffline(true);
        setCached(await savedForecasts(session.user_id).catch(() => []));
      } else setError(failure instanceof Error ? failure.message : "Не удалось выполнить операцию");
    } finally { setBusy(false); }
  }

  async function load() {
    await perform(async () => {
      setMode(await refreshDataMode());
      const [published, companies, favorites] = await Promise.all([
        api<Published[]>("/feed"),
        api<{ items: Company[] }>("/companies?size=100"),
        api<number[]>("/me/favorites"),
      ]);
      setFeed(published); setCatalog(companies.items); setFavoriteIds(favorites);
      setCached(await savedForecasts(session.user_id).catch(() => []));
    });
  }

  useEffect(() => { void load(); }, [session.user_id]);

  function openCompany(id: number) {
    void perform(async () => {
      const [details, reports] = await Promise.all([
        api<Company>(`/companies/${id}`), api<ForecastRecord[]>(`/forecasts?company_id=${id}`),
      ]);
      setCompany(details); setCompanyForecasts(reports); setForecast(null);
    });
  }

  function toggleFavorite(id: number) {
    void perform(async () => {
      await api(`/me/favorites/${id}`, favoriteIds.includes(id) ? "DELETE" : "PUT");
      setFavoriteIds(await api<number[]>("/me/favorites"));
    });
  }

  function openForecast(id: number) {
    void perform(async () => {
      const local = (await savedForecasts(session.user_id).catch(() => [])).find(item => item.forecast.forecast_id === id);
      if (local && isFreshForecast(local.at)) {
        setForecast(local.forecast);
        return;
      }
      const result = await api<Forecast>(`/forecasts/${id}`);
      setForecast(result);
      await saveForecast(session.user_id, result).catch(() => {});
      setCached(await savedForecasts(session.user_id).catch(() => []));
    });
  }

  const favorite = (id: number) => <Button label={favoriteIds.includes(id) ? "Убрать из избранного" : "В избранное"}
    onPress={() => toggleFavorite(id)} disabled={busy} />;
  const matches = (name: string, ticker: string | null) =>
    `${name} ${ticker ?? ""}`.toLocaleLowerCase("ru").includes(search.trim().toLocaleLowerCase("ru"));
  const switchTab = (next: Tab) => { clearDetail(); setError(""); setSearch(""); setTab(next); };

  let content: ReactNode;
  if (offline && tab !== "Профиль") {
    content = <>
      <Text style={s.h1}>Сохранённые прогнозы</Text>
      <Text style={s.muted}>Нет подключения к серверу</Text>
      <Button label="Проверить подключение" onPress={load} disabled={busy} />
      {forecast && cached.some(item => item.forecast.forecast_id === forecast.forecast_id) ?
        <><Button label="К сохранённым прогнозам" onPress={clearDetail} />
          <ForecastCard forecast={forecast} savedAt={cached.find(item => item.forecast.forecast_id === forecast.forecast_id)?.at} /></> :
        cached.length ? cached.map(({ forecast: item, at }) => <Card key={item.forecast_id} title={item.company_name}>
          <Text>{METRICS[item.metric_code]} · {HORIZONS[item.horizon]}</Text>
          <Text style={s.muted}>Сохранён {new Date(at).toLocaleString("ru-RU")}{isFreshForecast(at) ? "" : " · срок актуальности истёк"}</Text>
          <Button label="Открыть" onPress={() => setForecast(item)} />
        </Card>) : <Text style={s.muted}>Сохранённых прогнозов пока нет</Text>}
    </>;
  } else if (forecast) {
    content = <><Button label="Назад" onPress={() => setForecast(null)} /><ForecastCard forecast={forecast} /></>;
  } else if (company) {
    content = <><Button label="Назад" onPress={clearDetail} /><Card title={company.company_name}>
      <Text style={s.muted}>{[company.ticker, company.industry, `ИНН ${company.inn}`].filter(Boolean).join(" · ")}</Text>
      <Text>Выручка {money(company.revenue)}</Text><Text>Чистая прибыль {money(company.net_profit)}</Text>
      <Text>Риск {company.risk.toLowerCase()}</Text>{favorite(company.company_id)}
    </Card><Text style={s.h2}>Одобренные прогнозы</Text>
    {companyForecasts.length ? companyForecasts.map(item => <Button key={item.forecast_id}
      label={`${METRICS[item.metric_code]} · ${HORIZONS[item.horizon]} · ${item.algorithm}`}
      onPress={() => openForecast(item.forecast_id)} disabled={busy} />) : <Text style={s.muted}>Одобренных прогнозов пока нет</Text>}</>;
  } else if (tab === "Лента") {
    const entries = feed.filter(item => matches(item.company_name, item.ticker));
    content = <><View style={s.row}><Text style={s.h1}>Лента прогнозов</Text><Button label="Обновить" onPress={load} disabled={busy} /></View>
      <TextInput accessibilityLabel="Поиск компаний" value={search} onChangeText={setSearch} placeholder="Поиск компаний" style={s.input} />
      {entries.length ? entries.map(item => <Card title={item.company_name} key={item.forecast_id}>
        <Text style={s.muted}>{[item.ticker, item.industry].filter(Boolean).join(" · ")}</Text>
        <Text>{METRICS[item.metric_code ?? "revenue"] ?? item.metric_code} · годовой прогноз {money(item.forecast_year)}</Text>
        <View style={s.row}><Button label="Компания" onPress={() => openCompany(item.company_id)} disabled={busy} />
          <Button label="Прогноз" primary onPress={() => openForecast(item.forecast_id)} disabled={busy} /></View>
        {favorite(item.company_id)}
      </Card>) : <Text style={s.muted}>{search ? "Подходящих компаний нет" : "Прогнозы появятся после одобрения"}</Text>}
      <Text style={s.h2}>Каталог</Text>
      {catalog.filter(item => matches(item.company_name, item.ticker)).map(item => <Button key={item.company_id}
        label={item.company_name} onPress={() => openCompany(item.company_id)} disabled={busy} />)}
    </>;
  } else if (tab === "Избранное") {
    content = <><Text style={s.h1}>Избранное</Text>
      {favoriteIds.length ? catalog.filter(item => favoriteIds.includes(item.company_id)).map(item =>
        <Card title={item.company_name} key={item.company_id}><View style={s.row}>
          <Button label="Компания" onPress={() => openCompany(item.company_id)} disabled={busy} />
          {favorite(item.company_id)}</View></Card>) : <Text style={s.muted}>Добавьте компанию из каталога или ленты</Text>}</>;
  } else if (tab === "Сравнение") {
    content = <><Text style={s.h1}>Сравнение компаний</Text>
      <Text style={s.muted} accessibilityLiveRegion="polite">Выбрано {selected.length} из 3{selected.length === 3 ? " · достигнут лимит" : ""}</Text>
      <View style={s.row}>{catalog.map(item => {
        const checked = selected.includes(item.company_id);
        return <Button key={item.company_id} label={item.company_name} primary={checked} disabled={selected.length === 3 && !checked}
          onPress={() => { setSelected(checked ? selected.filter(id => id !== item.company_id) : [...selected, item.company_id]); setComparison(null); }} />;
      })}</View>
      <Text style={s.h2}>Показатель</Text><View style={s.row}>{Object.entries(METRICS).map(([code, label]) => <Button
        key={code} label={label} primary={metric === code} onPress={() => { setMetric(code); setComparison(null); }} />)}</View>
      <Button label="Сравнить" primary disabled={busy || selected.length < 2}
        onPress={() => perform(async () => setComparison(await api<Comparison[]>("/compare", "POST", { company_ids: selected, metric })))} />
      {comparison?.map(item => <Card key={item.company.company_id} title={item.company.company_name}>
        <Text>Последнее значение {money(item.series.at(-1)?.value)}</Text>
        <Text>Одобренный годовой прогноз {money(item.forecast_year)}</Text>
        <Text>Риск {item.risk.toLowerCase()}</Text>
      </Card>)}
    </>;
  } else {
    content = <Card title="Профиль"><Text>{session.email}</Text><Text style={s.muted}>Инвестор</Text>
      <Button label="Выйти" onPress={async () => { await signOut(); onExit(); }} /></Card>;
  }

  return <>
    <ScrollView contentContainerStyle={s.content} keyboardShouldPersistTaps="handled">
      <Text style={s.brand}>Finance Forecast</Text>
      <Text style={s.muted}>{mode === "live" ? "Годовая отчётность РСБУ · RFSD" : "Синтетические данные"}</Text>
      {error ? <Text style={s.error} accessibilityRole="alert">{error}</Text> : null}
      {busy && <ActivityIndicator color={BLUE} />}
      {content}
    </ScrollView>
    <View style={s.tabs}>{TABS.map(item => <Pressable key={item} accessibilityRole="tab"
      accessibilityState={{ selected: tab === item }} style={s.tab} onPress={() => switchTab(item)}>
      <Text style={[s.muted, tab === item && s.active]}>{item}</Text>
    </Pressable>)}</View>
  </>;
}

export default function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [ready, setReady] = useState(false);
  useEffect(() => { restoreSession().then(setSession).catch(() => {}).finally(() => setReady(true)); }, []);
  return <SafeAreaProvider><SafeAreaView style={s.screen}>
    <StatusBar barStyle="dark-content" />
    {!ready ? <ActivityIndicator color={BLUE} /> :
      session ? <Workspace key={session.user_id} session={session} onExit={() => setSession(null)} /> :
      <Login onSession={setSession} />}
  </SafeAreaView></SafeAreaProvider>;
}

const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "#f5f7fa" },
  content: { padding: 16, gap: 12 },
  login: { flex: 1, justifyContent: "center", padding: 24, alignSelf: "center", width: "100%", maxWidth: 440 },
  brand: { color: BLUE, fontWeight: "700", fontSize: 14 },
  h1: { color: INK, fontWeight: "700", fontSize: 25 },
  h2: { color: INK, fontWeight: "700", fontSize: 17 },
  muted: { color: MUTED, fontSize: 13 },
  card: { padding: 15, gap: 10, backgroundColor: "#fff", borderColor: "#e5eaf1", borderWidth: 1, borderRadius: 12 },
  input: { minHeight: 40, paddingHorizontal: 12, borderColor: "#dce4ef", borderWidth: 1, borderRadius: 8, backgroundColor: "#fff", color: INK },
  button: { paddingVertical: 9, paddingHorizontal: 12, borderRadius: 8, borderWidth: 1, borderColor: "#dce4ef", backgroundColor: "#fff" },
  buttonText: { fontWeight: "600", color: INK, textAlign: "center" },
  primary: { backgroundColor: BLUE, borderColor: BLUE },
  white: { color: "#fff" },
  dim: { opacity: 0.55 },
  error: { color: "#a83142" },
  row: { flexDirection: "row", alignItems: "center", flexWrap: "wrap", gap: 7 },
  line: { borderTopColor: "#e5eaf1", borderTopWidth: 1, paddingTop: 7, gap: 3 },
  tabs: { flexDirection: "row", backgroundColor: "#fff", borderTopColor: "#e5eaf1", borderTopWidth: 1 },
  tab: { flex: 1, alignItems: "center", paddingVertical: 13 },
  active: { color: BLUE, fontWeight: "700" },
});
