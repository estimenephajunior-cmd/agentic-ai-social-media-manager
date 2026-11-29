import { TopBar } from "@/components/TopBar";
import { currentSessionUser } from "@/lib/server-api";
import { ActivityClient } from "./ActivityClient";

export default async function ActivityPage() {
  const user = await currentSessionUser();
  return <div className="space-y-7"><TopBar title="Activity & alerts" /><ActivityClient zone={user?.timezone || "America/New_York"} /></div>;
}
