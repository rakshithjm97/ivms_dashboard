from collections import defaultdict


def compute_variance_rows(plan_rows, actual_rows):
    plan_map = defaultdict(int)
    for p in plan_rows:
        plan_map[((p.email or "").lower(), (p.date or ""), (p.pod_name or "").strip())] += 1

    actual_map = defaultdict(float)
    for a in actual_rows:
        try:
            hours = float(a.dedicated_hours or 0)
        except Exception:
            hours = 0.0
        actual_map[((a.email or "").lower(), (a.date or ""), (a.pod_name or "").strip())] += hours

    rows = []
    keys = set(plan_map.keys()) | set(actual_map.keys())
    for em, dt, pod in sorted(keys):
        planned_entries = plan_map.get((em, dt, pod), 0)
        actual_hours = round(actual_map.get((em, dt, pod), 0.0), 2)
        rows.append(
            {
                "email": em,
                "date": dt,
                "podName": pod,
                "plannedEntries": planned_entries,
                "actualHours": actual_hours,
                "varianceScore": round(actual_hours - planned_entries, 2),
                "slaBreach": planned_entries > 0 and actual_hours <= 0,
            }
        )
    return rows
