"""首批应用表。默认只输出 SQL，显式选择离线验收或在已授权的 error_kb 建表。"""
import argparse
import sqlite3
from pathlib import Path

from ai_ops import paths
from ai_ops.config import load_config

# 只维护一套列和约束。使用复合外键保证授权范围、回复、运行和证据归属一致。
TABLES = {
    "user": """
    provider VARCHAR(64) NOT NULL, subject_id VARCHAR(191) NOT NULL,
    display_name VARCHAR(128) NOT NULL, status VARCHAR(24) NOT NULL DEFAULT 'active',
    UNIQUE (provider, subject_id)""",
    "platform": """
    code VARCHAR(64) NOT NULL UNIQUE, adapter VARCHAR(64) NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT FALSE""",
    "environment": """
    platform_id BIGINT NOT NULL, code VARCHAR(64) NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT FALSE, UNIQUE (platform_id, code),
    UNIQUE (id, platform_id), FOREIGN KEY (platform_id) REFERENCES aiops_platform(id)""",
    "user_platform": """
    user_id BIGINT NOT NULL, platform_id BIGINT NOT NULL, environment_id BIGINT NOT NULL,
    role_code VARCHAR(64) NOT NULL, status VARCHAR(24) NOT NULL DEFAULT 'disabled',
    valid_from DATETIME, valid_until DATETIME,
    UNIQUE (user_id, platform_id, environment_id, role_code),
    FOREIGN KEY (user_id) REFERENCES aiops_user(id),
    FOREIGN KEY (environment_id, platform_id) REFERENCES aiops_environment(id, platform_id)""",
    "audit_log": """
    actor_id BIGINT, platform_id BIGINT, environment_id BIGINT, action VARCHAR(96) NOT NULL,
    object_type VARCHAR(64), object_key VARCHAR(128), trace_id VARCHAR(96) NOT NULL,
    outcome VARCHAR(32) NOT NULL, reason_summary TEXT""",
    "conversation": """
    owner_id BIGINT NOT NULL, platform_id BIGINT NOT NULL, environment_id BIGINT NOT NULL,
    mode VARCHAR(32) NOT NULL, title VARCHAR(255) NOT NULL,
    last_active_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (owner_id) REFERENCES aiops_user(id),
    FOREIGN KEY (environment_id, platform_id) REFERENCES aiops_environment(id, platform_id)""",
    "diagnosis_task": """
    conversation_id BIGINT NOT NULL, initiator_id BIGINT NOT NULL,
    request_key VARCHAR(128) NOT NULL, question TEXT NOT NULL, status VARCHAR(32) NOT NULL,
    UNIQUE (conversation_id, request_key), UNIQUE (id, conversation_id),
    FOREIGN KEY (conversation_id) REFERENCES aiops_conversation(id),
    FOREIGN KEY (initiator_id) REFERENCES aiops_user(id)""",
    "message": """
    conversation_id BIGINT NOT NULL, seq_no BIGINT NOT NULL, task_id BIGINT, reply_to BIGINT,
    role_code VARCHAR(32) NOT NULL, body MEDIUMTEXT NOT NULL, request_key VARCHAR(128) NOT NULL,
    UNIQUE (conversation_id, seq_no), UNIQUE (conversation_id, request_key),
    UNIQUE (id, conversation_id),
    FOREIGN KEY (conversation_id) REFERENCES aiops_conversation(id),
    FOREIGN KEY (task_id, conversation_id) REFERENCES aiops_diagnosis_task(id, conversation_id),
    FOREIGN KEY (reply_to, conversation_id) REFERENCES aiops_message(id, conversation_id)""",
    "agent_run": """
    task_id BIGINT NOT NULL, request_key VARCHAR(128) NOT NULL, actor_id BIGINT NOT NULL,
    status VARCHAR(32) NOT NULL, rule_version VARCHAR(96) NOT NULL,
    started_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, finished_at DATETIME,
    UNIQUE (task_id, request_key), UNIQUE (id, task_id),
    FOREIGN KEY (task_id) REFERENCES aiops_diagnosis_task(id),
    FOREIGN KEY (actor_id) REFERENCES aiops_user(id)""",
    "agent_step": """
    run_id BIGINT NOT NULL, seq_no INT NOT NULL, attempt INT NOT NULL DEFAULT 1,
    step_code VARCHAR(96) NOT NULL, status VARCHAR(32) NOT NULL, summary TEXT,
    UNIQUE (run_id, seq_no, attempt), UNIQUE (id, run_id),
    FOREIGN KEY (run_id) REFERENCES aiops_agent_run(id)""",
    "diagnosis_result": """
    task_id BIGINT NOT NULL, run_id BIGINT NOT NULL, revision INT NOT NULL,
    facts JSON NOT NULL, conclusion TEXT NOT NULL, gaps JSON, advice JSON,
    UNIQUE (task_id, revision), UNIQUE (id, run_id),
    FOREIGN KEY (run_id, task_id) REFERENCES aiops_agent_run(id, task_id)""",
    "diagnosis_evidence": """
    result_id BIGINT NOT NULL, run_id BIGINT NOT NULL, step_id BIGINT,
    source_type VARCHAR(48) NOT NULL, source_ref VARCHAR(255), observed_at DATETIME,
    collected_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, summary TEXT NOT NULL,
    FOREIGN KEY (result_id, run_id) REFERENCES aiops_diagnosis_result(id, run_id),
    FOREIGN KEY (step_id, run_id) REFERENCES aiops_agent_step(id, run_id)""",
}
INDEXES = {
    "audit_log": ["trace_id", "actor_id, created_at"],
    "conversation": ["owner_id, platform_id, environment_id, last_active_at"],
}


