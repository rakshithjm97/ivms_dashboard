import sys
from pathlib import Path

_backend_dir = Path(__file__).resolve().parents[1]
if str(_backend_dir) not in sys.path:
    sys.path.insert(0, str(_backend_dir))

from services.insights import detect_anomalies, summarize_capacity
from services.variance import compute_variance_rows


class _Plan:
    def __init__(self, email, date, pod_name):
        self.email = email
        self.date = date
        self.pod_name = pod_name


class _Actual:
    def __init__(self, email, date, pod_name, dedicated_hours):
        self.email = email
        self.date = date
        self.pod_name = pod_name
        self.dedicated_hours = dedicated_hours


def test_compute_variance_rows_basic():
    plans = [_Plan("u@x.com", "2026-05-07", "POD-1"), _Plan("u@x.com", "2026-05-07", "POD-1")]
    actuals = [_Actual("u@x.com", "2026-05-07", "POD-1", 3.5)]
    rows = compute_variance_rows(plans, actuals)
    assert len(rows) == 1
    assert rows[0]["plannedEntries"] == 2
    assert rows[0]["actualHours"] == 3.5


def test_insights_helpers():
    rows = [
        {"podName": "POD-1", "plannedEntries": 2, "actualHours": 0, "slaBreach": True},
        {"podName": "POD-1", "plannedEntries": 1, "actualHours": 14, "slaBreach": False},
    ]
    anomalies = detect_anomalies(rows)
    assert len(anomalies) == 2
    cap = summarize_capacity(rows)
    assert len(cap) == 1
    assert cap[0]["podName"] == "POD-1"
