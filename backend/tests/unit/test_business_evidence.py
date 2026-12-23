from ai_ops.application.business import series, tech


def test_compare_history_only():
    history = [(f"2026120{i}", i) for i in range(8, 0, -1)]
    result = series("x", "y", "20261209", [("20261209", 900), *history])
    assert result["today"] == 900 and result["average"] == 4 and result["difference"] == 4
    assert result["percent"] == 100
    assert "difference" not in series("x", "y", "20261209", history[:7])
    assert "average" not in series("x", "y", "20261209", history[:-1] + [("20261201", None)])


def test_no_snapshot():
    assert all(r["state"] == "unknown" for r in tech("20261223", None))
