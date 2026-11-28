type Point = { x: string; y: number };

function clamp(n: number, min: number, max: number) {
  return Math.max(min, Math.min(max, n));
}

export function MetricLineChart(props: {
  title: string;
  subtitle?: string;
  points: Point[];
  height?: number;
  formatY?: (y: number) => string;
}) {
  const h = props.height ?? 220;
  const w = 720;
  const pts = props.points.slice(-60);
  const fmt = props.formatY || ((y: number) => y.toLocaleString());

  if (pts.length < 2) {
    return (
      <div className="rounded-2xl border border-white/10 bg-white/5 p-5 text-sm text-white/60">
        Not enough data yet. Publish posts and run the analytics collector.
      </div>
    );
  }

  const ys = pts.map((p) => p.y);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const pad = Math.max(1, Math.round((maxY - minY) * 0.08));
  const lo = minY - pad;
  const hi = maxY + pad;

  const xStep = w / (pts.length - 1);
  const toX = (i: number) => i * xStep;
  const toY = (v: number) => {
    if (hi === lo) return h / 2;
    const t = (v - lo) / (hi - lo);
    return h - t * h;
  };

  const d = pts
    .map((p, i) => `${i === 0 ? "M" : "L"} ${toX(i).toFixed(2)} ${toY(p.y).toFixed(2)}`)
    .join(" ");

  const last = pts[pts.length - 1]!;

  return (
    <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
      <div className="flex items-baseline justify-between gap-4">
        <div>
          <div className="text-sm text-white/65">{props.title}</div>
          <div className="mt-1 text-xs text-white/50">
            {props.subtitle || `Latest: ${fmt(last.y)}`}
          </div>
        </div>
        <div className="text-xs text-white/55">
          Range: {fmt(clamp(minY, minY, maxY))} to {fmt(clamp(maxY, minY, maxY))}
        </div>
      </div>

      <div className="mt-4 overflow-hidden rounded-xl border border-white/10 bg-black/20">
        <svg viewBox={`0 0 ${w} ${h}`} className="h-[220px] w-full">
          <defs>
            <linearGradient id="metric-line" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="rgba(255, 209, 102, 0.9)" />
              <stop offset="100%" stopColor="rgba(6, 214, 160, 0.7)" />
            </linearGradient>
            <linearGradient id="metric-fill" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="rgba(255, 209, 102, 0.18)" />
              <stop offset="100%" stopColor="rgba(255, 209, 102, 0.00)" />
            </linearGradient>
          </defs>

          <path d={`${d} L ${w} ${h} L 0 ${h} Z`} fill="url(#metric-fill)" />
          <path d={d} fill="none" stroke="url(#metric-line)" strokeWidth="3" />

          <circle
            cx={toX(pts.length - 1)}
            cy={toY(last.y)}
            r="5"
            fill="rgba(255, 209, 102, 0.95)"
          />
        </svg>
      </div>
    </div>
  );
}

