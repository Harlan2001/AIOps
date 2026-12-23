from ai_ops.application import observations as obs


def test_observation_identity(monkeypatch):
    records = []

    def collect(day, emit):
        for key in [1, 2, 1]:
            emit(
                "log",
                "service",
                "2026-12-23 12:21:15",
                "password=example",
                [key],
                "similar",
                "abcdef123456",
            )
        return []

    monkeypatch.setattr(obs.iquant, "collect", collect)
    monkeypatch.setattr(
        obs.repo, "append", lambda uid, scope, day, stamp, items, details: records.extend(items)
    )
    monkeypatch.setattr(obs.repo, "overview", lambda *_: {})
    obs.sample("iquant", 1, (1, 1))
    assert len({row[2] for row in records}) == 2
    assert all(r[3] == "similar" and r[5] == "12:21:15" for r in records)
    assert "example" not in str(records) and "abcdef123456" not in str(records)
