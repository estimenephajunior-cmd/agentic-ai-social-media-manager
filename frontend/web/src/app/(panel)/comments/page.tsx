import { TopBar } from "@/components/TopBar";
import { currentSessionUser } from "@/lib/server-api";
import { CommentsClient } from "./CommentsClient";

export default async function CommentsPage({ searchParams }: { searchParams: Promise<{ status?: string }> }) {
  const [user, params] = await Promise.all([currentSessionUser(), searchParams]);
  return (
    <div className="space-y-7">
      <TopBar title="Comments Center" />
      <CommentsClient zone={user?.timezone || "America/New_York"} initialStatus={params.status || ""} />
    </div>
  );
}
