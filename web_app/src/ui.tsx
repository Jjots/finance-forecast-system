import { ReactNode } from "react";
import { ApiError } from "./api";
import { arrow, pct } from "./fmt";

const ICONS = {
  dashboard: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  search: "M16.5 16.5 21 21 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0Z",
  trend: "M3 3v18h18 M6 15l5-5 4 3 6-7 M16 6h5v5",
  compare: "M3 7h17l-3-3 M21 17H4l3 3",
  shield: "M12 22s8-4 8-12V5l-8-3-8 3v5c0 8 8 12 8 12Z M9 12l2 2 4-4",
  settings: "M4 6h16 M4 12h16 M4 18h16 M8 4v4 M16 10v4 M10 16v4",
  arrow: "M4 12h15 M13 6l6 6-6 6",
  left: "M20 12H5 M11 18l-6-6 6-6",
  logout: "M10 17l5-5-5-5 M15 12H3 M14 4h5a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-5",
  download: "M12 3v12 M7 10l5 5 5-5 M4 16v4h16v-4",
  building: "M3 21h18 M5 21V5l11-2v18 M9 8v1 M12 7v1 M9 13v1 M12 12v1 M16 10h3v11",
  star: "m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9Z",
  file: "M5 3h9l5 5v13H5z M14 3v5h5 M8 13h8 M8 17h8",
} as const;

export type IconName = keyof typeof ICONS;
export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">
    <path d={ICONS[name]} />
  </svg>;
}

export function Brand() {
  return <div className="brand"><span className="brand-mark" aria-hidden="true">F</span><span>Finance Forecast</span></div>;
}

export function PageHeading({ title, description, actions }: { title: string; description?: ReactNode; actions?: ReactNode }) {
  return <div className="page-heading">
    <div><h1>{title}</h1>{description && <div className="page-description">{description}</div>}</div>
    {actions && <div className="heading-actions">{actions}</div>}
  </div>;
}

export const Skeleton = () => <div className="skel" role="status" aria-label="Загрузка" />;
export function Empty({ text }: { text: string }) { return <div className="empty-state">{text}</div>; }
export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  const msg = error instanceof ApiError ? error.message : "Не удалось загрузить данные";
  return <div className="notice error-notice" role="alert"><span>{msg}</span>{retry && <button onClick={retry}>Повторить</button>}</div>;
}
export const Risk = ({ v }: { v: string }) => <span className={`badge b-${v}`}>{v === "Низкий" ? "● " : v === "Высокий" ? "▲ " : "◆ "}{v}</span>;
export const Delta = ({ v }: { v: number | null }) => v === null ? <span className="muted">н/д</span> :
  <span className={v >= 0 ? "pos" : "neg"}>{arrow(v)} {pct(v)}</span>;
export const Kpi = ({ l, v, n }: { l: string; v: ReactNode; n?: string }) => <div className="card kpi"><div className="l">{l}</div><div className="v">{v}</div>{n && <div className="n">{n}</div>}</div>;

export function PeriodFields({ from, to, setFrom, setTo }: {
  from: string; to: string; setFrom: (value: string) => void; setTo: (value: string) => void;
}) {
  return <>
    <label className="field">Начало периода<input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} /></label>
    <label className="field">Конец периода<input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} /></label>
  </>;
}
