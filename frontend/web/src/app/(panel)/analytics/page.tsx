import { MetricLineChart } from "@/components/MetricLineChart";
import { TopBar } from "@/components/TopBar";
import { apiGetJson } from "@/lib/server-api";

export default async function AnalyticsPage() {
  const userId = Number(process.env.NEXT_PUBLIC_DEMO_USER_ID || 1);

  type Overview = {
    follower_growth: { day: string; fan_count: number }[];
    followers_series?: { day: string; followers_count: number }[];
  };
  type EngagementSeries = {
    series: {
      post_id: number;
      platform_post_id: string | null;
      published_time: string | null;
      content_type: string;
      engagement_points: number;
      engagement_rate: number;
      impressions: number;
    }[];
  };
  type TopPosts = {
    posts: {
      post_id: number;
      platform_post_id: string | null;
      published_time: string | null;
      content_type: string;
      engagement_points: number;
      engagement_rate: number;
    }[];
  };
  type BestTypes = {
    buckets: { content_type: string; avg_engagement_points: number; posts: number }[];
  };

  // MVP: follower growth uses the first page for the user (same as dashboard overview).
  const results = await Promise.allSettled([
    apiGetJson<Overview>(`/dashboard/overview?user_id=${userId}&days=30`),
    apiGetJson<EngagementSeries>("/analytics/engagement-rate?limit=60"),
    apiGetJson<TopPosts>("/analytics/top-posts"),
    apiGetJson<BestTypes>("/analytics/best-content-type"),
  ]);
  const failed = results.some((result) => result.status === "rejected");
  const overview = results[0].status === "fulfilled" ? results[0].value : null;
  const engagement = results[1].status === "fulfilled" ? results[1].value : { series: [] };
  const topPosts = results[2].status === "fulfilled" ? results[2].value : { posts: [] };
  const bestTypes = results[3].status === "fulfilled" ? results[3].value : { buckets: [] };

  const followerSeries =
    overview?.follower_growth?.map((p) => ({ x: p.day, y: p.fan_count })) ?? [];

  const er = (engagement?.series || [])
    .filter((x) => Boolean(x.published_time))
    .slice()
    .reverse();

  const engagementRateSeries = er.map((p) => ({
    x: p.published_time as string,
    y: Number(p.engagement_rate || 0) * 100,
  }));
  const impressionsSeries = er.map((p) => ({
    x: p.published_time as string,
    y: Number(p.impressions || 0),
  }));


  return (
    <div className="space-y-7">
      <TopBar title="Analytics" />
      {failed ? <div role="alert" className="rounded-xl border border-rose-300/30 bg-rose-300/10 p-4 text-sm text-rose-100">Some analytics could not be loaded. Refresh after checking the API connection.</div> : null}

      <section className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <MetricLineChart title={overview?.followers_series?.length ? "Page followers" : "Page likes"} points={overview?.followers_series?.length ? overview.followers_series.map(point => ({ x: point.day, y: point.followers_count })) : followerSeries} />
        </div>
        <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
          <div className="text-sm text-white/65">Best Content Type</div>
          <div className="mt-4 space-y-2">
            {(bestTypes?.buckets || []).slice(0, 6).map((b) => (
              <div
                key={b.content_type}
                className="flex items-center justify-between rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white/75"
              >
                <span className="font-medium text-white/85">{b.content_type}</span>
                <span className="text-xs text-white/55">
                  avg {Number(b.avg_engagement_points || 0).toFixed(1)} | {b.posts} posts
                </span>
              </div>
            ))}
            {(bestTypes?.buckets || []).length === 0 ? (
              <div className="text-sm text-white/55">
                No data yet. Run analytics tick and publish a few posts.
              </div>
            ) : null}
          </div>
        </div>
      </section>

      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <MetricLineChart
          title="Engagement Rate"
          subtitle="Engagement rate per post (latest 60)"
          points={engagementRateSeries}
          formatY={(y) => `${y.toFixed(2)}%`}
        />
        <MetricLineChart
          title="Post Impressions"
          subtitle="Impressions per post (latest 60)"
          points={impressionsSeries}
        />
      </section>

      <section className="rounded-2xl border border-white/10 bg-white/5">
        <div className="border-b border-white/10 px-5 py-4 text-sm text-white/70">
          Top performing posts
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-[980px] w-full text-left text-sm">
            <thead className="text-xs text-white/55">
              <tr>
                <th className="px-5 py-3 font-medium">Post</th>
                <th className="px-5 py-3 font-medium">Type</th>
                <th className="px-5 py-3 font-medium">Engagement</th>
                <th className="px-5 py-3 font-medium">Published</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {(topPosts?.posts || []).slice(0, 12).map((p) => (
                <tr key={p.post_id} className="text-white/80">
                  <td className="px-5 py-4">
                    <div className="font-medium text-white">Post {p.post_id}</div>
                    <div className="mt-1 font-mono text-xs text-white/55">
                      {p.platform_post_id || "-"}
                    </div>
                  </td>
                  <td className="px-5 py-4 text-xs text-white/65">{p.content_type}</td>
                  <td className="px-5 py-4 text-xs text-white/65">
                    {p.engagement_points} pts | {(Number(p.engagement_rate || 0) * 100).toFixed(2)}%
                  </td>
                  <td className="px-5 py-4 text-xs text-white/65">
                    {p.published_time ? new Date(p.published_time).toLocaleString() : "-"}
                  </td>
                </tr>
              ))}
              {(topPosts?.posts || []).length === 0 ? (
                <tr>
                  <td colSpan={4} className="px-5 py-10 text-sm text-white/60">
                    No analytics yet. Run `POST /analytics/tick` and publish posts.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
