"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiGetJson, apiPatchJson, apiPostJson } from "@/lib/api";
import { formatWhen } from "@/lib/display-time";
import { runJob } from "@/lib/jobs";

type Comment = {
  id: number;
  post_id: number;
  author?: string | null;
  content: string;
  sentiment?: string | null;
  reply_status: string;
  like_count: number;
  pinned: boolean;
  suggested_reply?: string | null;
  approved_reply?: string | null;
  created_at: string;
  reply_started_at?: string | null;
  reply_error?: string | null;
};
const editable = new Set(["pending", "review", "failed"]);
const statuses = ["pending", "review", "replying", "replied", "failed", "uncertain", "skipped"];
const pageSize = 20;

function CommentCard({ comment, zone, onChange }: { comment: Comment; zone: string; onChange: () => Promise<void> }) {
  const [draft, setDraft] = useState(comment.suggested_reply || "");
  const [savedDraft, setSavedDraft] = useState(comment.suggested_reply || "");
  const [busy, setBusy] = useState(false);
  const [working, setWorking] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [checked, setChecked] = useState(false);
  const [platformId, setPlatformId] = useState("");
  const dirty = draft !== savedDraft;
  const locked = useRef(false);
  const suggestionRequest = useRef<AbortController | null>(null);

  useEffect(() => () => suggestionRequest.current?.abort(), []);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  async function run(action: "suggest-reply" | "approve-reply" | "ignore" | "save" | "replied" | "not_replied") {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setWorking(action === "suggest-reply" ? "Queuing suggestion…" : "Working…");
    setError("");
    setNotice("");
    const path = "/comments/" + comment.id;
    try {
      if (action === "save") {
        await apiPatchJson(path, { suggested_reply: draft });
        setSavedDraft(draft);
        setNotice("Reply draft saved.");
      } else if (action === "suggest-reply") {
        const request = new AbortController();
        suggestionRequest.current = request;
        const result = await runJob<{ suggested_reply: string }>("reply_suggestion", { comment_id: comment.id }, (job) => {
          setWorking(job.status === "queued" ? "Suggestion queued…" : "Generating suggestion…");
        }, request.signal);
        setDraft(result.suggested_reply);
        setSavedDraft(result.suggested_reply);
        setNotice("Suggestion saved. Review it before sending.");
      } else if (action === "replied" || action === "not_replied") {
        await apiPostJson(path + "/reconcile", {
          checked_on_facebook: true, outcome: action, platform_reply_id: action === "replied" ? platformId.trim() : null,
        });
        setNotice(action === "replied" ? "Reply marked delivered." : "Reply returned to review.");
        await onChange();
      } else {
        await apiPostJson(path + "/" + action, action === "approve-reply" ? { reply: draft.trim() } : {});
        setNotice(action === "ignore" ? "Comment ignored." : "Reply delivered.");
        await onChange();
      }
    } catch (cause) {
      if (suggestionRequest.current?.signal.aborted) return;
      setError(cause instanceof Error ? cause.message : "This action failed.");
      if (action === "approve-reply") await onChange();
    } finally {
      suggestionRequest.current = null;
      setBusy(false);
      locked.current = false;
    }
  }

  return (
    <article className="panel space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="break-words font-medium">{comment.author || "Facebook user"}</h3>
          <p className="mt-1 text-xs text-white/60">Post #{comment.post_id} · {formatWhen(comment.created_at, zone)}</p>
        </div>
        <span className="status-pill">{comment.reply_status} · {comment.sentiment || "unclassified"}</span>
      </div>
      <p className="whitespace-pre-wrap break-words text-sm">{comment.content}</p>
      <p className="text-xs text-white/50">{comment.like_count} likes{comment.pinned ? " · pinned" : ""}</p>
      {comment.reply_error ? <p className="break-words text-sm text-rose-200">{comment.reply_error}</p> : null}
      {comment.reply_status === "replying" && comment.reply_started_at ? (
        <p role="status" className="text-xs text-white/60">Sending since {formatWhen(comment.reply_started_at, zone)}.</p>
      ) : null}
      {editable.has(comment.reply_status) ? (
        <>
          <label className="block text-sm">Reply draft
            <textarea className="field mt-2" rows={4} maxLength={5000} value={draft} disabled={busy} onChange={(event) => setDraft(event.target.value)} placeholder="Generate a suggestion or write a reply…" />
          </label>
          <div className="flex flex-wrap gap-2">
            <button className="action" disabled={busy} onClick={() => {
              if (!dirty || window.confirm("Replace this unsaved reply draft?")) void run("suggest-reply");
            }}>Suggest reply</button>
            <button className="action" disabled={busy || !dirty} onClick={() => void run("save")}>Save draft</button>
            <button className="action action-primary" disabled={busy || !draft.trim()} onClick={() => {
              if (window.confirm("Send this reviewed reply to Facebook?")) void run("approve-reply");
            }}>Approve and send</button>
            <button className="action" disabled={busy} onClick={() => void run("ignore")}>Ignore</button>
          </div>
        </>
      ) : null}
      {comment.reply_status === "uncertain" ? (
        <div className="space-y-3 rounded-xl border border-amber-300/25 bg-amber-300/5 p-4">
          <p className="text-sm">Facebook may have received the reply. Check the conversation before resolving delivery.</p>
          <label className="flex min-h-11 items-center gap-3 text-sm">
            <input type="checkbox" checked={checked} onChange={(event) => setChecked(event.target.checked)} />I checked the Facebook conversation
          </label>
          <label className="block text-sm">Facebook reply ID<input className="field mt-1" value={platformId} onChange={(event) => setPlatformId(event.target.value)} placeholder="Required for a delivered reply" /></label>
          <div className="flex flex-wrap gap-2">
            <button className="action" disabled={!checked || !platformId.trim() || busy} onClick={() => void run("replied")}>Confirm replied</button>
            <button className="action" disabled={!checked || busy} onClick={() => void run("not_replied")}>Confirm unsent and return to review</button>
          </div>
        </div>
      ) : null}
      {comment.reply_status === "replied" ? <p className="whitespace-pre-wrap break-words text-sm text-white/65">Sent: {comment.approved_reply || comment.suggested_reply || "Reply delivered"}</p> : null}
      {comment.reply_status === "skipped" ? <p className="text-sm text-white/65">This comment is ignored.</p> : null}
      {busy ? <p role="status" className="text-sm text-white/65">{working}</p> : null}
      {notice ? <p role="status" className="text-sm text-emerald-100">{notice}</p> : null}
      {error ? <p role="alert" className="text-sm text-rose-200">{error}</p> : null}
    </article>
  );
}

