"use client";
import {useState} from "react";
import Link from "next/link";
import {apiPostJson} from "@/lib/api";
import type {Job} from "@/lib/jobs";
export function JobNotice({job}:{job:Job|null}){
const[error,setError]=useState(""),[canceling,setCanceling]=useState(false);
if(!job)return null;const active=["queued","running","pending"].includes(job.status);
return <div className="panel space-y-2 text-sm" role="status"><p>Generation: <strong>{job.status}</strong>{typeof job.progress==="number"?" · "+Math.round(job.progress)+"%":""}</p><p className="break-all text-xs text-white/55">Job {job.id}</p>{active?<p className="text-xs text-white/65">You can leave this page and check Activity. Canceling is available before processing starts.</p>:null}<div className="flex flex-wrap gap-2">{["queued","pending"].includes(job.status)?<button className="action" disabled={canceling} onClick={async()=>{setCanceling(true);setError("");try{await apiPostJson("/jobs/"+job.id+"/cancel",{})}catch(e){setError(e instanceof Error?e.message:"Could not cancel")}finally{setCanceling(false)}}}>{canceling?"Canceling…":"Cancel queued job"}</button>:null}<Link className="action" href="/activity">Open Activity</Link></div>{error?<p role="alert" className="text-rose-200">{error}</p>:null}</div>;
}
