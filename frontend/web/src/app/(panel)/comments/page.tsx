import { TopBar } from "@/components/TopBar";
import { CommentsClient } from "./CommentsClient";

export default function CommentsPage() {
  return (
    <div className="space-y-7">
      <TopBar title="Comments Center" />
      <CommentsClient />
    </div>
  );
}
