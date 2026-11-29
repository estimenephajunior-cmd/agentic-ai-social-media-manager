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
  const connections = await apiGetJson<PageConn[]>(`/pages?user_id=${userId}`);
  const pages = connections.filter((connection) => connection.platform === "facebook");
  const retired = connections.filter((connection) => connection.platform === "facebook_group").length;

  return (
    <div className="space-y-7">
      <TopBar
        title="Page Connections"
        right={
          <Link
            href="/pages/connect"
            className="action action-primary"
          >
            Connect
          </Link>
        }
      />

      <p className="text-sm text-white/65">{pages.length} Facebook {pages.length === 1 ? "Page" : "Pages"} connected</p>
      {retired > 0 ? <p className="panel text-sm text-amber-200">{retired} earlier {retired === 1 ? "connection is" : "connections are"} unavailable because Meta retired the Groups API.</p> : null}
      {pages.length ? (
        <ul className="grid gap-4 md:grid-cols-2">
          {pages.map((page) => (
            <li key={page.id} className="panel min-w-0">
              <h2 className="break-words text-base font-medium">{page.page_name || "Unnamed Page"}</h2>
              <p className="mt-2 break-all text-sm text-white/65">Facebook Page ID {page.page_id}</p>
            </li>
          ))}
        </ul>
      ) : <p className="panel text-sm text-white/65">Connect a Facebook Page to create an agent and schedule posts.</p>}
    </div>
  );
}
