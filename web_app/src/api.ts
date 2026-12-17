let token = "";
let refreshing: Promise<boolean> | null = null;
const REQUEST_TIMEOUT = 10_000;
const TRANSIENT_STATUS = new Set([408, 429, 500, 502, 503, 504]);
const RETRY_METHODS = new Set(["GET", "HEAD", "OPTIONS", "PUT", "DELETE"]);

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) { super(message); }
}

export const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

async function request(path: string, init: RequestInit): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT);
  try {
    return await fetch("/api/v1" + path, { ...init, credentials: "include", signal: controller.signal });
  } catch {
    throw new ApiError(0, "NETWORK", "Нет связи с сервером. Повторите попытку");
  } finally {
    clearTimeout(timer);
  }
}

function refresh(): Promise<boolean> {
  if (!refreshing) {
    refreshing = request("/auth/refresh", { method: "POST" }).then(async (r) => {
      if (!r.ok) return false;
      token = (await r.json()).access_token;
      return true;
    }).catch(() => false).finally(() => { refreshing = null; });
  }
  return refreshing;
}

export async function api<T = any>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const { json, ...options } = init;
  let body = options.body;
  if (json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(json);
  }
  const idempotent = RETRY_METHODS.has((options.method ?? "GET").toUpperCase());
  const attempts = idempotent ? 3 : 1;
  let refreshed = false;
  for (let attempt = 0; attempt < attempts; attempt++) {
    if (token) headers.set("Authorization", "Bearer " + token);
    else headers.delete("Authorization");
    try {
      const r = await request(path, { ...options, headers, body });
      if (r.status === 401 && !refreshed && path !== "/auth/login" && await refresh()) {
        refreshed = true;
        attempt--;
        continue;
      }
      if (r.status === 204) return undefined as T;
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new ApiError(r.status, data.code ?? "ERROR", data.message ?? "Ошибка запроса");
      return data;
    } catch (error) {
      if (attempt + 1 === attempts || !(error instanceof ApiError &&
          (error.status === 0 || TRANSIENT_STATUS.has(error.status)))) throw error;
      await wait(400 * 2 ** attempt);
    }
  }
  throw new ApiError(0, "NETWORK", "Не удалось выполнить запрос");
}

export async function login(email: string, password: string) {
  token = (await api("/auth/login", { method: "POST", json: { email, password } })).access_token;
}
export const restore = refresh;
export async function logout() { await api("/auth/logout", { method: "POST" }).catch(() => {}); token = ""; }
