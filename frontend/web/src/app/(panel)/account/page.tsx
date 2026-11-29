"use client";

import { FormEvent, useEffect, useState } from "react";
import { apiDeleteJson, apiGetJson, apiPatchJson, apiPostJson, clearSessionCache } from "@/lib/api";

type Settings = {
  timezone: string; daily_text_limit: number; daily_image_limit: number;
  daily_text_used: number; daily_image_used: number; totp_enabled: boolean;
};
type Session = { id: string; label: string; created_at: string; expires_at: string; current: boolean };
type SecurityEvent = { id: number; event_type: string; created_at: string };

const input = "mt-2 min-h-11 w-full rounded-lg border border-white/15 bg-black/25 px-3";
const action = "min-h-11 rounded-lg bg-emerald-400 px-4 font-semibold text-slate-950 disabled:opacity-50";
const secondary = "min-h-11 rounded-lg border border-white/20 px-4 disabled:opacity-50";
const card = "min-w-0 space-y-4 rounded-2xl border border-white/10 bg-white/5 p-4 sm:p-6";

async function loadAccount() {
  const [settings, sessions, events] = await Promise.all([
    apiGetJson<Settings>("/account"),
    apiGetJson<{ items: Session[] }>("/account/sessions"),
    apiGetJson<{ items: SecurityEvent[] }>("/account/security-events"),
  ]);
  return { settings, sessions: sessions.items, events: events.items };
}

function displayError(error: unknown) {
  if (!(error instanceof Error)) return "The request failed. Try again.";
  const start = error.message.indexOf("{");
  if (start >= 0) {
    try {
      const body: { detail?: unknown } = JSON.parse(error.message.slice(start));
      if (typeof body.detail === "string") return body.detail;
    } catch { /* Fall back to a short error. */ }
  }
  return "The request failed. Check your inputs and try again.";
}

function dateLabel(value: string, timeZone: string) {
  const absolute = /(?:Z|[+-]\d\d:\d\d)$/.test(value) ? value : `${value}Z`;
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short", timeZone }).format(new Date(absolute));
}

