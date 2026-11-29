"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import { apiDeleteJson, apiGetJson, apiPostJson } from "@/lib/api";

type AgentRow = { id: number; name: string; page_id: number };
type TopicSource = { id: number; agent_id: number; kind: string; config: Record<string, unknown>; enabled: boolean; created_at: string };
type Topic = { id: number; agent_id: number; title: string; url?: string | null; status: string; published_at?: string | null; created_at: string };

export function TopicsClient() {
  const userId = Number(process.env.NEXT_PUBLIC_DEMO_USER_ID || 1);

  const [agents, setAgents] = useState<AgentRow[]>([]);
  const [agentId, setAgentId] = useState<string>("");

  const [sources, setSources] = useState<TopicSource[]>([]);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [selected, setSelected] = useState<Record<number, boolean>>({});

  const [rssUrl, setRssUrl] = useState("https://www.coindesk.com/arc/outboundfeeds/rss/");
  const [seedText, setSeedText] = useState("Risk management basics\nPosition sizing 101\nStop-loss myths\nHow to avoid overtrading");

  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const selectedAgent = useMemo(() => {
    const id = Number(agentId);
    return agents.find((a) => a.id === id) || null;
  }, [agents, agentId]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const list = await apiGetJson<AgentRow[]>(`/agents?user_id=${userId}`);
        if (cancelled) return;
        setAgents(list);
        if (list[0]) setAgentId(String(list[0].id));
      } catch {
        if (cancelled) return;
        setAgents([]);
        setAgentId("");
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [userId]);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    if (!agentId) return;
    setLoading(true);
    setErr(null);
    try {
      const [s, t] = await Promise.all([
        apiGetJson<TopicSource[]>(`/topics/sources?agent_id=${agentId}`, { signal }),
        apiGetJson<Topic[]>(`/topics?agent_id=${agentId}&limit=120`, { signal }),
      ]);
      if (signal?.aborted) return;
      setSources(s);
      setTopics(t);
    } catch (e: unknown) {
      if (signal?.aborted) return;
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to load topics");
      setSources([]);
      setTopics([]);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [agentId]);

  useEffect(() => {
    const request = new AbortController();
    const kickoff = window.setTimeout(() => void refresh(request.signal), 0);
    return () => {
      window.clearTimeout(kickoff);
      request.abort();
    };
  }, [refresh]);

  const visibleTopics = useMemo(() => topics.slice(0, 120), [topics]);
  const selectedCount = useMemo(
    () => Object.values(selected).filter(Boolean).length,
    [selected],
  );

  function clearSelection() {
    setSelected({});
  }

  function toggleOne(id: number) {
    setSelected((s) => ({ ...s, [id]: !s[id] }));
  }

  function selectAllVisible() {
    setSelected(() => Object.fromEntries(visibleTopics.map((t) => [t.id, true])));
  }

  async function deleteOne(id: number) {
    if (!agentId) return;
    if (!confirm("Delete this topic?")) return;
    setLoading(true);
    setErr(null);
    try {
      await apiDeleteJson(`/topics/${id}?agent_id=${agentId}`);
      setSelected((s) => {
        const next = { ...s };
        delete next[id];
        return next;
      });
      await refresh();
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to delete topic");
    } finally {
      setLoading(false);
    }
  }

  async function deleteSelected() {
    if (!agentId) return;
    const ids = Object.entries(selected)
      .filter(([, v]) => Boolean(v))
      .map(([k]) => Number(k))
      .filter((n) => Number.isFinite(n) && n > 0);
    if (!ids.length) return;
    if (!confirm(`Delete ${ids.length} selected topic(s)?`)) return;

    setLoading(true);
    setErr(null);
    try {
      await apiPostJson("/topics/bulk-delete", { agent_id: Number(agentId), topic_ids: ids });
      clearSelection();
      await refresh();
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to bulk delete topics");
    } finally {
      setLoading(false);
    }
  }

  async function addRss() {
    if (!agentId) return;
    setLoading(true);
    setErr(null);
    try {
      const raw = rssUrl.trim();
      // Auto-discover for common patterns (.xml, /feed, /rss, etc.) and for normal site URLs.
      const discovered = await apiPostJson<{ best_url?: string | null }>("/topics/rss/discover", { url: raw }).catch(
        () => null,
      );
      const bestUrl = (discovered && discovered.best_url ? String(discovered.best_url) : raw) || raw;

      await apiPostJson("/topics/sources", {
        agent_id: Number(agentId),
        kind: "rss",
        config: { url: bestUrl },
        enabled: true,
      });
      if (bestUrl && bestUrl !== raw) {
        setRssUrl(bestUrl);
      }
      await refresh();
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to add RSS source");
    } finally {
      setLoading(false);
    }
  }

  async function deleteSource(sourceId: number) {
    if (!agentId) return;
    if (!confirm("Delete this source? (Already-ingested topics will remain)")) return;
    setLoading(true);
    setErr(null);
    try {
      await apiDeleteJson(`/topics/sources/${sourceId}?agent_id=${agentId}`);
      await refresh();
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to delete source");
    } finally {
      setLoading(false);
    }
  }

  async function seedTopics() {
    if (!agentId) return;
    setLoading(true);
    setErr(null);
    try {
      const items = seedText
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean);
      await apiPostJson("/topics/seed", { agent_id: Number(agentId), topics: items });
      await refresh();
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to seed topics");
    } finally {
      setLoading(false);
    }
  }

  async function ingestRss() {
    if (!agentId) return;
    setLoading(true);
    setErr(null);
    try {
      await apiPostJson(`/topics/ingest/rss?agent_id=${agentId}`, {});
      await refresh();
    } catch (e: unknown) {
      const msg =
        e && typeof e === "object" && "message" in e
          ? String((e as { message: unknown }).message)
          : null;
      setErr(msg || "Failed to ingest RSS");
    } finally {
      setLoading(false);
    }
  }

  const newCount = topics.filter((t) => t.status === "new").length;

  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[420px_1fr]">
      <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
        <div className="text-sm text-white/65">Topic Sources</div>

        <div className="mt-4 space-y-3">
          <label className="block text-xs text-white/60">
            Agent
            <select
              value={agentId}
              onChange={(e) => setAgentId(e.target.value)}
              className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
            >
              {agents.map((a) => (
                <option key={a.id} value={String(a.id)}>
                  {a.name} (#{a.id})
                </option>
              ))}
              {agents.length === 0 ? <option value="">No agents yet</option> : null}
            </select>
          </label>

          <div className="rounded-xl border border-white/10 bg-black/20 p-3">
            <div className="text-xs text-white/60">Seed topics (one per line)</div>
            <textarea
              value={seedText}
              onChange={(e) => setSeedText(e.target.value)}
              rows={6}
              className="mt-2 w-full resize-none rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
            />
            <button
              type="button"
              onClick={seedTopics}
              disabled={loading || !agentId}
              className="mt-3 w-full rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm font-medium text-white/85 hover:bg-white/10 disabled:opacity-60"
            >
              Seed Topics
            </button>
          </div>

          <div className="rounded-xl border border-white/10 bg-black/20 p-3">
            <div className="text-xs text-white/60">RSS feed URL</div>
            <input
              value={rssUrl}
              onChange={(e) => setRssUrl(e.target.value)}
              className="mt-2 w-full rounded-xl border border-white/10 bg-black/30 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
            />
            <div className="mt-3 grid grid-cols-1 gap-2 md:grid-cols-2">
              <button
                type="button"
                onClick={addRss}
                disabled={loading || !agentId}
                className="rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm font-medium text-white/85 hover:bg-white/10 disabled:opacity-60"
              >
                Add RSS Source
              </button>
              <button
                type="button"
                onClick={ingestRss}
                disabled={loading || !agentId}
                className="rounded-xl border border-emerald-300/20 bg-emerald-300/10 px-4 py-2 text-sm font-medium text-emerald-50 hover:bg-emerald-300/15 disabled:opacity-60"
              >
                Ingest Now
              </button>
            </div>
          </div>

          <div className="rounded-xl border border-white/10 bg-black/20 p-3">
            <div className="flex items-center justify-between gap-2">
              <div className="text-xs text-white/60">Sources ({sources.length})</div>
              <button
                type="button"
                onClick={() => void refresh()}
                disabled={loading || !agentId}
                className="rounded-lg border border-white/10 bg-white/5 px-2 py-1 text-[11px] text-white/75 hover:bg-white/10 disabled:opacity-60"
              >
                Refresh
              </button>
            </div>
            {sources.length ? (
              <div className="mt-2 space-y-2">
                {sources.map((s) => {
                  const url = String((s.config || {})["url"] || "");
                  return (
                    <div
                      key={s.id}
                      className="rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-xs text-white/75"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="text-[11px] text-white/55">
                            #{s.id} · {s.kind} {s.enabled ? "" : "(disabled)"}
                          </div>
                          {url ? (
                            <div className="mt-1 truncate font-mono text-[11px] text-white/55">
                              {url}
                            </div>
                          ) : (
                            <div className="mt-1 text-[11px] text-white/45">No URL</div>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={() => deleteSource(s.id)}
                          disabled={loading || !agentId}
                          className="shrink-0 rounded-lg border border-rose-300/20 bg-rose-300/10 px-2 py-1 text-[11px] text-rose-50 hover:bg-rose-300/15 disabled:opacity-60"
                        >
                          Delete
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="mt-2 text-[11px] text-white/50">No sources yet. Add an RSS feed above.</div>
            )}
          </div>

          {err ? <div className="text-xs text-rose-200">{err}</div> : null}
          <div className="text-xs text-white/50">
            Selected: {selectedAgent ? selectedAgent.name : "-"} | Sources: {sources.length} | New topics: {newCount}
          </div>

          {/* Refresh button moved into Sources card above */}
        </div>
      </div>

      <div className="rounded-2xl border border-white/10 bg-white/5">
        <div className="flex items-center justify-between gap-4 border-b border-white/10 px-5 py-4 text-sm text-white/70">
          <div className="flex items-center gap-3">
            <span>Topics ({topics.length})</span>
            <span className="text-xs text-white/50">new: {newCount}</span>
            {selectedCount ? <span className="text-xs text-white/50">selected: {selectedCount}</span> : null}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={selectAllVisible}
              disabled={loading || !agentId || visibleTopics.length === 0}
              className="rounded-lg border border-white/10 bg-white/5 px-2 py-1 text-[11px] text-white/75 hover:bg-white/10 disabled:opacity-60"
            >
              Select all
            </button>
            <button
              type="button"
              onClick={clearSelection}
              disabled={loading || selectedCount === 0}
              className="rounded-lg border border-white/10 bg-white/5 px-2 py-1 text-[11px] text-white/75 hover:bg-white/10 disabled:opacity-60"
            >
              Clear
            </button>
            <button
              type="button"
              onClick={deleteSelected}
              disabled={loading || !agentId || selectedCount === 0}
              className="rounded-lg border border-rose-300/20 bg-rose-300/10 px-2 py-1 text-[11px] text-rose-50 hover:bg-rose-300/15 disabled:opacity-60"
            >
              Delete selected
            </button>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-[1040px] w-full text-left text-sm">
            <thead className="text-xs text-white/55">
              <tr>
                <th className="px-5 py-3 font-medium">Sel</th>
                <th className="px-5 py-3 font-medium">Title</th>
                <th className="px-5 py-3 font-medium">Status</th>
                <th className="px-5 py-3 font-medium">Published</th>
                <th className="px-5 py-3 font-medium">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {visibleTopics.map((t) => (
                <tr key={t.id} className="text-white/80">
                  <td className="px-5 py-4">
                    <input
                      type="checkbox"
                      checked={Boolean(selected[t.id])}
                      onChange={() => toggleOne(t.id)}
                    />
                  </td>
                  <td className="px-5 py-4">
                    <div className="max-w-[700px] text-sm text-white/85">{t.title}</div>
                    {t.url ? (
                      <div className="mt-1 truncate font-mono text-[11px] text-white/45">
                        {t.url}
                      </div>
                    ) : null}
                  </td>
                  <td className="px-5 py-4 text-xs text-white/65">{t.status}</td>
                  <td className="px-5 py-4 text-xs text-white/65">
                    {t.published_at ? new Date(t.published_at).toLocaleString() : "-"}
                  </td>
                  <td className="px-5 py-4">
                    <button
                      type="button"
                      onClick={() => deleteOne(t.id)}
                      disabled={loading || !agentId}
                      className="rounded-lg border border-rose-300/20 bg-rose-300/10 px-2 py-1 text-[11px] text-rose-50 hover:bg-rose-300/15 disabled:opacity-60"
                    >
                      Delete
                    </button>
                  </td>
                </tr>
              ))}
              {topics.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-5 py-10 text-sm text-white/60">
                    No topics yet. Seed topics or add an RSS feed, then ingest.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
