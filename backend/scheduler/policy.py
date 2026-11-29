from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class ScheduleConfig:
    type: str  # "frequency" | "custom"
    timezone: str = "UTC"
    posts_per_day: int | None = None
    times: list[str] | None = None  # ["09:00","13:00",...]


def _parse_hhmm(s: str) -> time | None:
    try:
        hh, mm = s.strip().split(":", 1)
        return time(hour=int(hh), minute=int(mm), tzinfo=None)
    except Exception:
        return None


def _default_times(posts_per_day: int) -> list[time]:
    # Reasonable defaults:
    # 1/day  -> 15:00
    # 3/day  -> 09:00, 13:00, 17:00
    # 6/day  -> 08:00, 12:00, 16:00, 20:00, 00:00, 04:00
    if posts_per_day <= 1:
        return [time(15, 0)]
    if posts_per_day == 3:
        return [time(9, 0), time(13, 0), time(17, 0)]
    if posts_per_day == 6:
        return [time(8, 0), time(12, 0), time(16, 0), time(20, 0), time(0, 0), time(4, 0)]

    # Evenly spaced fallback.
    step = int(24 * 60 / posts_per_day)
    out: list[time] = []
    minutes = 9 * 60
    for _ in range(posts_per_day):
        hh = (minutes // 60) % 24
        mm = minutes % 60
        out.append(time(hh, mm))
        minutes += step
    return out


def compute_next_slots(
    cfg: ScheduleConfig,
    *,
    now_utc: datetime,
    horizon_hours: int = 36,
) -> list[datetime]:
    """
    Compute the next scheduled publish times (UTC) within the horizon.
    """
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)

    tz = ZoneInfo(cfg.timezone or "UTC")
    now_local = now_utc.astimezone(tz)

    # Determine local times-of-day.
    local_times: list[time] = []
    if cfg.type == "custom" and cfg.times:
        for s in cfg.times:
            t = _parse_hhmm(s)
            if t:
                local_times.append(t)
    else:
        posts_per_day = int(cfg.posts_per_day or 0) or 1
        local_times = _default_times(posts_per_day)

    # Sort local times for day iteration.
    local_times = sorted(local_times, key=lambda x: (x.hour, x.minute))

    slots: list[datetime] = []
    start_date = now_local.date()
    deadline = now_utc + timedelta(hours=horizon_hours)
    end_date = deadline.astimezone(tz).date()

    # Iterate day by day and emit times.
    d = start_date
    while d <= end_date:
        for t in local_times:
            wall_time = datetime.combine(d, t)
            candidate = wall_time.replace(tzinfo=tz, fold=0).astimezone(timezone.utc)
            # A time that disappears when the clock advances is skipped. When
            # the clock repeats an hour, use its first occurrence once.
            if candidate.astimezone(tz).replace(tzinfo=None) != wall_time:
                continue
            if now_utc < candidate <= deadline:
                slots.append(candidate)
        d += timedelta(days=1)

    return sorted(set(slots))

