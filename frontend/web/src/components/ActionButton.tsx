"use client";
import {useState} from "react";
import Link from "next/link";
import {useRouter} from "next/navigation";
import {apiPostJson} from "@/lib/api";
export function ActionButton({label,endpoint,body}:{label:string;endpoint:string;body?:unknown}){
const[busy,setBusy]=useState(false),[message,setMessage]=useState(""),[error,setError]=useState("");const router=useRouter();
async function run(){setBusy(true);setMessage("");setError("");try{const result=await apiPostJson<{task_id?:string;job_id?:string;mode?:string}>(endpoint,body??{});setMessage(result?.mode==="eager"?"Completed. Dashboard refreshed.":"Task accepted. Check Activity for progress.");router.refresh()}catch(e){setError(e instanceof Error?e.message:"Task failed")}finally{setBusy(false)}}
return <div className="space-y-2"><button className="action" onClick={()=>void run()} disabled={busy}>{busy?"Submitting…":label}</button>{message?<p role="status" className="max-w-xs text-xs text-emerald-100">{message} <Link href="/activity" className="underline">Activity</Link></p>:null}{error?<p role="alert" className="max-w-xs break-words text-xs text-rose-200">{error}</p>:null}</div>
}
