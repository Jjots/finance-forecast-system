const SESSION = "ffs.investor";
const LIMIT = 6;
const MAX_AGE = 30 * 60_000;

type SavedForecast = { id: number; savedAt: number; result: any };

function storageKey(account: string) { return `ffs.savedForecasts.${account}`; }

export function offlineAccount(): string | null {
  return sessionStorage.getItem(SESSION);
}

export function rememberOfflineAccount(account: string | null) {
  const previous = offlineAccount();
  if (previous && previous !== account) sessionStorage.removeItem(storageKey(previous));
  if (account) sessionStorage.setItem(SESSION, account);
  else sessionStorage.removeItem(SESSION);
}

export function savedForecasts(account: string): SavedForecast[] {
  try {
    const saved: SavedForecast[] = JSON.parse(sessionStorage.getItem(storageKey(account)) ?? "[]");
    return saved.filter((entry) => Date.now() - entry.savedAt < MAX_AGE);
  } catch {
    return [];
  }
}

export function rememberForecast(account: string, result: any) {
  if (result.status !== "approved" || offlineAccount() !== account) return;
  const { forecast_id, status, company_name, ticker, inn, metric_code, algorithm, version_no, horizon, base_date,
    created_at, is_demo, step_unit, horizon_scores, interval_level, mae, rmse, mape, n_test, recommendation, history, points, delta_pct } = result;
  try {
    const entry = { id: forecast_id, savedAt: Date.now(), result: {
      status, company_name, ticker, inn, metric_code, algorithm, version_no, horizon, base_date,
      created_at, is_demo, step_unit, horizon_scores, interval_level, mae, rmse, mape, n_test, recommendation, history, points, delta_pct,
    } };
    const remaining = savedForecasts(account).filter((f) => f.id !== forecast_id);
    sessionStorage.setItem(storageKey(account), JSON.stringify([entry, ...remaining].slice(0, LIMIT)));
  } catch {
    // The online forecast stays usable when local storage is unavailable.
  }
}
