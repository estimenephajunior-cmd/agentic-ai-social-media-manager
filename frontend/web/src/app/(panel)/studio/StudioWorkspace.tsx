"use client";

import { useState } from "react";
import { PostWorkspace } from "@/components/PostWorkspace";
import type { WorkspaceAgent, WorkspacePage } from "@/lib/workspace";
import { StudioClient } from "./StudioClient";

type Props = {
  zone: string;
  agents: WorkspaceAgent[];
  pages: WorkspacePage[];
  agentNames: Record<number, string>;
  pageNames: Record<number, string>;
  initialPostId?: number;
};

export function StudioWorkspace({ agents, pages, zone, agentNames, pageNames, initialPostId }: Props) {
  const [revision, setRevision] = useState(0);
  return (
    <>
      <div id="saved" className="scroll-mt-12">
        <PostWorkspace revision={revision} zone={zone} agentNames={agentNames} pageNames={pageNames} initialPostId={initialPostId} />
      </div>
      <section id="generate" className="scroll-mt-12 space-y-4">
        <h2 className="text-lg font-semibold">Create new content</h2>
        <StudioClient agents={agents} pages={pages} accountZone={zone} onCreated={() => setRevision((value) => value + 1)} />
      </section>
    </>
  );
}