export default function AccountPage() {
  const [data, setData] = useState<Awaited<ReturnType<typeof loadAccount>> | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [setup, setSetup] = useState<{ secret: string; uri: string } | null>(null);
  const [recovery, setRecovery] = useState<string[]>([]);

  useEffect(() => {
    let mounted = true;
    loadAccount().then(value => { if (mounted) setData(value); }).catch(err => { if (mounted) setError(displayError(err)); });
    return () => { mounted = false; };
  }, []);

  async function run(work: () => Promise<unknown>, message: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await work();
      setData(await loadAccount());
      setNotice(message);
      return true;
    } catch (err) {
      setError(displayError(err));
      return false;
    } finally { setBusy(false); }
  }

  function saveSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    void run(async () => {
      await apiPatchJson("/account", {
        timezone: fields.get("timezone"), daily_text_limit: Number(fields.get("daily_text_limit")),
        daily_image_limit: Number(fields.get("daily_image_limit")),
      });
      clearSessionCache();
    }, "Account preferences saved.");
  }

  async function savePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const ok = await run(() => apiPostJson("/account/password", {
      password: fields.get("password"), new_password: fields.get("new_password"), code: fields.get("code") || "",
    }), "Password changed. Your other sessions have been signed out.");
    if (ok) form.reset();
  }

  async function changeAuthenticator(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    const body = { password: fields.get("password"), code: fields.get("code") || "" };
    if (data?.settings.totp_enabled) {
      if (await run(() => apiPostJson("/account/totp/disable", body), "Authenticator disabled.")) {
        setRecovery([]);
        form.reset();
      }
    } else if (setup) {
      if (await run(async () => {
        const result = await apiPostJson<{ recovery_codes: string[] }>("/account/totp/confirm", body);
        setRecovery(result.recovery_codes);
        setSetup(null);
      }, "Authenticator enabled. Save the recovery codes below.")) form.reset();
    } else {
      if (await run(async () => setSetup(await apiPostJson<{ secret: string; uri: string }>("/account/totp/setup", body)), "Add the setup key to your authenticator.")) form.reset();
    }
  }

  return <div className="min-w-0 space-y-5">
    <h1 className="text-2xl font-semibold">Account</h1>
    {notice && <p className="rounded-lg bg-emerald-400/10 p-3 text-sm text-emerald-200" role="status">{notice}</p>}
    {error && <p className="rounded-lg bg-rose-400/10 p-3 text-sm text-rose-200" role="alert">{error}</p>}
    {!data ? <div className={card}>{error ? <button className={secondary} onClick={() => void run(async () => {}, "Account loaded.")}>Retry</button> : <p role="status">Loading account settings…</p>}</div> : <>
      <div className="grid gap-4 lg:grid-cols-2">
        <form onSubmit={saveSettings} className={card}>
          <h2 className="text-lg font-semibold">Timezone and usage</h2>
          <label className="block text-sm">Account timezone<input name="timezone" className={input} defaultValue={data.settings.timezone} required spellCheck={false} maxLength={64} list="suggested-zones" /></label>
          <datalist id="suggested-zones">{["America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "UTC", "Europe/London", "Europe/Paris", "Asia/Tokyo", "Australia/Sydney"].map(zone => <option key={zone} value={zone} />)}</datalist>
          <p className="text-sm text-white/65">Use an IANA timezone such as America/New_York. Daily limits reset at local midnight.</p>
          <p className="text-sm text-white/75">Used today: {data.settings.daily_text_used} text requests and {data.settings.daily_image_used} images.</p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="text-sm">Text generations per day<input name="daily_text_limit" className={input} type="number" min={0} max={10000} defaultValue={data.settings.daily_text_limit} required /></label>
            <label className="text-sm">Images per day<input name="daily_image_limit" className={input} type="number" min={0} max={1000} defaultValue={data.settings.daily_image_limit} required /></label>
          </div>
          <button disabled={busy} className={action}>Save preferences</button>
        </form>
        <form onSubmit={savePassword} className={card}>
          <h2 className="text-lg font-semibold">Change password</h2>
          <label className="block text-sm">Current password<input name="password" type="password" autoComplete="current-password" required className={input} /></label>
          <label className="block text-sm">New password<input name="new_password" type="password" autoComplete="new-password" minLength={12} maxLength={1024} required className={input} /></label>
          {data.settings.totp_enabled && <label className="block text-sm">Authenticator or recovery code<input name="code" autoComplete="one-time-code" required className={input} /></label>}
          <button disabled={busy} className={action}>Change password</button>
        </form>
      </div>
      <form onSubmit={changeAuthenticator} className={card}>
        <h2 className="text-lg font-semibold">Two-step verification</h2>
        <p className="text-sm text-white/65">{data.settings.totp_enabled ? "Your account uses an authenticator code at sign-in." : "Use an authenticator app to require a code at sign-in."}</p>
        {setup && <div className="rounded-xl bg-black/20 p-3 text-sm">Enter this key in your authenticator app, then enter its six-digit code.<code className="mt-2 block break-all rounded bg-black/30 p-2">{setup.secret}</code></div>}
        {recovery.length > 0 && <div className="rounded-xl bg-amber-400/10 p-3 text-sm text-amber-100">
          <p>Save these single-use recovery codes somewhere private. You can see them here only once.</p>
          <ul className="my-3 grid gap-2 sm:grid-cols-2">{recovery.map(code => <li key={code}><code>{code}</code></li>)}</ul>
          <button type="button" className={secondary} onClick={() => setRecovery([])}>Hide codes</button>
        </div>}
        <label className="block max-w-md text-sm">Current password<input name="password" type="password" autoComplete="current-password" required className={input} /></label>
        {(setup || data.settings.totp_enabled) && <label className="block max-w-md text-sm">{setup ? "Authenticator code" : "Authenticator or recovery code"}<input name="code" autoComplete="one-time-code" required className={input} /></label>}
        <button disabled={busy} className={action}>{data.settings.totp_enabled ? "Disable authenticator" : setup ? "Confirm authenticator" : "Set up authenticator"}</button>
      </form>
      <section className={card} aria-labelledby="sessions-heading">
        <h2 id="sessions-heading" className="text-lg font-semibold">Active sessions</h2>
        <ul className="divide-y divide-white/10">{data.sessions.map(session => <li key={session.id} className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="min-w-0"><p className="break-words text-sm">{session.current ? "This session" : session.label || "Other session"}</p><p className="text-sm text-white/65">Expires {dateLabel(session.expires_at, data.settings.timezone)}</p></div>
          {!session.current && <button className={secondary} disabled={busy} onClick={() => void run(() => apiDeleteJson(`/account/sessions/${session.id}`), "Session revoked.")}>Revoke session</button>}
        </li>)}</ul>
      </section>
      <section className={card} aria-labelledby="security-heading">
        <h2 id="security-heading" className="text-lg font-semibold">Recent security activity</h2>
        {data.events.length ? <ul className="divide-y divide-white/10">{data.events.slice(0, 12).map(event => <li key={event.id} className="flex flex-wrap justify-between gap-2 py-2 text-sm"><span className="capitalize">{event.event_type.replaceAll("_", " ")}</span><time className="text-white/65" dateTime={event.created_at}>{dateLabel(event.created_at, data.settings.timezone)}</time></li>)}</ul> : <p className="text-sm text-white/65">No security events yet.</p>}
      </section>
    </>}
  </div>;
}
