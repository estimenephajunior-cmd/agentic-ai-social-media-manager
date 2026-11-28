export function StatCard(props: {
  label: string;
  value: string | number;
  note?: string;
  accent?: "amber" | "mint" | "rose";
}) {
  const accent =
    props.accent === "mint"
      ? "from-emerald-300/15 to-emerald-300/0"
      : props.accent === "rose"
        ? "from-rose-300/15 to-rose-300/0"
        : "from-amber-300/15 to-amber-300/0";

  return (
    <div className="relative overflow-hidden rounded-2xl border border-white/10 bg-white/5 p-5">
      <div
        className={[
          "pointer-events-none absolute inset-0 opacity-80",
          "bg-gradient-to-br",
          accent,
        ].join(" ")}
      />
      <div className="relative">
        <div className="text-sm text-white/65">{props.label}</div>
        <div className="mt-2 text-3xl font-semibold tracking-tight">
          {props.value}
        </div>
        {props.note ? (
          <div className="mt-1 text-xs text-white/55">{props.note}</div>
        ) : null}
      </div>
    </div>
  );
}

