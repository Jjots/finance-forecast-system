import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { METRICS } from "./fmt";

export function useDataMode() {
  return useQuery({ queryKey: ["me"], queryFn: () => api<{ data_mode: "demo" | "live" }>("/auth/me") }).data?.data_mode ?? "demo";
}

export function useMetrics() {
  const mode = useDataMode();
  const found = useQuery({ queryKey: ["metrics", mode],
    queryFn: () => api<{ metric_code: string; name_ru: string }[]>("/metrics"), enabled: mode === "live" });
  return mode === "demo" ? METRICS : Object.fromEntries((found.data ?? []).map(row => [row.metric_code, row.name_ru]));
}
