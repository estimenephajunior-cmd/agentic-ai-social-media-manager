import Link from "next/link";
import { notFound } from "next/navigation";
import { TopBar } from "@/components/TopBar";
import { JobResult } from "./JobResult";

export default async function JobPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[\da-f]{8}-[\da-f]{4}-[\da-f]{4}-[\da-f]{4}-[\da-f]{12}$/i.test(id)) notFound();
  return (
    <div className="space-y-5">
      <TopBar title="Generation job" right={<Link href="/activity" className="action">Back to activity</Link>} />
      <JobResult id={id} />
    </div>
  );
}
