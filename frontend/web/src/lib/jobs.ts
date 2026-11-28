import { apiGetJson, apiPostJson } from "./api";
export type Job<T = unknown> = { id: string; status: string; progress?: number; result?: T; error?: string | null };
export async function runJob<T>(kind: string, payload: unknown, onProgress?: (job: Job<T>) => void, signal?: AbortSignal): Promise<T> {
  let job = await apiPostJson<Job<T>>("/jobs", { kind, payload, idempotency_key: crypto.randomUUID() }, { signal });
  const deadline = Date.now() + 15 * 60 * 1000;
  while (!["succeeded", "failed", "canceled", "cancelled"].includes(job.status)) {
    onProgress?.(job);
    if (signal?.aborted) throw new DOMException("Operation canceled", "AbortError");
    if (Date.now() > deadline) throw new Error("Still processing. Check Activity for the final result.");
    await new Promise((resolve) => setTimeout(resolve, document.visibilityState === "hidden" ? 5000 : 1500));
    job = await apiGetJson<Job<T>>(`/jobs/${job.id}`, { signal });
  }
  onProgress?.(job);
  if (job.status !== "succeeded") throw new Error(job.error || "The operation did not complete.");
  return job.result as T;
}
