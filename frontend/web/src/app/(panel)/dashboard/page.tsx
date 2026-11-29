import { ActionButton } from "@/components/ActionButton";
import { MetricLineChart } from "@/components/MetricLineChart";
import { StatCard } from "@/components/StatCard";
import { TopBar } from "@/components/TopBar";
import { apiGetJson } from "@/lib/server-api";
import Link from "next/link";
import { TopCommentsClient } from "./TopCommentsClient";

type Overview = {
  user_id: number;
  pages_connected: number;
  active_agents: number;
  total_posts: number;
  scheduled_posts_upcoming: number;
  posts_published_today: number;
  comments_replied_today: number;
  total_comments_replied: number;
  pending_comments: number;
  topic_sources: number;
  topics_new: number;
  pending_post_approvals: number;
  pending_drafts: number;
  follower_growth: { day: string; fan_count: number }[];
  followers_series?: { day: string; followers_count: number }[];
};

export default async function DashboardPage() {
  const userId = Number(process.env.NEXT_PUBLIC_DEMO_USER_ID || 1);
  const data = await apiGetJson<Overview>(`/dashboard/overview?user_id=${userId}&days=30`).catch(
    () => null,
  );

  const followerPoints =
    data?.follower_growth?.map((p) => ({
      x: p.day,
      y: p.fan_count,
    })) ?? [];

  const pagesConnected = data?.pages_connected ?? 0;
  const activeAgents = data?.active_agents ?? 0;

  return (
    <div className="space-y-7">
      <TopBar
        title="Dashboard"
        right={
          <div className="flex flex-wrap items-center justify-end gap-2">
            <ActionButton label="Collect Analytics" endpoint="/analytics/tick" />
            <ActionButton label="Scheduler Tick" endpoint="/scheduler/tick" />
            <ActionButton label="Run All Agents" endpoint="/orchestrator/tick" />
          </div>
        }
      />

      {!data ? <div role="alert" className="rounded-xl border border-rose-300/30 bg-rose-300/10 p-4 text-sm text-rose-100">Dashboard data could not be loaded. Check the API connection and refresh; the displayed zeros are not confirmed totals.</div> : null}

      <section className="rounded-2xl border border-white/10 bg-white/5 p-5">
        <div className="text-sm text-white/70">Get Started</div>
        <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-4">
          <div className="rounded-xl border border-white/10 bg-black/20 p-4">
            <div className="text-xs text-white/55">1. Connect a page</div>
            <div className="mt-2 text-sm text-white/80">
              {pagesConnected > 0 ? "Done" : "Connect your Facebook Page ID + token."}
            </div>
            <div className="mt-3">
              <Link
                href="/pages/connect"
                className="inline-flex rounded-xl border border-white/10 bg-white/5 px-3 py-2 text-xs text-white/80 hover:bg-white/10"
              >
                Connect Page
              </Link>
            </div>
          </div>

          <div className="rounded-xl border border-white/10 bg-black/20 p-4">
            <div className="text-xs text-white/55">2. Create an agent</div>
            <div className="mt-2 text-sm text-white/80">
              {activeAgents > 0 ? "Done" : "Create a personality and posting strategy."}
            </div>
            <div className="mt-3">
              <Link
                href="/agents/new"
                className="inline-flex rounded-xl border border-white/10 bg-white/5 px-3 py-2 text-xs text-white/80 hover:bg-white/10"
              >
                Create Agent
              </Link>
            </div>
          </div>

          <div className="rounded-xl border border-white/10 bg-black/20 p-4">
            <div className="text-xs text-white/55">3. Add topics</div>
            <div className="mt-2 text-sm text-white/80">
              Agents need topic sources (seed topics or RSS) to generate unique posts.
            </div>
            <div className="mt-3">
              <Link
                href="/topics"
                className="inline-flex rounded-xl border border-white/10 bg-white/5 px-3 py-2 text-xs text-white/80 hover:bg-white/10"
              >
                Manage Topics
              </Link>
            </div>
          </div>

          <div className="rounded-xl border border-white/10 bg-black/20 p-4">
            <div className="text-xs text-white/55">4. Start the agent</div>
            <div className="mt-2 text-sm text-white/80">
              Use Run All Agents for an immediate cycle, then let workers run continuously.
            </div>
            <div className="mt-3 text-xs text-white/55">
              Tip: review approvals in Scheduler before anything posts.
            </div>
          </div>
        </div>
      </section>

      <section className="grid grid-cols-1 gap-4 md:grid-cols-4">
        <StatCard
          label="Total pages connected"
          value={data?.pages_connected ?? "-"}
          note="Facebook first, more platforms soon"
          accent="amber"
        />
        <StatCard
          label="Active agents"
          value={data?.active_agents ?? "-"}
          note="Run All Agents triggers a full cycle immediately"
          accent="mint"
        />
        <StatCard
          label="Approvals pending"
          value={data?.pending_post_approvals ?? "-"}
          note={`${data?.scheduled_posts_upcoming ?? 0} approved scheduled`}
          accent="amber"
        />
        <StatCard
          label="Topics available"
          value={data?.topics_new ?? "-"}
          note={`${data?.topic_sources ?? 0} sources connected`}
          accent="rose"
        />
      </section>

      <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <MetricLineChart title={data?.followers_series?.length ? "Page followers" : "Page likes"} points={data?.followers_series?.length ? data.followers_series.map(point => ({ x: point.day, y: point.followers_count })) : followerPoints} />
        </div>
        <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
          <div className="text-sm text-white/65">System Pulse</div>
          <div className="mt-3 space-y-3 text-sm text-white/70">
            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              Scheduler: creates scheduled posts and publishes due ones.
            </div>
            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              Comment Intelligence: fetch, classify, reply (every 2 minutes).
            </div>
            <div className="rounded-xl border border-white/10 bg-black/20 p-3">
              Engagement Engine: autolike, like comments, internal pin.
            </div>
          </div>
          <div className="mt-4 text-xs text-white/50">
            If follower growth is empty, run analytics and ensure Facebook page tokens are connected.
          </div>
        </div>
      </section>

      <TopCommentsClient userId={userId} />
    </div>
  );
}
