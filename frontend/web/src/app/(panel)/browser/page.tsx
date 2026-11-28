"use client";

import { useEffect, useMemo, useState } from "react";

import { TopBar } from "@/components/TopBar";
import { apiBaseUrl, apiGetJson, apiPostJson } from "@/lib/api";

type AgentRow = { id: number; name: string; page_id: number };

type CaptureResponse = {
  agent_id: number;
  url: string;
  media_url: string;
  rel_path: string;
};

function toAbsoluteUrl(maybeUrl: string) {
  if (!maybeUrl) return "";
  if (maybeUrl.startsWith("http://") || maybeUrl.startsWith("https://")) return maybeUrl;
  if (maybeUrl.startsWith("/")) return `${apiBaseUrl()}${maybeUrl}`;
  return maybeUrl;
}

export default function BrowserCapturePage() {
  const userId = Number(process.env.NEXT_PUBLIC_DEMO_USER_ID || 1);
  const [agents, setAgents] = useState<AgentRow[]>([]);
  const [agentId, setAgentId] = useState<string>("");

  const [url, setUrl] = useState<string>("https://example.com");
  const [fullPage, setFullPage] = useState(true);
  const [loading, setLoading] = useState(false);
  const [out, setOut] = useState<CaptureResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const selectedAgent = useMemo(() => {
    const id = Number(agentId);
    return agents.find((a) => a.id === id) || null;
  }, [agents, agentId]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const a = await apiGetJson<AgentRow[]>(`/agents?user_id=${userId}`);
        if (cancelled) return;
        setAgents(a);
        if (a[0]) setAgentId(String(a[0].id));
      } catch {
        if (cancelled) return;
        setAgents([]);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [userId]);

  async function capture() {
    setErr(null);
    setOut(null);
    if (!agentId) {
      setErr("Select an agent first.");
      return;
    }
    if (!url.trim()) {
      setErr("URL is required.");
      return;
    }
    setLoading(true);
    try {
      const res = await apiPostJson<CaptureResponse>("/browser/capture", {
        agent_id: Number(agentId),
        url: url.trim(),
        full_page: fullPage,
      });
      setOut(res);
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Capture failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-7">
      <TopBar title="Browser Capture" />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[420px_1fr]">
        <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
          <div className="text-sm text-white/65">Capture Settings</div>
          <div className="mt-4 space-y-3">
            <label className="block text-xs text-white/60">
              Agent
              <select
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
              >
                {agents.length ? (
                  agents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name} (#{a.id})
                    </option>
                  ))
                ) : (
                  <option value="">No agents yet</option>
                )}
              </select>
            </label>

            <label className="block text-xs text-white/60">
              URL
              <input
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                placeholder="https://www.facebook.com/..."
              />
            </label>

            <label className="flex items-center gap-2 text-xs text-white/70">
              <input
                type="checkbox"
                checked={fullPage}
                onChange={(e) => setFullPage(e.target.checked)}
                className="h-4 w-4 rounded border-white/20 bg-black/20"
              />
              Full page screenshot
            </label>

            {err ? <div className="text-xs text-rose-200">{err}</div> : null}

            <button
              type="button"
              onClick={capture}
              disabled={loading}
              className={[
                "w-full rounded-xl px-4 py-2 text-sm font-medium transition",
                "border border-white/10 bg-white/5 hover:bg-white/10",
                loading ? "opacity-70" : "",
              ].join(" ")}
            >
              {loading ? "Capturing..." : "Capture Screenshot"}
            </button>

            <div className="rounded-xl border border-white/10 bg-black/20 p-3 text-xs text-white/65">
              This uses Playwright to navigate and screenshot URLs for previews/audits. It does not automate likes,
              follows, or comments.
            </div>
          </div>
        </div>

        <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
          <div className="text-sm text-white/65">Result</div>
          <div className="mt-4">
            {out ? (
              <div className="space-y-3">
                <div className="text-sm text-white/75">
                  Agent: <span className="text-white">{selectedAgent?.name || out.agent_id}</span>
                </div>
                <div className="truncate text-xs text-white/60">{out.url}</div>
                <a
                  href={toAbsoluteUrl(out.media_url)}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center justify-center rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm font-medium transition hover:bg-white/10"
                >
                  Open Screenshot
                </a>
                <div className="overflow-hidden rounded-xl border border-white/10 bg-black/30">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={toAbsoluteUrl(out.media_url)} alt="Capture" className="h-auto w-full" />
                </div>
              </div>
            ) : (
              <div className="rounded-xl border border-white/10 bg-black/20 p-4 text-sm text-white/70">
                No capture yet.
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

