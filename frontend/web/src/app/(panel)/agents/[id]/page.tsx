import {notFound} from "next/navigation";
import {TopBar} from "@/components/TopBar";
import {AgentEditor} from "@/components/AgentEditor";
import {apiGetJson} from "@/lib/server-api";
import type {ManagedAgent} from "@/lib/agent-types";
export default async function AgentEditPage({params}:{params:Promise<{id:string}>}){const{id}=await params;const agents=await apiGetJson<ManagedAgent[]>("/agents?user_id=1");const agent=agents.find(a=>String(a.id)===id);if(!agent)notFound();return <div className="space-y-7"><TopBar title={"Edit "+agent.name}/><AgentEditor agent={agent}/></div>}
