"use client";

import { useEffect, useState, useTransition } from "react";
import { usePathname, useRouter } from "next/navigation";

type PageConn = {
  id: number;
  platform: string;
  page_id: string;
  page_name?: string | null;
};

export function PagePicker({ pages, value }: { pages: PageConn[]; value: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const [isPending, startTransition] = useTransition();
  const [localValue, setLocalValue] = useState<string>(value);

  useEffect(() => {
    setLocalValue(value);
  }, [value]);

  return (
    <div className="flex items-center gap-2">
      <div className="text-xs text-white/55">Page</div>
      <select
        value={localValue}
        onChange={(e) => {
          const next = e.target.value;
          setLocalValue(next);
          const qs = !next || next === "all" ? "" : `?page_id=${encodeURIComponent(next)}`;
          startTransition(() => {
            router.push(`${pathname}${qs}`);
          });
        }}
        disabled={isPending}
        className="rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-xs text-white outline-none focus:border-white/20"
      >
        <option value="all">All pages</option>
        {pages.map((p) => (
          <option key={p.id} value={String(p.id)}>
            {(p.page_name || "Unnamed") + ` (#${p.id})`}
          </option>
        ))}
      </select>
    </div>
  );
}
