"""Choose ordinary calendar slots without moving already queued or date-bound posts."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import re


def fixed_date_suggested(title: str, notes: str = '', tags: dict | None = None) -> bool:
    tags = tags or {}
    if tags.get('fixed_date') in ('1', '0'):
        return tags['fixed_date'] == '1'
    text = f'{title} {notes}'.casefold()
    return bool(re.search(r'\b(christmas|natale|new year|capodanno|valentine|san valentino|pasqua|easter)\b', text)
                or re.search(r'\b\d{1,2}\s+(?:dic(?:embre)?|dec(?:ember)?|gen(?:naio)?|jan(?:uary)?|feb(?:braio|ruary)?|mar(?:zo|ch)?|apr(?:ile|il)?|mag(?:gio)?|may|giu(?:gno)?|jun(?:e)?|lug(?:lio)?|jul(?:y)?|ago(?:sto)?|aug(?:ust)?|set(?:tembre)?|sep(?:tember)?|ott(?:obre)?|oct(?:ober)?|nov(?:embre|ember)?)\b', text))


def next_slot(plans: list[dict], active: list[dict], tz, now: datetime) -> datetime | None:
    """Use the calendar's three most common hours, after ordinary jobs, avoiding all active jobs.

    Date-bound jobs reserve their instant but do not push the ordinary queue past a distant holiday.
    No publication hours are invented if the existing calendar runs out.
    """
    dated = [datetime.fromisoformat(row['planned_at']).astimezone(tz) for row in plans if row['planned_at']]
    common = {hour for hour, _ in Counter(dt.strftime('%H:%M') for dt in dated).most_common(3)}
    occupied = {datetime.fromisoformat(row['publish_at']).astimezone(timezone.utc) for row in active}
    ordinary = [datetime.fromisoformat(row['publish_at']).astimezone(timezone.utc) for row in active
                if not fixed_date_suggested(row.get('title') or '', tags={'fixed_date': row.get('fixed_date') or ''})]
    after = max([now.astimezone(timezone.utc) + timedelta(seconds=60), *ordinary])
    return next((dt.astimezone(timezone.utc) for dt in sorted(set(dated))
                 if dt.strftime('%H:%M') in common and dt.astimezone(timezone.utc) > after
                 and dt.astimezone(timezone.utc) not in occupied), None)
