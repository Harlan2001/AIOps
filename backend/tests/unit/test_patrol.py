from datetime import datetime
from unittest.mock import Mock

from ai_ops.application import patrol


def test_isolated_tick(monkeypatch):
    stamp = datetime(2026, 12, 23, 12)
    monkeypatch.setattr(patrol, "clock", lambda: stamp)
    monkeypatch.setattr(
        patrol.repo, "pending", lambda at: [dict(id=1, owner=2, env=3, pid=4, code="dimple")]
    )
    monkeypatch.setattr(patrol.repo, "claim", Mock(side_effect=["live", None]))
    monkeypatch.setattr(patrol, "inspect", Mock(return_value=("review", [])))
    finish = Mock()
    monkeypatch.setattr(patrol.repo, "finish", finish)
    patrol.tick()
    patrol.tick()
    finish.assert_called_once_with((4, 3), 2, 1, stamp, "review", [])
    assert not patrol.automatic()


def test_unavailable_does_not_resolve(monkeypatch):
    monkeypatch.setattr(patrol, "run_preopen_job", lambda: {"status": "disabled"})
    assert patrol.inspect("iquant", "pre") == ("failed", [])


def test_manual_plan_seconds(monkeypatch):
    stamp = datetime(2026, 12, 23, 12, 0, 0, 900000)
    monkeypatch.setattr(patrol, "clock", lambda: stamp)
    enqueue = Mock(return_value=8)
    monkeypatch.setattr(patrol.repo, "enqueue", enqueue)
    monkeypatch.setattr(patrol, "execute", Mock())
    patrol.schedule("dimple", (1, 2), 1, "live")
    assert enqueue.call_args.args[3] == stamp.replace(microsecond=0)


def test_notices_show_stages_even_without_runs():
    stamp = datetime(2026, 12, 23, 12)
    summary = patrol.notice_summary([], [], {"total": 500}, stamp)
    assert list(summary["phases"]) == ["pre", "live", "post"]
    assert all(row["state"] == "idle" for row in summary["phases"].values())
    assert not summary["alerts"] and summary["observed"]["total"] == 500


def test_notices_keep_latest_result_and_unexecuted_plans_separate():
    stamp = datetime(2026, 12, 23, 12)

    def row(key, hour, state, finished=None, phase="live", day=23):
        return dict(
            id=key,
            due=stamp.replace(day=day, hour=hour),
            phase=phase,
            state=state,
            started=None,
            finished=stamp.replace(day=day, hour=finished) if finished else None,
        )

    rows = [
        row(1, 8, "normal", 11),
        row(2, 9, "alert", 10),
        row(3, 12, "waiting"),
        row(4, 14, "waiting"),
        row(5, 16, "waiting"),
        row(6, 9, "normal", 10, "pre", 22),
        row(7, 15, "waiting", phase="post"),
        row(8, 9, "waiting", phase="pre", day=24),
    ]
    phases = patrol.notice_summary(rows, [], {"total": 0}, stamp)["phases"]
    assert phases["pre"] == dict(state="idle", checked_at=None, missed=0, upcoming=None)
    assert phases["live"] == dict(
        state="normal", checked_at=stamp.replace(hour=11), missed=1, upcoming=stamp.replace(hour=14)
    )
    assert phases["post"]["upcoming"].hour == 15
