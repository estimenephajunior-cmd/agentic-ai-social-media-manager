import { TopBar } from "@/components/TopBar";
import { apiGetJson, apiPostJson } from "@/lib/server-api";

type AgentRow = { id: number; name: string; page_id: number };

type EngagementTask = {
  id: number;
  user_id: number;
  agent_id: number;
  platform: string;
  action_type: string;
  target_url: string;
  target_label?: string | null;
  status: string;
  suggested_text?: string | null;
  approved_text?: string | null;
  scheduled_at?: string | null;
  approved_at?: string | null;
  completed_at?: string | null;
  created_at: string;
};

export default async function EngagementPage() {
  const userId = Number(process.env.NEXT_PUBLIC_DEMO_USER_ID || 1);

  const [agents, tasks, nextDue] = await Promise.all([
    apiGetJson<AgentRow[]>(`/agents?user_id=${userId}`).catch(() => []),
    apiGetJson<EngagementTask[]>(`/engagement/tasks?user_id=${userId}`).catch(() => []),
    apiGetJson<EngagementTask | null>(`/engagement/tasks/next-due?user_id=${userId}`).catch(() => null),
  ]);

  async function createTask(formData: FormData) {
    "use server";
    const agentId = Number(formData.get("agent_id") || 0);
    const actionType = String(formData.get("action_type") || "comment");
    const url = String(formData.get("target_url") || "").trim();
    const label = String(formData.get("target_label") || "").trim();
    if (!agentId || !url) return;
    await apiPostJson("/engagement/tasks", {
      user_id: userId,
      agent_id: agentId,
      platform: "facebook",
      action_type: actionType,
      target_url: url,
      target_label: label || null,
    });
  }

  async function suggestText(id: number) {
    "use server";
    await apiPostJson(`/engagement/tasks/${id}/suggest-text`, { regenerate: true });
  }

  async function approve(id: number) {
    "use server";
    await apiPostJson(`/engagement/tasks/${id}/approve`, {});
  }

  async function complete(id: number, status: "done" | "skipped") {
    "use server";
    await apiPostJson(`/engagement/tasks/${id}/complete`, { status });
  }

  async function suggestTextAction(formData: FormData) {
    "use server";
    const id = Number(formData.get("task_id") || 0);
    if (!id) return;
    await suggestText(id);
  }

  async function approveAction(formData: FormData) {
    "use server";
    const id = Number(formData.get("task_id") || 0);
    if (!id) return;
    await approve(id);
  }

  async function completeAction(formData: FormData) {
    "use server";
    const id = Number(formData.get("task_id") || 0);
    const statusRaw = String(formData.get("status") || "").trim().toLowerCase();
    const status = statusRaw === "done" ? "done" : statusRaw === "skipped" ? "skipped" : null;
    if (!id || !status) return;
    await complete(id, status);
  }

  async function bulkSchedule(formData: FormData) {
    "use server";
    const agentId = Number(formData.get("bulk_agent_id") || 0);
    const urlsRaw = String(formData.get("target_urls") || "");
    const intervalMinutes = Number(formData.get("interval_minutes") || 60);
    if (!agentId) return;
    const targetUrls = urlsRaw
      .split(/\r?\n/g)
      .map((l) => l.trim())
      .filter(Boolean);
    if (!targetUrls.length) return;
    await apiPostJson("/engagement/tasks/bulk-schedule", {
      user_id: userId,
      agent_id: agentId,
      platform: "facebook",
      action_type: "follow",
      target_urls: targetUrls,
      interval_minutes: intervalMinutes,
    });
  }

  return (
    <div className="space-y-7">
      <TopBar title="Engagement Queue" />

      <div className="rounded-2xl border border-amber-300/20 bg-amber-200/10 p-4 text-sm text-amber-100/90">
        This queue prepares outreach for you to review and execute in Facebook. Group posting is not supported.
      </div>

      {nextDue ? (
        <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-sm text-white/65">Next Due</div>
            <div className="text-xs text-white/60">
              #{nextDue.id} · Agent #{nextDue.agent_id} · {nextDue.action_type.toUpperCase()}
            </div>
          </div>
          <div className="mt-2 truncate text-sm text-white/80">
            {nextDue.target_label || nextDue.target_url}
          </div>
          {nextDue.suggested_text ? (
            <div className="mt-3 rounded-xl border border-white/10 bg-black/20 p-3 text-sm text-white/85">
              {nextDue.suggested_text}
            </div>
          ) : null}
          <div className="mt-3 flex flex-wrap gap-2">
            <a
              href={nextDue.target_url}
              target="_blank"
              rel="noreferrer"
              className="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-white/80 transition hover:bg-white/10"
            >
              Open
            </a>
            <form action={suggestTextAction}>
              <input type="hidden" name="task_id" value={nextDue.id} />
              <button
                type="submit"
                className="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-white/80 transition hover:bg-white/10"
              >
                Regenerate Text
              </button>
            </form>
            <form action={completeAction}>
              <input type="hidden" name="task_id" value={nextDue.id} />
              <input type="hidden" name="status" value="done" />
              <button
                type="submit"
                className="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-white/80 transition hover:bg-white/10"
              >
                Done
              </button>
            </form>
            <form action={completeAction}>
              <input type="hidden" name="task_id" value={nextDue.id} />
              <input type="hidden" name="status" value="skipped" />
              <button
                type="submit"
                className="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-white/60 transition hover:bg-white/10"
              >
                Skip
              </button>
            </form>
          </div>
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[420px_1fr]">
        <div className="space-y-4">
          <form action={createTask} className="rounded-2xl border border-white/10 bg-white/5 p-5">
            <div className="text-sm text-white/65">Create Task</div>
            <div className="mt-4 space-y-3">
              <label className="block text-xs text-white/60">
                Agent
                <select
                  name="agent_id"
                  className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                  defaultValue={agents[0]?.id || ""}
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
                Action
                <select
                  name="action_type"
                  className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                  defaultValue="comment"
                >
                  <option value="comment">Comment</option>
                  <option value="like">Like</option>
                  <option value="follow">Follow</option>
                  <option value="share">Share</option>
                  <option value="group_post">Group Post (Not Implemented)</option>
                </select>
              </label>

              <label className="block text-xs text-white/60">
                Target URL
                <input
                  name="target_url"
                  className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                  placeholder="https://www.facebook.com/..."
                />
              </label>

              <label className="block text-xs text-white/60">
                Label (optional)
                <input
                  name="target_label"
                  className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                  placeholder="Creator name or post topic"
                />
              </label>

              <button
                type="submit"
                className="w-full rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm font-medium transition hover:bg-white/10"
              >
                Add to Queue
              </button>
            </div>
          </form>

          <form action={bulkSchedule} className="rounded-2xl border border-white/10 bg-white/5 p-5">
            <div className="text-sm text-white/65">Bulk Schedule Follows</div>
            <div className="mt-2 text-xs text-white/60">
              Schedules 1 follow per hour (or your interval) as approved tasks. You still execute them manually in Facebook.
            </div>
            <div className="mt-4 space-y-3">
              <label className="block text-xs text-white/60">
                Agent
                <select
                  name="bulk_agent_id"
                  className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                  defaultValue={agents[0]?.id || ""}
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
                Interval Minutes
                <input
                  name="interval_minutes"
                  defaultValue={60}
                  className="mt-1 w-full rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                />
              </label>

              <label className="block text-xs text-white/60">
                Target URLs (one per line)
                <textarea
                  name="target_urls"
                  rows={8}
                  className="mt-1 w-full resize-none rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none focus:border-white/20"
                  placeholder={"https://www.facebook.com/somepage\nhttps://www.facebook.com/profile.php?id=..."}
                />
              </label>

              <button
                type="submit"
                className="w-full rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm font-medium transition hover:bg-white/10"
              >
                Schedule
              </button>
            </div>
          </form>
        </div>

        <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
          <div className="text-sm text-white/65">Tasks (latest 200)</div>
          <div className="mt-4 space-y-3">
            {tasks.length ? (
              tasks.map((t) => (
                <div key={t.id} className="rounded-xl border border-white/10 bg-black/20 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-sm font-medium text-white/90">
                      {t.action_type.toUpperCase()} {t.target_label ? `· ${t.target_label}` : ""}
                    </div>
                    <div className="text-xs text-white/60">
                      #{t.id} · {t.status}
                    </div>
                  </div>

                  <div className="mt-2 truncate text-xs text-white/60">{t.target_url}</div>

                  {t.suggested_text ? (
                    <div className="mt-3 rounded-lg border border-white/10 bg-black/30 p-3 text-sm text-white/85">
                      {t.suggested_text}
                    </div>
                  ) : null}

                  <div className="mt-3 flex flex-wrap gap-2">
                    <form action={suggestTextAction}>
                      <input type="hidden" name="task_id" value={t.id} />
                      <button
                        type="submit"
                        className="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-white/80 transition hover:bg-white/10"
                      >
                        Generate Comment
                      </button>
                    </form>
                    <a
                      href={t.target_url}
                      target="_blank"
                      rel="noreferrer"
                      className="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-white/80 transition hover:bg-white/10"
                    >
                      Open
                    </a>
                    <form action={approveAction}>
                      <input type="hidden" name="task_id" value={t.id} />
                      <button
                        type="submit"
                        className="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-white/80 transition hover:bg-white/10"
                      >
                        Approve
                      </button>
                    </form>
                    <form action={completeAction}>
                      <input type="hidden" name="task_id" value={t.id} />
                      <input type="hidden" name="status" value="done" />
                      <button
                        type="submit"
                        className="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-white/80 transition hover:bg-white/10"
                      >
                        Done
                      </button>
                    </form>
                    <form action={completeAction}>
                      <input type="hidden" name="task_id" value={t.id} />
                      <input type="hidden" name="status" value="skipped" />
                      <button
                        type="submit"
                        className="rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-white/60 transition hover:bg-white/10"
                      >
                        Skip
                      </button>
                    </form>
                  </div>
                </div>
              ))
            ) : (
              <div className="rounded-xl border border-white/10 bg-black/20 p-4 text-sm text-white/70">
                No engagement tasks yet. Add one on the left.
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="rounded-2xl border border-white/10 bg-white/5 p-5 text-sm text-white/70">
        This queue is designed for human-in-the-loop engagement: the agent drafts comments and schedules tasks, and you
        execute them in Facebook. This avoids brittle automation and keeps engagement safer.
      </div>
    </div>
  );
}
