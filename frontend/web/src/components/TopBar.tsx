import type { ReactNode } from "react";

export function TopBar({ title, right }: { title: string; right?: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col items-start justify-between gap-4 sm:flex-row">
      <h1 className="min-w-0 break-words font-serif text-2xl tracking-tight">{title}</h1>
      {right ? <div className="flex max-w-full flex-wrap gap-2">{right}</div> : null}
    </div>
  );
}
