"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { apiPostJson, clearSessionCache } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setBusy(true); setError(null);
    try {
      await apiPostJson("/auth/login", { email: data.get("email"), password: data.get("password"), code: data.get("code") || "" });
      clearSessionCache();
      router.replace("/dashboard"); router.refresh();
    } catch {
      setError("Sign-in failed. Check your credentials and authenticator code, or try again shortly.");
    } finally { setBusy(false); }
  }

  return <main className="flex min-h-screen items-center justify-center bg-slate-950 px-5 text-white">
    <form onSubmit={submit} className="w-full max-w-sm space-y-5 rounded-2xl border border-white/10 bg-white/5 p-7">
      <h1 className="text-2xl font-semibold">Sign in</h1>
      <label className="block text-sm">Email<input name="email" type="email" autoComplete="username" required className="mt-2 w-full rounded-lg bg-black/30 p-3" /></label>
      <label className="block text-sm">Password<input name="password" type="password" autoComplete="current-password" required className="mt-2 w-full rounded-lg bg-black/30 p-3" /></label>
      <label className="block text-sm">Authenticator or recovery code (if enabled)<input name="code" type="text" autoComplete="one-time-code" maxLength={64} className="mt-2 w-full rounded-lg bg-black/30 p-3" /></label>
      {error && <p role="alert" className="text-sm text-rose-200">{error}</p>}
      <button disabled={busy} className="w-full rounded-lg bg-emerald-400 p-3 font-medium text-slate-950 disabled:opacity-50">{busy ? "Signing in…" : "Sign in"}</button>
    </form>
  </main>;
}