def statements(phase=2, *, offline=False):
    """按依赖顺序创建。明确限定库名，不修改任何同名既有对象。"""
    pk = "INTEGER PRIMARY KEY" if offline else "BIGINT PRIMARY KEY AUTO_INCREMENT"
    for name, columns in list(TABLES.items())[:5 if phase == 1 else 12]:
        table = "aiops_" + name
        indexes = INDEXES.get(name, [])
        if not offline:
            for fields in indexes:
                columns += f", INDEX ({fields})"
        options = "" if offline else " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin"
        yield (f"CREATE TABLE IF NOT EXISTS {table} (\n    id {pk}, "
               f"created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,{columns}\n){options}")
        if offline:
            for i, fields in enumerate(indexes):
                yield f"CREATE INDEX IF NOT EXISTS ix_{table}_{i} ON {table} ({fields})"


def seed_demo(cur, *, offline=False):
    """仅追加带演示标识的独立记录，不授予真实权限。整批失败时由连接回滚。"""
    cur.execute("SELECT id FROM aiops_user WHERE provider='demo' AND subject_id='sample-v1'")
    if cur.fetchone():
        return

    def insert(name, **fields):
        if name not in TABLES:
            raise ValueError("非项目表")
        markers = ", ".join(["?" if offline else "%s"] * len(fields))
        cur.execute(f"INSERT INTO aiops_{name} ({', '.join(fields)}) VALUES ({markers})",
                    tuple(fields.values()))
        return cur.lastrowid

    user = insert("user", provider="demo", subject_id="sample-v1",
                  display_name="模拟值班员", status="disabled")
    for adapter, title in (("iquant", "交易频次异常"), ("dimple", "合约结算价缺失")):
        platform = insert("platform", code="demo-" + adapter, adapter=adapter, enabled=0)
        env = insert("environment", platform_id=platform, code="demo", enabled=0)
        scope = dict(platform_id=platform, environment_id=env)
        insert("user_platform", user_id=user, **scope, role_code="viewer", status="disabled")
        conversation = insert("conversation", owner_id=user, **scope, mode="rule",
                              title="[模拟] " + title)
        task = insert("diagnosis_task", conversation_id=conversation, initiator_id=user,
                      request_key="sample-1", question=title, status="completed")
        msg = insert("message", conversation_id=conversation, seq_no=1, task_id=task,
                     role_code="user", body=title, request_key="sample-question")
        run = insert("agent_run", task_id=task, actor_id=user, request_key="run-1",
                     status="completed", rule_version="demo-v1")
        step = insert("agent_step", run_id=run, seq_no=1, step_code="match",
                      status="completed", summary="模拟规则匹配")
        conclusion = "仅有模拟输入，需补充业务快照"
        result = insert("diagnosis_result", task_id=task, run_id=run, revision=1,
                        facts='["模拟场景"]', conclusion=conclusion, gaps='["业务快照"]')
        insert("diagnosis_evidence", result_id=result, run_id=run, step_id=step,
               source_type="demo", source_ref="sample-1", summary=title)
        insert("message", conversation_id=conversation, seq_no=2, task_id=task, reply_to=msg,
               role_code="assistant", body=conclusion, request_key="sample-reply")
        insert("audit_log", actor_id=user, **scope, action="demo.seed",
               object_type="task", object_key=str(task), trace_id="demo-" + adapter, outcome="ok")


