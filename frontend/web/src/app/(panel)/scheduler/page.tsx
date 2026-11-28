import {TopBar} from "@/components/TopBar";
import {ActionButton} from "@/components/ActionButton";
import {PostWorkspace} from "@/components/PostWorkspace";
export default function SchedulerPage(){return <div className="space-y-7"><TopBar title="Scheduler" right={<ActionButton label="Run scheduler" endpoint="/scheduler/tick"/>}/><p className="text-sm text-white/65">Review upcoming deliveries, approve content, and resolve posts needing attention. Every image and carousel slide is available before approval.</p><PostWorkspace initialView="scheduled" calendar/></div>}
