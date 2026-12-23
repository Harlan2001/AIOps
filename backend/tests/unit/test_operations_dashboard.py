from datetime import datetime

from ai_ops.application import dashboard as view


def test_no_sample_is_not_zero(monkeypatch):
    stamp = datetime(2026, 12, 23, 12)
    monkeypatch.setattr(view.patrol, "clock", lambda: stamp)
    monkeypatch.setattr(
        view.dashboard, "totals", lambda *args: dict(trend=[dict(day=stamp.date(), total=0)])
    )
    monkeypatch.setattr(
        view.observations, "overview", lambda *args: dict(sample=None, groups=[], services=[])
    )
    monkeypatch.setattr(view.business, "summary", lambda p: {})
    for days in (7, 30):
        points = view.summary("dimple", 5, days)["trend"]
        assert len(points) == days and points[-1]["total"] == 0
        assert all(point["total"] is None for point in points[:-1])
