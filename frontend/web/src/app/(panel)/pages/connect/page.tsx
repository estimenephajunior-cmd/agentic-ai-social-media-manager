"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { TopBar } from "@/components/TopBar";
import { apiPostJson } from "@/lib/api";

type DiscoveredPage = { page_id: string; page_name?: string | null };
type ConnectedPage = { id: number; page_id: string; page_name?: string | null };

function connectionError(cause: unknown, fallback: string, token: string) {
  if (!(cause instanceof Error)) return fallback;
  const payload = cause.message.match(/^API \d+: ([\s\S]*)$/)?.[1];
  if (!payload) return fallback;
  try {
    const { detail } = JSON.parse(payload) as { detail?: unknown };
    if (typeof detail !== "string") return fallback;
    return token ? detail.replaceAll(token, "[hidden]").slice(0, 500) : detail.slice(0, 500);
  } catch {
    return fallback;
  }
}

export default function ConnectPage() {
  const router = useRouter();
  const userId = Number(process.env.NEXT_PUBLIC_DEMO_USER_ID || 1);
  const [mode, setMode] = useState<"discover" | "manual">("discover");
  const [pageId, setPageId] = useState("");
  const [pageName, setPageName] = useState("");
  const [pageToken, setPageToken] = useState("");
  const [userToken, setUserToken] = useState("");
  const [discovered, setDiscovered] = useState<DiscoveredPage[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState<"discover" | "connect" | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");

  function switchMode(next: typeof mode) {
    setMode(next);
    setError("");
    setStatus("");
    setUserToken("");
    setPageToken("");
    setDiscovered([]);
    setSelected(new Set());
  }

  function openConnections() {
    setPageToken("");
    setUserToken("");
    router.push("/pages");
    router.refresh();
  }

  async function discover(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setStatus("");
    setDiscovered([]);
    setSelected(new Set());
    setBusy("discover");
    try {
      const { pages } = await apiPostJson<{ pages: DiscoveredPage[] }>("/pages/facebook/discover", {
        user_access_token: userToken.trim(),
      });
      setDiscovered(pages);
      setStatus(pages.length ? `${pages.length} Facebook Pages found. Select the Pages you want to connect.` : "No managed Pages were returned. Check the token and Page permissions.");
    } catch (cause) {
      setError(connectionError(cause, "Page discovery failed. Check the token and Page permissions.", userToken.trim()));
    } finally {
      setBusy(null);
    }
  }

  async function connectSelected() {
    if (!selected.size || busy) return;
    setError("");
    setStatus("");
    setBusy("connect");
    try {
      const { pages } = await apiPostJson<{ pages: ConnectedPage[] }>("/pages/facebook/connect-from-user-token", {
        user_id: userId,
        user_access_token: userToken.trim(),
        page_ids: [...selected],
      });
      if (pages.length) openConnections();
      else setError("Facebook did not return credentials for the selected Pages. Check the token and Page permissions.");
    } catch (cause) {
      setError(connectionError(cause, "Could not connect the selected Pages.", userToken.trim()));
    } finally {
      setBusy(null);
    }
  }

  async function connectManual(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setBusy("connect");
    try {
      await apiPostJson("/pages/connect", {
        user_id: userId,
        platform: "facebook",
        page_id: pageId.trim(),
        access_token: pageToken.trim(),
        page_name: pageName.trim() || null,
      });
      openConnections();
    } catch (cause) {
      setError(connectionError(cause, "Could not connect this Page.", pageToken.trim()));
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-6">
      <TopBar title="Connect Facebook Pages" right={<Link href="/pages" className="action">Back to connections</Link>} />
      <div className="panel max-w-2xl space-y-5" aria-busy={busy !== null}>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Connection method">
          <button type="button" className={`action ${mode === "discover" ? "action-primary" : ""}`} aria-pressed={mode === "discover"} disabled={!!busy} onClick={() => switchMode("discover")}>Discover Pages</button>
          <button type="button" className={`action ${mode === "manual" ? "action-primary" : ""}`} aria-pressed={mode === "manual"} disabled={!!busy} onClick={() => switchMode("manual")}>Connect manually</button>
        </div>
        {mode === "discover" ? (
          <>
            <form className="space-y-4" onSubmit={discover}>
              <label className="block text-sm">
                Facebook user access token
                <input type="password" className="field mt-2" value={userToken} required maxLength={8192} autoComplete="off" spellCheck={false} disabled={!!busy} onChange={(event) => {
                  setUserToken(event.target.value);
                  setDiscovered([]);
                  setSelected(new Set());
                  setStatus("");
                  setError("");
                }} />
              </label>
              <button className="action" disabled={!!busy || !userToken.trim()}>{busy === "discover" ? "Fetching Pages…" : "Fetch my Pages"}</button>
            </form>
            {discovered.length ? (
              <div className="space-y-4">
                <fieldset className="space-y-2" disabled={!!busy}>
                  <legend className="mb-2 text-sm font-medium">Managed Pages</legend>
                  {discovered.map((page) => (
                    <label key={page.page_id} className="flex min-h-11 items-center gap-3 rounded-lg border border-white/10 px-3 py-2 text-sm">
                      <input type="checkbox" checked={selected.has(page.page_id)} onChange={(event) => {
                        const checked = event.target.checked;
                        setSelected((current) => {
                          const next = new Set(current);
                          if (checked) next.add(page.page_id);
                          else next.delete(page.page_id);
                          return next;
                        });
                      }} />
                      <span className="min-w-0 break-words">{page.page_name || page.page_id}</span>
                    </label>
                  ))}
                </fieldset>
                <button type="button" className="action action-primary" disabled={!!busy || !selected.size} onClick={() => void connectSelected()}>{busy === "connect" ? "Connecting…" : "Connect selected Pages"}</button>
              </div>
            ) : null}
          </>
        ) : (
          <form className="space-y-4" onSubmit={connectManual}>
            <label className="block text-sm">Facebook Page ID<input className="field mt-2" value={pageId} onChange={(event) => setPageId(event.target.value.trim())} inputMode="numeric" pattern="[0-9]{1,32}" maxLength={32} required disabled={!!busy} /></label>
            <label className="block text-sm">Page access token<input type="password" className="field mt-2" value={pageToken} onChange={(event) => setPageToken(event.target.value)} autoComplete="off" spellCheck={false} maxLength={8192} required disabled={!!busy} /></label>
            <label className="block text-sm">Page name (optional)<input className="field mt-2" value={pageName} onChange={(event) => setPageName(event.target.value)} maxLength={255} disabled={!!busy} /></label>
            <button className="action action-primary" disabled={!!busy || !pageId.trim() || !pageToken.trim()}>{busy === "connect" ? "Connecting…" : "Connect Page"}</button>
          </form>
        )}
        {status ? <p role="status" className="text-sm text-white/65">{status}</p> : null}
        {error ? <p role="alert" className="break-words text-sm text-rose-200">{error}</p> : null}
        <p className="text-xs text-white/55">Reconnect a Page with a replacement access token to update its saved credentials.</p>
      </div>
    </div>
  );
}
