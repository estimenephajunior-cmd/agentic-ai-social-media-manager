import { TopBar } from "@/components/TopBar";
import { ActionButton } from "@/components/ActionButton";
import { PostWorkspace } from "@/components/PostWorkspace";
import { workspaceData } from "@/lib/workspace";

export default async function SchedulerPage() {
  const { zone, agentNames, pageNames } = await workspaceData();
  return (
    <div className="space-y-7">
      <TopBar title="Scheduler" right={<ActionButton label="Run scheduler" endpoint="/scheduler/tick" />} />
      <PostWorkspace initialView="scheduled" calendar zone={zone} agentNames={agentNames} pageNames={pageNames} />
    </div>
  );
}