def offline_build(path, phase=2, *, demo=False):
    """仅在隔离的本机验收文件中验证结构，不作为运行时持久化或故障回退。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        for sql in statements(phase, offline=True):
            conn.execute(sql)
        if demo:
            seed_demo(conn.cursor(), offline=True)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("离线外键校验失败")
        for name in list(TABLES)[:5 if phase == 1 else 12]:
            conn.execute(f"SELECT id, created_at FROM aiops_{name} LIMIT 0")
    conn.close()


def register_platforms(cur):
    """只补缺少的平台代码。重复执行不覆盖启用状态，不授予任何访问权限。"""
    for code in ("dimple", "iquant"):
        cur.execute("SELECT adapter FROM aiops_platform WHERE code=%s", (code,))
        existing = cur.fetchone()
        if existing is None:
            cur.execute("INSERT INTO aiops_platform (code, adapter, enabled) VALUES (%s, %s, 0)",
                        (code, code))
        elif existing != (code,):
            raise ValueError("平台代码与既有适配器不一致")


def apply_mysql(phase, *, demo=False, register=False):
    cfg = load_config("mysql", required=True)
    if cfg["database"] != "error_kb":
        raise ValueError("仅允许 error_kb")
    import pymysql

    # 连接只选择授权库。DDL 会逐条提交，在首条错误处停止，不清表或自动回滚。
    with pymysql.connect(**cfg, charset="utf8mb4", connect_timeout=5,
                         read_timeout=15, write_timeout=15) as conn, conn.cursor() as cur:
        cur.execute("SELECT DATABASE()")
        if cur.fetchone() != ("error_kb",):
            raise ValueError("当前库不匹配")
        for name, sql in zip(TABLES, statements(phase)):
            cur.execute(sql)
            cur.execute(f"SELECT id, created_at FROM aiops_{name} LIMIT 0")
            print("可读取 aiops_" + name)
        if register:
            register_platforms(cur)
            conn.commit()
        if demo:
            seed_demo(cur)
            conn.commit()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase", type=int, choices=(1, 2), default=2)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--offline", action="store_true")
    parser.add_argument("--demo", action="store_true", help="追加两组禁用的演示数据")
    parser.add_argument("--register-platforms", action="store_true", help="只补齐两个禁用的平台代码")
    args = parser.parse_args()
    if args.register_platforms and (not args.apply or args.demo):
        parser.error("登记平台须配合 --apply 使用，不能与 --demo 混用")
    if args.demo and (args.phase != 2 or not (args.offline or args.apply)):
        parser.error("模拟数据需要第二阶段全部表并指定 --offline 或 --apply")
    if args.offline:
        path = Path(paths.REPO_ROOT) / "var/local-run/acceptance/core.sqlite3"
        offline_build(path, args.phase, demo=args.demo)
        print("离线结构已就绪", path)
    elif args.apply:
        try:
            apply_mysql(args.phase, demo=args.demo, register=args.register_platforms)
        except Exception as exc:
            raise SystemExit(f"建表中止（{type(exc).__name__}），请检查配置、驱动和权限") from None
    else:
        print("USE error_kb;")
        for sql in statements(args.phase):
            print(sql + ";")


if __name__ == "__main__":
    main()
