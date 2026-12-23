import { useState, type FormEvent } from "react";
import { api } from "../api";
import type { Session } from "../types";

export function LoginPage({ onLogin }: { onLogin: (s: Session) => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setBusy(true); setError("");
    try { onLogin(await api.login(String(f.get("email")), String(f.get("password")))); }
    catch (err) { setError((err as Error).message); setBusy(false); }
  }
  return (
    <main className="login"><form onSubmit={submit} className="card form"><h1>Sign in to Earshot</h1>
      <label>Email<input name="email" type="email" autoComplete="username" required /></label>
      <label>Password<input name="password" type="password" autoComplete="current-password" required /></label>
      {error && <p className="error" role="alert">{error}</p>}
      <button type="submit" className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button></form></main>
  );
}
