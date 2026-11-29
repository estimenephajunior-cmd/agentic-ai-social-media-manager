"use client";

import { useEffect, useState } from "react";
import { apiGetJson, apiPostJson } from "@/lib/api";
import { MediaPreview } from "@/components/MediaPreview";
import type { Job } from "@/lib/jobs";

type Result = Record<string, unknown>;
type Detail = Job<Result> & { kind: string };
const done = new Set(["succeeded", "failed", "canceled"]);

function mediaUrls(result: Result) {
  const assets = Array.isArray(result.items) ? result.items : [result];
  return assets.flatMap((asset: unknown) => {
    if (!asset || typeof asset !== "object") return [];
    const { url, media_url } = asset as Result;
    const value = media_url || url;
    if (typeof value !== "string" || !/^(\/media-files\/|https:\/\/)/.test(value)) return [];
    return [value];
  });
}

function resultText(result: Result) {
  const safe = Object.fromEntries(
    Object.entries(result).filter(([key]) => !/base64|b64/i.test(key)),
  );
  const value = safe.output || safe.caption || safe.text || safe;
  return (typeof value === "string" ? value : JSON.stringify(value, (key, item: unknown) => /base64|b64/i.test(key) ? undefined : item, 2)).slice(0, 16000);
}

export function JobResult({ id }: { id: string }) {
  const [job, setJob] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function load() {
      try {
        const detail = await apiGetJson<Detail>("/jobs/" + id, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setJob(detail);
        if (!done.has(detail.status)) timer = window.setTimeout(load, 2000);
      } catch (cause) {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "Could not load this job.");
      }
    }
    void load();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [id]);

  async function cancel() {
    setBusy(true);
    setError("");
    try {
      setJob(await apiPostJson<Detail>("/jobs/" + id + "/cancel", {}));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not cancel this job.");
    } finally {
      setBusy(false);
    }
  }

  function download() {
    if (!job?.result) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(job.result, null, 2)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "generation-result.json";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <section className="panel space-y-4" aria-label="Job result">
      {error || job?.error ? <p role="alert" className="text-sm text-rose-200">{error || job?.error}</p> : null}
      {!job && !error ? <p role="status" className="text-sm">Loading job…</p> : null}
      {job ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-medium capitalize">{job.kind.replaceAll("_", " ")}</h2>
          <span className="status-pill" role="status">{job.status}{typeof job.progress === "number" ? " · " + job.progress + "%" : ""}</span>
        </div>
      ) : null}
      {job?.status === "queued" ? <button className="action" onClick={() => void cancel()} disabled={busy}>Cancel queued job</button> : null}
      {job?.status === "running" ? <p className="text-sm text-white/70">The provider has started processing this job.</p> : null}
      {job?.result ? (
        <>
          <MediaPreview urls={mediaUrls(job.result)} caption="Generation result" />
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-all rounded-xl bg-black/30 p-3 text-sm">{resultText(job.result)}</pre>
          <button className="action" onClick={download}>Download result</button>
        </>
      ) : null}
    </section>
  );
}
