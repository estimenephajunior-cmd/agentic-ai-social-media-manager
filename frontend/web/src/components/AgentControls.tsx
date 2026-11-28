"use client";
import {useState} from "react";
import Link from "next/link";
import {useRouter} from "next/navigation";
import {apiPatchJson} from "@/lib/api";
import {RunAgentButton} from "./RunAgentButton";
export function AgentControls({agentId,status,previewMode=false}:{agentId:number;status:string;previewMode?:boolean}){
const[busy,setBusy]=useState(false),[error,setError]=useState("");const router=useRouter();
async function toggle(){if(status!=="active"&&!window.confirm(previewMode?"Start this agent in review mode? Generated posts will require approval.":"Start this agent? Reviewed configuration and daily limits will be used, and approved content can publish to Facebook."))return;setBusy(true);setError("");try{await apiPatchJson("/agents/"+agentId,{status:status==="active"?"paused":"active"});router.refresh()}catch(e){setError(e instanceof Error?e.message:"Could not update agent")}finally{setBusy(false)}}
return <div className="space-y-3"><div className="flex flex-wrap gap-2"><Link className="action" href={"/agents/"+agentId}>Edit configuration</Link><button className="action" disabled={busy} onClick={()=>void toggle()}>{busy?"Updating…":status==="active"?"Pause agent":"Start agent"}</button></div>{status==="active"?<RunAgentButton agentId={agentId}/>:null}{error?<p role="alert" className="break-words text-sm text-rose-200">{error}</p>:null}</div>
}