export function CommentsClient({ zone, initialStatus }: { zone: string; initialStatus: string }) {
  const [rows, setRows] = useState<Comment[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [status, setStatus] = useState(statuses.includes(initialStatus) ? initialStatus : "");
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError("");
    try {
      const params = new URLSearchParams({ q: query, offset: String(offset), limit: String(pageSize) });
      if (status) params.set("status", status);
      const data = await apiGetJson<Comment[]>("/comments?" + params, { signal });
      if (!signal?.aborted) setRows(data);
    } catch (cause) {
      if (!signal?.aborted) setError(cause instanceof Error ? cause.message : "Could not load comments.");
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [offset, query, status]);

  useEffect(() => {
    const request = new AbortController();
    const kickoff = window.setTimeout(() => void refresh(request.signal), 0);
    return () => {
      window.clearTimeout(kickoff);
      request.abort();
    };
  }, [refresh]);

  return (
    <section className="space-y-4" aria-label="Comment inbox">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">Comment inbox</h2>
        <button className="action" onClick={() => void refresh()} disabled={loading}>Refresh</button>
      </div>
      <form className="grid gap-2 sm:grid-cols-[minmax(0,1fr)_auto_auto]" onSubmit={(event) => {
        event.preventDefault();
        setQuery(search);
        setOffset(0);
      }}>
        <label className="sr-only" htmlFor="comment-query">Search comments</label>
        <input id="comment-query" className="field" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search comments…" />
        <label className="sr-only" htmlFor="comment-status">Delivery status</label>
        <select id="comment-status" className="field" value={status} onChange={(event) => {
          setStatus(event.target.value);
          setOffset(0);
        }}>
          <option value="">All statuses</option>
          {statuses.map((value) => <option key={value}>{value}</option>)}
        </select>
        <button className="action">Search</button>
      </form>
      <p className="text-xs text-white/60">Times shown in {zone}.</p>
      {error ? <p role="alert" className="panel text-sm text-rose-200">{error}</p> : null}
      {loading ? <p role="status" className="panel text-sm">Loading comments…</p> : null}
      {!loading && !error && !rows.length ? <p className="panel text-sm text-white/65">No comments match this view.</p> : null}
      {rows.map((comment) => <CommentCard comment={comment} zone={zone} key={comment.id} onChange={refresh} />)}
      <div className="flex items-center justify-between gap-3">
        <button className="action" disabled={!offset || loading} onClick={() => setOffset(Math.max(0, offset - pageSize))}>Previous</button>
        <span className="text-xs text-white/60">Page {offset / pageSize + 1}</span>
        <button className="action" disabled={rows.length < pageSize || loading} onClick={() => setOffset(offset + pageSize)}>Next</button>
      </div>
    </section>
  );
}
