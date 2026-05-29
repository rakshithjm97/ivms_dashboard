from collections import defaultdict


def summarize_capacity(rows):
    by_pod = defaultdict(lambda: {"podName": "", "plannedEntries": 0, "actualHours": 0.0})
    for r in rows:
        pod = r.get("podName") or "Unassigned"
        by_pod[pod]["podName"] = pod
        by_pod[pod]["plannedEntries"] += int(r.get("plannedEntries") or 0)
        by_pod[pod]["actualHours"] += float(r.get("actualHours") or 0)
    out = []
    for pod in sorted(by_pod.keys()):
        item = by_pod[pod]
        avg = item["actualHours"] / max(1, item["plannedEntries"])
        item["forecastHoursNextDay"] = round(avg * max(1, item["plannedEntries"]), 2)
        item["actualHours"] = round(item["actualHours"], 2)
        out.append(item)
    return out


def detect_anomalies(rows):
    anomalies = []
    for r in rows:
        if r.get("slaBreach"):
            anomalies.append({**r, "type": "sla_breach"})
        elif float(r.get("actualHours") or 0) > 12:
            anomalies.append({**r, "type": "high_hours"})
    return anomalies
