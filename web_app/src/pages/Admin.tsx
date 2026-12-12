import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FormEvent, useState } from "react";
import { api } from "../api";
import { useDataMode } from "../data";
import { Empty, Failure, Icon, PageHeading, Skeleton } from "../ui";

const ROLES: Record<string, string> = { analyst: "Аналитик", investor: "Инвестор", risk_manager: "Риск-менеджер", admin: "Администратор" };

const SOURCES = { rfsd: "RFSD · отчётность РСБУ", cbr: "Банк России", moex: "Московская биржа" };
type Batch = { status: string; rows_loaded: number; started_at: string; error_message?: string;
  details?: { warnings?: string[]; seen?: number } };

export default function Admin() {
  const live = useDataMode() === "live";
  const qc = useQueryClient();
  const users = useQuery({ queryKey: ["users"], queryFn: () => api("/users"), staleTime: 0 });
  const sources = useQuery({ queryKey: ["data-sources"], queryFn: () => api<Record<string, Batch | null>>("/data/sources"),
    refetchInterval: (q) => Object.values(q.state.data ?? {}).some(row => row?.status === "running") ? 3000 : false });
  const importSource = useMutation({
    mutationFn: (source: string) => api(`/data/sources/${source}`, { method: "POST", json: {} }),
    onSettled: () => { sources.refetch(); qc.invalidateQueries({ queryKey: ["batches"] }); },
  });
  const batches = useQuery({ queryKey: ["batches"], queryFn: () => api("/data/batches"), staleTime: 0,
    refetchInterval: Object.values(sources.data ?? {}).some(row => row?.status === "running") ? 3000 : false });
  const job = useQuery({ queryKey: ["job"], queryFn: () => api("/models/job"), refetchInterval: (q) => (["queued","running","retrying"].includes(q.state.data?.status) ? 3000 : false), staleTime: 0 });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: () => api("/models/jobs"), staleTime: 0,
    refetchInterval: ["queued","running","retrying"].includes(job.data?.status) ? 3000 : false });
  const system = useQuery({ queryKey: ["system"], queryFn: () => api<Record<string, boolean>>("/system/status"),
    staleTime: 30_000, refetchInterval: 30_000 });
  const versions = useQuery({ queryKey: ["job-versions", job.data?.job_id, job.data?.status],
    enabled: Boolean(job.data?.job_id && job.data?.status === "succeeded"),
    queryFn: () => api(`/models/jobs/${job.data.job_id}/versions`) });
  const [f, setF] = useState({ email: "", password: "", role_code: "analyst" }), [file, setFile] = useState<File | null>(null);
  const create = useMutation({ mutationFn: () => api("/users", { method: "POST", json: f }), onSuccess: () => qc.invalidateQueries({ queryKey: ["users"] }) });
  const patch = useMutation({ mutationFn: (a: { id: number; body: object }) => api(`/users/${a.id}`, { method: "PATCH", json: a.body }), onSuccess: () => qc.invalidateQueries({ queryKey: ["users"] }) });
  const upload = useMutation({ mutationFn: (dry: boolean) => { const fd = new FormData(); fd.append("file", file!); return api(`/data/upload?dry_run=${dry}`, { method: "POST", body: fd }); }, onSettled: () => qc.invalidateQueries({ queryKey: ["batches"] }) });
  const retrain = useMutation({ mutationFn: () => api("/models/retrain", { method: "POST" }), onSuccess: () => {
    job.refetch();
    jobs.refetch();
  } });
  return (<>
    <PageHeading title="Администрирование" description="Пользователи, загрузка данных и переобучение моделей" />
    <section className="card"><div className="card-header"><h2>Состояние системы</h2>
      <button className="compact" onClick={() => system.refetch()} disabled={system.isFetching}>Обновить</button></div>
      {system.isLoading ? <Skeleton /> : system.error ? <Failure error={system.error} retry={() => system.refetch()} /> :
        <dl className="company-meta">{Object.entries({
          backend: "Backend", main_db: "Основная база", dwh: "Хранилище наблюдений", ml_service: "ML Service",
        }).map(([key, label]) => <StatusRow key={key} label={label} available={Boolean(system.data?.[key])} />)}</dl>}
    </section>
    <div className="card table-scroll"><h2>Пользователи</h2>{users.isLoading ? <Skeleton /> : users.error ? <Failure error={users.error} retry={() => users.refetch()} /> : <table><thead><tr><th>Email</th><th>Роль</th><th>Статус</th><th /></tr></thead><tbody>
      {users.data?.map((u: any) => <tr key={u.user_id}><td>{u.email}</td><td><select aria-label="Роль" value={u.role_code} onChange={(e) => confirm(`Сменить роль ${u.email}?`) && patch.mutate({ id: u.user_id, body: { role_code: e.target.value } })}>{Object.entries(ROLES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></td>
        <td><span className={`badge ${u.is_active ? "b-pos" : "b-neg"}`}>{u.is_active ? "Активен" : "Заблокирован"}</span></td>
        <td className="action-cell"><button className={`compact ${u.is_active ? "danger" : ""}`}
          onClick={() => confirm(`${u.is_active ? "Заблокировать" : "Разблокировать"} ${u.email}?`) &&
            patch.mutate({ id: u.user_id, body: { is_active: !u.is_active } })}>{u.is_active ? "Заблокировать" : "Разблокировать"}</button></td></tr>)}</tbody></table>}
      {patch.error && <Failure error={patch.error} />}
      <form className="row" onSubmit={(e: FormEvent) => { e.preventDefault(); create.mutate(); }} style={{ marginTop: 16 }}>
        <div className="field"><label htmlFor="ne">Email</label><input id="ne" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></div>
        <div className="field"><label htmlFor="np">Пароль (от 8 символов)</label><input id="np" type="password" required minLength={8} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></div>
        <div className="field"><label htmlFor="nr">Роль</label><select id="nr" value={f.role_code} onChange={(e) => setF({ ...f, role_code: e.target.value })}>{Object.entries(ROLES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
        <button className="primary">Создать</button></form>{create.error && <Failure error={create.error} />}</div>
    <section className="card table-scroll"><h2>Внешние источники</h2>
      {sources.error && <Failure error={sources.error} retry={() => sources.refetch()} />}
      {importSource.error && <Failure error={importSource.error} />}
      <table><thead><tr><th>Источник</th><th>Последний запуск</th><th>Результат</th><th>Диагностика</th><th /></tr></thead>
        <tbody>{Object.entries(SOURCES).map(([key, label]) => {
          const row = sources.data?.[key];
          const detail = row?.error_message ?? row?.details?.warnings?.join(". ");
          return <tr key={key}><td>{label}</td>
            <td>{row ? new Date(row.started_at).toLocaleString("ru-RU") : "—"}</td>
            <td>{row?.status === "running" ? "Выполняется" : row?.status === "failed" ? "Ошибка" :
              row?.status === "succeeded" ? `Изменено наблюдений: ${row.rows_loaded}` : "Ожидает загрузки"}</td>
            <td>{detail || "—"}</td><td><button className="compact" disabled={sources.isLoading || importSource.isPending || row?.status === "running"}
              onClick={() => importSource.mutate(key)}>Обновить</button></td></tr>;
        })}</tbody>
      </table>
    </section>
    <div className="card table-scroll">{!live && <><h2>Загрузка данных</h2><p className="muted">CSV (UTF-8) или первый лист XLSX. Укажите ИНН как текст, дату в формате ГГГГ-ММ-ДД и единицу RUB, тыс, млн или млрд.</p>
      <div className="row"><a className="btn" download="ffs-observations.csv" href="data:text/csv;charset=utf-8,company_inn%2Cmetric_code%2Cperiod_end%2Cvalue%2Cunit%0A"><Icon name="download" size={16} />Шаблон CSV</a>
        <input type="file" accept=".csv,.xlsx" aria-label="Файл" disabled={upload.isPending}
          onChange={(e) => { upload.reset(); setFile(e.target.files?.[0] ?? null); }} />
        <button disabled={!file || upload.isPending} onClick={() => upload.mutate(true)}>Проверить</button>
        <button className="primary" disabled={!file || upload.isPending || !(upload.data?.valid_rows > 0 && !upload.data.written && !upload.data.error_count)}
          onClick={() => upload.mutate(false)}><Icon name="file" size={16} />Загрузить</button></div>
      {upload.error && <Failure error={upload.error} />}{upload.data && <div className="notice" role="status">
        <div>{upload.data.written ? "Записано" : "Проверка"}: корректных строк {upload.data.valid_rows}, ошибок {upload.data.error_count}
          {upload.data.errors.map((e: any) => <div key={e.row} className="err">Строка {e.row}: {e.reason}</div>)}</div>
      </div>}
      </>}
      <h2 className="group-heading">Журнал загрузок</h2>
      {batches.isLoading ? <Skeleton /> : batches.error ? <Failure error={batches.error} retry={() => batches.refetch()} /> :
        !batches.data?.length ? <Empty text="Загрузок пока нет" /> :
        <table><thead><tr><th>Операция</th><th>Статус</th><th>Строк</th><th>Начало</th><th>Диагностика</th></tr></thead>
          <tbody>{batches.data.map((b: any) => <tr key={b.batch_id}><td>{b.is_preview ? "Проверка файла" :
            b.source_code === "manual_upload" ? "Ручная загрузка" : b.source_code}</td>
            <td>{b.status === "succeeded" ? "Завершена" : b.status === "failed" ? "Ошибка" : "Выполняется"}</td>
            <td>{b.rows_loaded}</td><td>{new Date(b.started_at).toLocaleString("ru-RU")}</td><td>{b.error_message ?? "—"}</td></tr>)}</tbody>
        </table>}
    </div>
    <div className="card"><div className="card-header"><h2>Модели</h2>
      <button className="primary" disabled={["queued","running","retrying"].includes(job.data?.status) || retrain.isPending}
        onClick={() => retrain.mutate()}><Icon name="trend" size={16} />Запустить переобучение</button></div>
      {job.data && job.data.status !== "idle" && <p role="status">{job.data.status === "running" ? "Переобучение выполняется…" : job.data.message}</p>}{retrain.error && <Failure error={retrain.error} />}
      {job.data?.job_id && <p className="muted">Задание {job.data.job_id}</p>}
      <p className="muted">Новая версия активируется при MAPE не выше 15% и не хуже действующей на той же контрольной выборке.</p>
      {versions.data?.length > 0 && <div className="table-scroll"><h2>Метрики последнего обучения</h2>
        <table><thead><tr><th>Компания</th><th>Показатель</th><th>Алгоритм</th><th>MAE</th><th>RMSE</th><th>MAPE, %</th><th>Результат</th></tr></thead>
          <tbody>{versions.data.map((v: any) => <tr key={v.company_name+v.metric_code+v.algorithm}>
            <td>{v.company_name}</td><td>{v.metric_code}</td><td>{v.algorithm}</td>
            <td>{v.mae?.toLocaleString("ru-RU") ?? "—"}</td><td>{v.rmse?.toLocaleString("ru-RU") ?? "—"}</td>
            <td>{v.mape?.toFixed(2) ?? "—"}</td><td>{v.reject_reason || "Прошла проверку"}</td>
          </tr>)}</tbody></table></div>}
      <div className="table-scroll"><h2>История переобучения</h2>
        {jobs.isLoading ? <Skeleton /> : jobs.error ? <Failure error={jobs.error} retry={() => jobs.refetch()} /> :
          !jobs.data?.length ? <Empty text="Заданий пока нет" /> : <table>
          <thead><tr><th>Идентификатор</th><th>Начало</th><th>Статус</th><th>Попытки</th><th>Результат</th></tr></thead>
          <tbody>{jobs.data.map((entry: { job_id: string; created_at: string; started_at?: string; attempts: number; status: string; message: string }) =>
            <tr key={entry.job_id}><td>{entry.job_id}</td><td>{new Date(entry.started_at ?? entry.created_at).toLocaleString("ru-RU")}</td>
              <td>{entry.status === "succeeded" ? "Завершено" : entry.status === "running" ? "Выполняется" : entry.status === "queued" ? "В очереди" : entry.status === "retrying" ? "Повторная попытка" : "Ошибка"}</td>
              <td>{entry.attempts}</td><td>{entry.message || "—"}</td></tr>)}</tbody>
          </table>}
      </div>
    </div>
  </>);
}

function StatusRow({ label, available }: { label: string; available: boolean }) {
  return <><dt>{label}</dt><dd><span className={`badge ${available ? "b-pos" : "b-neg"}`}>
    {available ? "Доступен" : "Недоступен"}</span></dd></>;
}
