import "server-only";

import { apiGetJson, currentSessionUser } from "./server-api";

export type WorkspaceAgent = {
  id: number;
  name: string;
  page_id: number;
  story_enabled?: boolean;
  story_share_all_posts?: boolean;
  posting_schedule?: { timezone?: string };
};
export type WorkspacePage = {
  id: number;
  page_id: string;
  platform: string;
  page_name?: string | null;
};

export async function workspaceData() {
  const [user, agents, pages] = await Promise.all([
    currentSessionUser(),
    apiGetJson<WorkspaceAgent[]>("/agents?user_id=1"),
    apiGetJson<WorkspacePage[]>("/pages?user_id=1"),
  ]);
  const agentNames = Object.fromEntries(agents.map((agent) => [agent.id, agent.name]));
  const pageNames = Object.fromEntries(pages.map((page) => [page.id, page.page_name || page.page_id]));
  return { zone: user?.timezone || "America/New_York", agents, pages, agentNames, pageNames };
}
