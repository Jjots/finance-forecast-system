import { FormEvent, useState } from "react";
import { ApiError, login } from "../api";
import { Brand } from "../ui";

export default function Login({ onDone }: { onDone: () => void }) {
  const [email, setEmail] = useState(""), [pw, setPw] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(""); setBusy(true);
    try { await login(email, pw); onDone(); } catch (x) { setErr(x instanceof ApiError ? x.message : "Ошибка входа"); } finally { setBusy(false); }
  }
  return (
    <main className="login-screen"><form className="card login" onSubmit={submit}>
      <Brand />
      <div><h1>Вход в систему</h1><p className="sub">Введите email и пароль, чтобы продолжить.</p></div>
      <div className="field"><label htmlFor="e">Email</label><input id="e" type="email" placeholder="name@company.ru"
        required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" /></div>
      <div className="field">
        <label htmlFor="p">Пароль</label>
        <div className="login-password">
          <input id="p" type={showPassword ? "text" : "password"} required value={pw}
            onChange={(e) => setPw(e.target.value)} autoComplete="current-password" />
          <button type="button" aria-controls="p" aria-label={showPassword ? "Скрыть пароль" : "Показать пароль"}
            onClick={() => setShowPassword((visible) => !visible)}>
            <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
              strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
              <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7Z" />
              <circle cx="12" cy="12" r="3" />
              {showPassword && <path d="m4 4 16 16" />}
            </svg>
          </button>
        </div>
      </div>
      {err && <p className="login-error err" role="alert">{err}</p>}
      <button className="primary" disabled={busy}>{busy ? "Вход…" : "Войти"}</button>
    </form></main>
  );
}
