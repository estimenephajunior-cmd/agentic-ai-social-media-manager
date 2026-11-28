import { TopBar } from "@/components/TopBar";
import { TopicsClient } from "./topicsClient";

export default function TopicsPage() {
  return (
    <div className="space-y-7">
      <TopBar title="Topics" />
      <TopicsClient />
    </div>
  );
}

