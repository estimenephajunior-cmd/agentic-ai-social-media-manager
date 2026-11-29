"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { apiGetJson, apiPostJson } from "@/lib/api";
import { dateRange, formatWhen } from "@/lib/display-time";

type Entry = {
  id: string;
  kind: string;
  status: string;
  label: string;
  detail?: string | null;
  created_at: string | null;
  agent_name?: string | null;
  page_name?: string | null;
  target_id?: string | null;
  acknowledged?: boolean;
};
type Recommendation = {
  content_type: string;
  sample_size: number;
  avg_engagement_rate: number;
  recommendation: string;
};
type FilterOptions = { pages: { id: number; name: string }[]; agents: { id: number; name: string; page_id: number }[] };
const emptyFilters = { page: "", agent: "", kind: "", status: "", from: "", through: "" };
const eventTypes = {
  post: "Post delivery", reply: "Comment reply", reply_attempt: "Reply attempt", job: "Generation job",
  action: "Agent action", security: "Account security", credential: "Page connection", worker: "Worker health",
};
const statuses = ["draft", "pending", "review", "scheduled", "queued", "running", "publishing", "sending", "published", "replied", "succeeded", "completed", "failed", "uncertain", "overdue", "stalled", "stale", "reconnect", "canceled", "skipped", "reconciled", "recorded"];
const postStatuses = ["draft", "scheduled", "queued", "publishing", "published", "failed", "uncertain", "canceled"];
const pageSize = 30;

function destination(entry: Entry) {
  if (entry.kind === "job" && entry.target_id) return { label: "View job", href: "/activity/jobs/" + encodeURIComponent(entry.target_id) };
  if (entry.kind === "post" && entry.target_id) return { label: "Open post", href: "/studio?post=" + encodeURIComponent(entry.target_id) + "#saved" };
  if (entry.kind === "reply" || entry.kind === "reply_attempt") return { label: "Open Comments", href: "/comments?status=" + encodeURIComponent(entry.status) };
  if (entry.kind === "security") return { label: "Account security", href: "/account" };
  if (entry.kind === "credential") return { label: "Reconnect Page", href: "/pages/connect" };
  return null;
}

function EventCard({ entry, zone, action }: { entry: Entry; zone: string; action?: React.ReactNode }) {
  const link = destination(entry);
  const context = [entry.agent_name, entry.page_name, entry.created_at ? formatWhen(entry.created_at, zone) : null].filter(Boolean).join(" · ");
  return (
    <article className="panel space-y-3">
      <div className="flex flex-wrap justify-between gap-2">
        <h3 className="break-words font-medium">{entry.label.replaceAll("_", " ")}</h3>
        <span className="status-pill">{entry.status}</span>
      </div>
      {entry.detail ? <p className="break-words text-sm text-white/65">{entry.detail}</p> : null}
      {context ? <p className="text-xs text-white/50">{context}</p> : null}
      {link || action ? (
        <div className="flex flex-wrap gap-2">
          {link ? <Link className="action" href={link.href}>{link.label}</Link> : null}
          {action}
        </div>
      ) : null}
    </article>
  );
}

