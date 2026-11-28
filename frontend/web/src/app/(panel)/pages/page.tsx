import { TopBar } from "@/components/TopBar";
import { apiGetJson } from "@/lib/server-api";
import Link from "next/link";

type PageConn = {
  id: number;
  user_id: number;
  platform: string;
  page_id: string;
  page_name?: string | null;
};

export default async function PagesPage() {
  const userId = Number(process.env.NEXT_PUBLIC_DEMO_USER_ID || 1);
  let pages: PageConn[] = [];
  try {
    pages = await apiGetJson<PageConn[]>(`/pages?user_id=${userId}`);
  } catch {
    pages = [];
  }

  return (
    <div className="space-y-7">
      <TopBar
        title="Page Connections"
        right={
          <Link
            href="/pages/connect"
            className="inline-flex items-center justify-center rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm font-medium transition hover:bg-white/10"
          >
            Connect
          </Link>
        }
      />

      <div className="rounded-2xl border border-white/10 bg-white/5">
        <div className="border-b border-white/10 px-5 py-4 text-sm text-white/70">
          Connected pages & groups ({pages.length})
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-[780px] w-full text-left text-sm">
            <thead className="text-xs text-white/55">
              <tr>
                <th className="px-5 py-3 font-medium">Platform</th>
                <th className="px-5 py-3 font-medium">Name</th>
                <th className="px-5 py-3 font-medium">ID</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {pages.map((p) => (
                <tr key={p.id} className="text-white/80">
                  <td className="px-5 py-4 text-xs text-white/70">{p.platform}</td>
                  <td className="px-5 py-4">
                    <div className="font-medium text-white">
                      {p.page_name || "Unnamed page"}
                    </div>
                    <div className="mt-1 text-xs text-white/55">
                      Internal id: {p.id}
                    </div>
                  </td>
                  <td className="px-5 py-4 font-mono text-xs text-white/65">
                    {p.page_id}
                  </td>
                </tr>
              ))}
              {pages.length === 0 ? (
                <tr>
                  <td colSpan={3} className="px-5 py-10 text-sm text-white/60">
                    No pages or groups connected yet. Use the Connect screen to
                    discover and connect from a user token, or connect manually.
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
