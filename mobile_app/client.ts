import AsyncStorage from "@react-native-async-storage/async-storage";
import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

const configured = process.env.EXPO_PUBLIC_API_URL;
const base = (configured ?? (Platform.OS === "android" ? "http://10.0.2.2:8080" :
  Platform.OS === "ios" ? "http://127.0.0.1:8080" : "")).replace(/\/$/, "");
const storageKey = "ffs.investor.session";
const forecastKey = (id: number, mode: string) => `ffs.cache.${mode}.${id}`;
const MAX_AGE = 30 * 60_000;

export type Session = { access_token: string; refresh_token: string; email: string; user_id: number; data_mode?: "demo" | "live" };
export type Company = { company_id: number; company_name: string; ticker: string | null; inn: string; industry: string; risk: string; revenue: number | null; net_profit: number | null };
export type Published = { forecast_id: number; company_id: number; company_name: string; ticker: string | null; industry: string; metric_code?: string; forecast_year: number };
export type ForecastRecord = { forecast_id: number; horizon: string; algorithm: string; metric_code: string };
export type Forecast = ForecastRecord & {
  company_name: string;
  status: string;
  step_unit?: string;
  base_date: string;
  interval_level: number;
  mae: number | null;
  rmse: number | null;
  mape: number | null;
  horizon_scores?: Record<string, { mape: number | null; n_test: number }>;
  points: { date: string; value: number; lower: number | null; upper: number | null }[];
};
export type SavedForecast = { at: number; forecast: Forecast };
export type Comparison = {
  company: Company;
  series: { date: string; value: number }[];
  forecast_year: number | null;
  mape: number | null;
  risk: string;
};

export class RequestError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function request<T>(path: string, token?: string, method = "GET", data?: object): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15_000);
  try {
    const response = await fetch(base + "/api/v1" + path, {
      method,
      signal: controller.signal,
      headers: { ...(data ? { "Content-Type": "application/json" } : {}), ...(token ? { Authorization: "Bearer " + token } : {}) },
      body: data ? JSON.stringify(data) : undefined,
    });
    if (response.status === 204) return undefined as T;
    const result = await response.json().catch(() => ({}));
    if (!response.ok) throw new RequestError(response.status, result.message ?? "Ошибка запроса");
    return result;
  } catch (error) {
    if (error instanceof RequestError) throw error;
    throw new RequestError(0, "Сервер недоступен");
  } finally {
    clearTimeout(timer);
  }
}

let current: Session | null = null;
let pendingRefresh: Promise<Session> | null = null;

async function saveSession(value: Session) {
  current = value;
  const raw = JSON.stringify(value);
  if (Platform.OS === "web") sessionStorage.setItem(storageKey, raw);
  else await SecureStore.setItemAsync(storageKey, raw);
}

export async function restoreSession(): Promise<Session | null> {
  const raw = Platform.OS === "web" ? sessionStorage.getItem(storageKey) : await SecureStore.getItemAsync(storageKey);
  current = raw ? JSON.parse(raw) as Session : null;
  return current;
}

export async function registerInvestor(email: string, password: string) {
  await request("/auth/register", undefined, "POST", { email, password });
}

export async function signIn(email: string, password: string) {
  const value = await request<Session>("/auth/mobile/login", undefined, "POST", { email, password });
  await saveSession(value);
  return value;
}

export async function signOut() {
  const value = current;
  current = null;
  if (Platform.OS === "web") sessionStorage.removeItem(storageKey);
  else await SecureStore.deleteItemAsync(storageKey);
  if (!value) return;
  await AsyncStorage.multiRemove([forecastKey(value.user_id, "demo"), forecastKey(value.user_id, "live"), `ffs.cache.${value.user_id}`]);
  await request("/auth/mobile/logout", undefined, "POST", { refresh_token: value.refresh_token }).catch(() => {});
}

async function refreshSession(value: Session): Promise<Session> {
  if (current?.access_token !== value.access_token && current) return current;
  if (!pendingRefresh) pendingRefresh = request<Pick<Session, "access_token" | "refresh_token">>(
    "/auth/mobile/refresh", undefined, "POST", { refresh_token: value.refresh_token }
  ).then(async (tokens) => {
    if (current !== value) throw new RequestError(401, "Сессия завершена");
    const updated = { ...value, ...tokens };
    await saveSession(updated);
    return updated;
  }).finally(() => { pendingRefresh = null; });
  return pendingRefresh;
}

export async function api<T>(path: string, method?: string, data?: object): Promise<T> {
  const session = current;
  if (!session) throw new RequestError(401, "Войдите в систему");
  try {
    return await request<T>(path, session.access_token, method, data);
  } catch (error) {
    if (!(error instanceof RequestError) || error.status !== 401) throw error;
    const updated = await refreshSession(session);
    return request<T>(path, updated.access_token, method, data);
  }
}

export async function savedForecasts(userId: number, mode = current?.data_mode ?? "demo"): Promise<SavedForecast[]> {
  const raw = await AsyncStorage.getItem(forecastKey(userId, mode));
  return raw ? JSON.parse(raw) : [];
}

export const isFreshForecast = (savedAt: number) => Date.now() - savedAt < MAX_AGE;

export async function saveForecast(userId: number, forecast: Forecast) {
  if (current?.user_id !== userId || forecast.status !== "approved") return;
  const mode = forecast.step_unit === "year" ? "live" : "demo";
  const existing = await savedForecasts(userId, mode);
  const next = [{ at: Date.now(), forecast }, ...existing.filter(item => item.forecast.forecast_id !== forecast.forecast_id)].slice(0, 8);
  await AsyncStorage.setItem(forecastKey(userId, mode), JSON.stringify(next));
}

export async function refreshDataMode() {
  const session = current;
  if (!session) return "demo";
  const { mode } = await api<{ mode: "demo" | "live" }>("/data/mode");
  if (current?.user_id === session.user_id && current.data_mode !== mode) await saveSession({ ...current, data_mode: mode });
  return mode;
}
