"use client";
import {PostWorkspace} from "@/components/PostWorkspace";
export function PendingApprovals({pageId}:{pageId?:number|null}){return <PostWorkspace pageId={pageId} initialView="review" compact/>}