export function ActivityClient({ zone }: { zone: string }) {
  const [items, setItems] = useState<Entry[]>([]);
  const [alerts, setAlerts] = useState<Entry[]>([]);
  const [recommendations, setRecommendations] = useState<Recommendation[]>([]);
  const [recommendationDays, setRecommendationDays] = useState(30);
  const [options, setOptions] = useState<FilterOptions>({ pages: [], agents: [] });
  const [filters, setFilters] = useState(emptyFilters);
  const [activityQuery, setActivityQuery] = useState("");
  const [scopeQuery, setScopeQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [offset, setOffset] = useState(0);
  const [from, setFrom] = useState("");
  const [through, setThrough] = useState("");
  const [reportStatus, setReportStatus] = useState("");
  const [exporting, setExporting] = useState(false);
  const [acknowledging, setAcknowledging] = useState<string | null>(null);
  const request = useRef<AbortController>(null);

  useEffect(() => {
    const controller = new AbortController();
    apiGetJson<FilterOptions>("/operations/filters", { signal: controller.signal })
      .then((choices) => { if (!controller.signal.aborted) setOptions(choices); })
      .catch(() => { if (!controller.signal.aborted) setError("Could not load Page and agent choices."); });
    return () => controller.abort();
  }, []);

  const load = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    const options = { signal: controller.signal };
    const query = new URLSearchParams(activityQuery);
    query.set("offset", String(offset));
    query.set("limit", String(pageSize));
    const alertQuery = new URLSearchParams(activityQuery);
    alertQuery.set("unacknowledged_only", "true");
    setLoading(true);
    try {
      const [activity, warnings, insights] = await Promise.all([
        apiGetJson<{ items: Entry[] }>("/operations/activity?" + query, options),
        apiGetJson<{ items: Entry[] }>("/operations/alerts?" + alertQuery, options),
        apiGetJson<{ items: Recommendation[]; days: number }>("/operations/recommendations?" + scopeQuery, options),
      ]);
      if (!controller.signal.aborted) {
        setItems(activity.items);
        setAlerts(warnings.items);
        setRecommendations(insights.items);
        setRecommendationDays(insights.days);
        setError("");
      }
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "Could not load activity.");
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [activityQuery, offset, scopeQuery]);

  useEffect(() => {
    const kickoff = window.setTimeout(() => void load(), 0);
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, 15000);
    return () => {
      request.current?.abort();
      window.clearTimeout(kickoff);
      window.clearInterval(timer);
    };
  }, [load]);

  async function acknowledge(id: string) {
    setAcknowledging(id);
    setError("");
    try {
      await apiPostJson("/operations/alerts/" + encodeURIComponent(id) + "/acknowledge", {});
      setNotice("Alert acknowledged.");
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not acknowledge alert.");
    } finally {
      setAcknowledging(null);
    }
  }

  async function exportCsv() {
    setExporting(true);
    setError("");
    try {
      const params = new URLSearchParams(dateRange(from, through, zone));
      for (const [key, value] of new URLSearchParams(scopeQuery)) params.set(key, value);
      if (reportStatus) params.set("status", reportStatus);
      params.set("include_metadata", "true");
      const response = await fetch("/api/backend/operations/export.csv?" + params, { cache: "no-store" });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(typeof body?.detail === "string" ? body.detail : "Could not export performance.");
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "social-manager-posts.csv";
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setNotice("CSV downloaded.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not export performance.");
    } finally {
      setExporting(false);
    }
  }

  function applyFilters() {
    setError("");
    try {
      const scope = new URLSearchParams();
      if (filters.page) scope.set("page_id", filters.page);
      if (filters.agent) scope.set("agent_id", filters.agent);
      const query = new URLSearchParams(scope);
      if (filters.kind) query.set("kind", filters.kind);
      if (filters.status) query.set("status", filters.status);
      for (const [key, value] of Object.entries(dateRange(filters.from, filters.through, zone))) {
        query.set(key, value);
      }
      setOffset(0);
      setScopeQuery(scope.toString());
      setActivityQuery(query.toString());
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Check the activity date range.");
    }
  }

  const currentAlerts = alerts.filter((entry) => !entry.acknowledged);
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-white/60">Times shown in {zone}.</p>
        <button className="action" disabled={loading} onClick={() => void load()}>Refresh</button>
      </div>
      {error ? <p role="alert" className="panel text-sm text-rose-200">{error}</p> : null}
      {notice ? <p role="status" className="text-sm text-emerald-100">{notice}</p> : null}
      <form className="panel space-y-3" aria-labelledby="activity-filters-heading" onSubmit={(event) => {
        event.preventDefault();
        applyFilters();
      }}>
        <h2 id="activity-filters-heading" className="font-semibold">Activity filters</h2>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          <label className="text-sm">Page
            <select className="field mt-1" value={filters.page} onChange={(event) => setFilters({ ...filters, page: event.target.value, agent: "" })}>
              <option value="">All Pages</option>
              {options.pages.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
            </select>
          </label>
          <label className="text-sm">Agent
            <select className="field mt-1" value={filters.agent} onChange={(event) => setFilters({ ...filters, agent: event.target.value })}>
              <option value="">All agents</option>
              {options.agents.filter((option) => !filters.page || String(option.page_id) === filters.page).map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
            </select>
          </label>
          <label className="text-sm">Event type
            <select className="field mt-1" value={filters.kind} onChange={(event) => setFilters({ ...filters, kind: event.target.value })}>
              <option value="">All events</option>
              {Object.entries(eventTypes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select>
          </label>
          <label className="text-sm">Status
            <select className="field mt-1" value={filters.status} onChange={(event) => setFilters({ ...filters, status: event.target.value })}>
              <option value="">All statuses</option>
              {statuses.map((status) => <option key={status} value={status}>{status.replaceAll("_", " ")}</option>)}
            </select>
          </label>
          <label className="text-sm">Activity from<input className="field mt-1" type="date" value={filters.from} onChange={(event) => setFilters({ ...filters, from: event.target.value })} /></label>
          <label className="text-sm">Activity through<input className="field mt-1" type="date" value={filters.through} onChange={(event) => setFilters({ ...filters, through: event.target.value })} /></label>
        </div>
        <div className="flex flex-wrap gap-2">
          <button className="action action-primary">Apply filters</button>
          <button className="action" type="button" onClick={() => {
            setFilters(emptyFilters);
            setActivityQuery("");
            setScopeQuery("");
            setOffset(0);
            setError("");
          }}>Clear filters</button>
        </div>
        <p className="text-xs text-white/60">Recommendations and exports use the selected Page and agent.</p>
      </form>
      <section aria-labelledby="alerts-heading" className="space-y-3">
        <h2 id="alerts-heading" className="text-lg font-semibold">Needs attention</h2>
        {currentAlerts.length ? currentAlerts.map((entry) => (
          <EventCard key={entry.id} entry={entry} zone={zone} action={
            <button className="action" disabled={acknowledging !== null} onClick={() => void acknowledge(entry.id)}>Acknowledge alert</button>
          } />
        )) : <p className="panel text-sm text-white/65">{loading ? "Loading alerts…" : "No unacknowledged alerts."}</p>}
      </section>
      <section aria-labelledby="activity-heading" className="space-y-3">
        <h2 id="activity-heading" className="text-lg font-semibold">Recent activity</h2>
        {items.length ? <ol className="space-y-3">
          {items.map((entry) => <li key={entry.id}><EventCard entry={entry} zone={zone} /></li>)}
        </ol> : <p role="status" className="panel text-sm text-white/65">{loading ? "Loading activity…" : "No activity recorded yet."}</p>}
        <div className="flex justify-between gap-3">
          <button className="action" disabled={!offset || loading} onClick={() => setOffset(Math.max(0, offset - pageSize))}>Previous</button>
          <span className="self-center text-xs text-white/60">Page {offset / pageSize + 1}</span>
          <button className="action" disabled={items.length < pageSize || loading} onClick={() => setOffset(offset + pageSize)}>Next</button>
        </div>
      </section>
      <section className="space-y-3" aria-labelledby="recommendations-heading">
        <h2 className="text-lg font-semibold" id="recommendations-heading">Content recommendations</h2>
        {recommendations.length ? <div className="grid gap-3 sm:grid-cols-2">
          {recommendations.map((item) => (
            <article className="panel" key={item.content_type}>
              <h3 className="font-medium">{item.content_type.replaceAll("_", " ")}</h3>
              <p className="mt-2 text-sm text-white/65">{item.recommendation}</p>
              <p className="mt-2 text-xs text-white/55">{item.sample_size} measured posts in the past {recommendationDays} days · {(item.avg_engagement_rate * 100).toFixed(2)}% average engagement</p>
            </article>
          ))}
        </div> : <p className="panel text-sm text-white/65">Not enough data. Recommendations require three measured posts per format in the past {recommendationDays} days.</p>}
      </section>
      <form className="panel space-y-3" aria-labelledby="export-heading" onSubmit={(event) => {
        event.preventDefault();
        void exportCsv();
      }}>
        <h2 id="export-heading" className="font-semibold">Export performance</h2>
        <p className="text-xs text-white/60">The CSV includes filters, times in {zone}, and definitions for the latest stored metrics. Engagement rate is stored as a ratio.</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-sm">From date<input className="field mt-1" type="date" value={from} onChange={(event) => setFrom(event.target.value)} /></label>
          <label className="text-sm">Through date<input className="field mt-1" type="date" value={through} onChange={(event) => setThrough(event.target.value)} /></label>
          <label className="text-sm">Report post status
            <select className="field mt-1" value={reportStatus} onChange={(event) => setReportStatus(event.target.value)}>
              <option value="">All post statuses</option>
              {postStatuses.map((status) => <option key={status} value={status}>{status}</option>)}
            </select>
          </label>
        </div>
        <button className="action action-primary" disabled={exporting}>{exporting ? "Preparing CSV…" : "Download CSV"}</button>
      </form>
    </div>
  );
}
