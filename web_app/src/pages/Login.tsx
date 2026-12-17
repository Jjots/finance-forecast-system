import { FormEvent, useState } from "react";
import { ApiError, api, login } from "../api";
import { Brand } from "../ui";

export default function Login({ onDone }: { onDone: () => void }) {
  const [email, setEmail] = useState(""), [pw, setPw] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const [registering, setRegistering] = useState(false), [registered, setRegistered] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault(); setErr(""); setBusy(true);
    try {
      if (registering) {
        await api("/auth/register", { method: "POST", json: { email: email.trim(), password: pw } });
        setRegistering(false);
        setRegistered(true);
        setPw("");
      } else { await login(email.trim(), pw); onDone(); }
    } catch (x) {
      setErr(x instanceof ApiError ? x.message : "Не удалось выполнить запрос");
    } finally { setBusy(false); }
  }
  return (
    <main className="login-screen"><form className="card login" onSubmit={submit}>
      <Brand />
      <div><h1>{registering ? "Регистрация инвестора" : "Вход в систему"}</h1></div>
      <div className="field"><label htmlFor="e">Email</label><input id="e" type="email" placeholder="name@company.ru"
        required maxLength={200} value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" /></div>
      <div className="field">
        <label htmlFor="p">Пароль</label>
        <div className="login-password">
          <input id="p" type={showPassword ? "text" : "password"} required minLength={registering ? 8 : undefined} maxLength={200} value={pw}
            onChange={(e) => setPw(e.target.value)} autoComplete={registering ? "new-password" : "current-password"} />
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
      {registering && <p className="sub">Пароль от 8 символов.</p>}
      {registered && <p className="notice" role="status">Аккаунт создан. Войдите с новым паролем.</p>}
      <button className="primary" disabled={busy}>{registering ? "Зарегистрироваться" : "Войти"}</button>
      <button type="button" disabled={busy} onClick={() => {
        setRegistering(!registering); setRegistered(false); setErr(""); setPw(""); setShowPassword(false);
      }}>{registering ? "Вернуться ко входу" : "Создать аккаунт инвестора"}</button>
    </form></main>
  );
}
