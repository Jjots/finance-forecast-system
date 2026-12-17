const n2 = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2, minimumFractionDigits: 2 });
export function money(v: number | null | undefined): string {
  if (v == null) return "—";
  const a = Math.abs(v);
  if (a >= 1e12) return `${n2.format(v / 1e12)} трлн ₽`;
  if (a >= 1e9) return `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 }).format(v / 1e9)} млрд ₽`;
  return `${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 }).format(v / 1e6)} млн ₽`;
}
export const pct = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(1).replace(".", ",")}%`;
export const arrow = (v: number) => (v > 0 ? "▲" : v < 0 ? "▼" : "■");
export const ru = (v: number | null | undefined, d = 2) => v == null ? "н/п" : v.toLocaleString("ru-RU", { maximumFractionDigits: d });
export const METRICS: Record<string, string> = { revenue: "Выручка", net_profit: "Чистая прибыль", assets: "Активы", cash_flow: "Денежный поток" };
export const HORIZONS: Record<string, string> = { month: "Месяц", quarter: "Квартал", year: "Год" };
export const DISCLAIMER = "Прогноз носит информационный характер и не является инвестиционной рекомендацией.";

export const FINANCIAL_LABELS: Record<string, string> = { ...METRICS, equity: "Капитал и резервы",
  cost_of_sales: "Себестоимость продаж", operating_profit: "Прибыль от продаж", cash_flow: "Чистый денежный поток",
  cash_operating: "Денежный поток от текущих операций", cash_investing: "Денежный поток от инвестиционных операций",
  cash_financing: "Денежный поток от финансовых операций" };
