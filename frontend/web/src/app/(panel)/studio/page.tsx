import { TopBar } from "@/components/TopBar";
import { workspaceData } from "@/lib/workspace";
import { StudioWorkspace } from "./StudioWorkspace";

export default async function StudioPage({ searchParams }: { searchParams: Promise<{ post?: string }> }) {
  const [data, params] = await Promise.all([workspaceData(), searchParams]);
  const postId = Number(params.post);
  return (
    <div className="space-y-7">
      <TopBar title="Content Studio" />
      <nav aria-label="Studio sections" className="flex flex-wrap gap-2">
        <a className="action" href="#saved">Saved content</a>
        <a className="action" href="#generate">Generate new content</a>
      </nav>
      <StudioWorkspace {...data} initialPostId={Number.isSafeInteger(postId) && postId > 0 ? postId : undefined} />
    </div>
  );
}
