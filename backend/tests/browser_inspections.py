"""浏览器验收专用。标准输入只接受固定巡检操作，不启动 HTTP 服务和应用生命周期。"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory


def run(root):
    for key in list(os.environ):
        if key.startswith("AIOPS_"):
            del os.environ[key]
    for kind in ("CONFIG", "STATE", "REPORTS"):
        folder = root / kind
        folder.mkdir()
        os.environ[f"AIOPS_{kind}_DIR"] = str(folder)

    from fastapi.testclient import TestClient

    from ai_ops.api import app
    from ai_ops.application import investigation
    from ai_ops.iquant import workflow
    from ai_ops.paths import state_file

    # 仅此隔离子进程使用内存替身，保留请求校验、图中断与版本领取的真实路径。
    app.state.service = object()
    investigation._inspect = lambda *_: {"core_investigation": True, "type": {"id": "iquant_log_clear_curve_missing"}}
    workflow.report_analysis.explain = lambda *_: None

    def simulated_core(text, diagnostic, query_database=False):
        return {"title": "模拟曲线核查", "status": "observed", "facts": [], "evidence": [],
                "pending": [], "detail": "脱敏样例", "recovery": [],
                "snapshot": {"status": "ok" if query_database else "ready", "sql": "mock",
                             "target": {"database": "demo", "environment": "offline"},
                             "detail": "模拟核对完成" if query_database else "等待确认"}}

    workflow.iquant_core.run = simulated_core
    client = TestClient(app)
    stamp = datetime.now(timezone(timedelta(hours=8))).isoformat()
    cases = {"board_missing": ("pre", 2, 0), "volume": ("live", 125, 120), "clearing": ("post", 42, 35)}
    for line in sys.stdin.buffer:
        msg = json.loads(line)
        platform = msg["platform"]
        if platform not in ("iquant", "dimple"):
            raise ValueError("平台不匹配")
        if "case" in msg:
            metric = msg["case"]
            path = state_file(platform + "_business_checks")
            if metric == "broken":
                path.write_text("{", encoding="utf8")
            else:
                phase, value, limit = cases[metric]
                point = {"value": limit if msg.get("normal") else value, "limit": limit}
                if metric == "volume":
                    point.update(baseline=[90, 95, 100, 105, 110], band_pct=20)
                snapshot = {"platform": platform, "source": "mock", phase: {"checked_at": stamp, metric: point}}
                example = {"source_id": "offline-1", "service": "scheduler", "pattern": "unknown",
                           "scope": "demo", "occurred_at": stamp}
                snapshot["mock_events"] = [example, example]
                counts = {
                    "board_missing": {"expected": 10, "generated": 9, "published": 8},
                    "volume": {"reported": 125, "distinct": 119},
                    "clearing": {"waiting_minutes": 8, "processing_minutes": 30},
                }
                log = {"platform": platform, "metric": metric, "source": "mock", "checked_at": stamp,
                       **counts[metric]}
                if metric == "board_missing":
                    log["trace_id"] = "sample"
                    log["records"] = [{"platform": platform, "trace_id": "sample", "checked_at": stamp,
                                       "service": service, "count": count}
                                      for service, count in (("plan", 10), ("generator", 9), ("publisher", 8))]
                state_file(f"{platform}_{metric}_mock_log").write_text(json.dumps(log), encoding="utf8")
                path.write_text(json.dumps(snapshot), encoding="utf8")
            print("{}", flush=True)
            continue
        if "technical" in msg and platform == "iquant":
            result = client.post("/v1/diagnose/workflow", json=msg["technical"])
        elif "source" in msg:
            result = client.get("/v1/inspections/report", params=msg)
        elif "report_id" in msg:
            result = client.post("/v1/inspections/feedback", json=msg)
        elif "group_id" in msg:
            result = client.post("/v1/inspections/unknown", json=msg)
        elif "limit" in msg:
            result = client.post("/v1/inspections/threshold", json=msg)
        elif "phase" in msg:
            result = client.post("/v1/inspections/plans", json=msg)
        elif "plans" in msg:
            result = client.get("/v1/inspections/plans", params={"platform": platform})
        elif "operation" in msg:
            result = client.post("/v1/inspections/handling", json=msg)
        elif "action" in msg:
            result = client.post("/v1/inspections/action", json=msg)
        elif "question" in msg:
            result = client.post("/v1/inspections/ask", json=msg)
        elif "decision" in msg:
            result = client.post("/v1/inspections/review", json=msg)
        else:
            result = client.get("/v1/inspections", params=msg)
        print(json.dumps({"status": result.status_code, "json": result.json()}), flush=True)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="aiops-browser-") as temp:
        run(Path(temp))
