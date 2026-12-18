"""Camera-scoped summaries over the journal's chronological metadata index."""
from collections import Counter
from datetime import date, datetime, timedelta

from .library import _bounds, _name_key


def insights(library, day="", offset_minutes=0, camera="", latitude=None, zone_name=""):
    _, _, zone = _bounds(day, day, offset_minutes, zone_name)
    today = datetime.now(zone).date()
    end = date.fromisoformat(day) if day else today
    start = end - timedelta(days=min(6, end.toordinal() - 1))
    # Use the most recent meteorological spring, including one still in progress.
    spring_month = 9 if (latitude or 0) < 0 else 3
    spring = date(today.year - (today.month < spring_month), spring_month, 1)
    spring_end = date(spring.year, spring_month + 3, 1)
    hours = [[0] * 24 for _ in range(7)]
    days, monthly, weekly = Counter(), Counter(), Counter()
    first, regular_days = {}, {}
    favorites, new, best = [], [], {}
    tenth = hundredth = returning = None
    sightings = week_count = 0
    for row in library._camera_rows(camera):
        if not row["timestamp"]:
            continue
        local = row["timestamp"].astimezone(zone)
        when = local.date()
        days[when.isoformat()] += 1
        # A bird seen and heard in one clip counts once. Different species in
        # the clip get separate life-list entries but share one activity cell.
        seen = set()
        for observation in row["observations"]:
            key = _name_key(observation["name"])
            if key in seen:
                continue
            seen.add(key)
            if key not in first:
                first[key] = {"name": observation["name"], "date": when.isoformat(),
                              "id": row["id"], "source": observation["label"], "count": 0}
                if len(first) == 10:
                    tenth = first[key]
                if start <= when <= end:
                    new.append(first[key])
            elif (returning is None and spring <= when < spring_end and when <= today
                  and first[key]["date"] < spring.isoformat()):
                returning = {"name": first[key]["name"], "id": row["id"], "date": when.isoformat()}
            first[key]["count"] += 1
            if today.replace(day=1) <= when <= today:
                monthly[key] += 1
            if start <= when <= end:
                weekly[key] += 1
                regular_days.setdefault(key, set()).add(when)
        if not seen:
            continue
        hours[local.weekday()][local.hour] += 1
        sightings += 1
        if sightings == 100:
            hundredth = {"id": row["id"], "date": when.isoformat()}
        if start <= when <= end:
            week_count += 1
            if row["favorite"]:
                favorites.append(row)
            if row["thumb"] and row["score"] >= best.get(row["display_species"], {}).get("score", -1):
                best[row["display_species"]] = row

    leader = next(iter(monthly.most_common(1)), None)
    return {
        "days": days, "hours": hours,
        "life": {"birds": list(first.values()), "sightings": sightings, "tenth": tenth,
                 "hundredth": hundredth, "returning": returning, "spring_year": spring.year,
                 "monthly": {"name": first[leader[0]]["name"], "count": leader[1]} if leader else None},
        "week": {"start": start.isoformat(), "end": end.isoformat(), "sightings": week_count,
                 "species": len(weekly), "new": new, "favorites": len(favorites),
                 "regulars": [{"name": first[key]["name"], "count": count, "days": len(regular_days[key])}
                              for key, count in weekly.most_common() if len(regular_days[key]) >= 2][:5]},
        "highlights": library._hydrate(favorites[-3:][::-1] or
                                      sorted(best.values(), key=lambda r: r["score"], reverse=True)[:3]),
    }
