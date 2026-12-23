"""AIOps 独立事务。业务只读库不作备用连接。"""

import secrets
from contextlib import contextmanager

from ai_ops.config import load_config


class WorkspaceError(Exception):
    """仅携带脱敏的应用库故障提示。"""


@contextmanager
def transaction():
    import pymysql

    try:
        cfg = load_config("mysql", required=True)
        if cfg["database"] != "error_kb":
            raise ValueError
        conn = pymysql.connect(
            **cfg,
            charset="utf8mb4",
            connect_timeout=4,
            read_timeout=8,
            write_timeout=8,
            local_infile=False,
            cursorclass=pymysql.cursors.DictCursor,
        )
    except Exception:
        raise WorkspaceError("无法连接 AIOps 应用库") from None
    try:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT DATABASE() AS db")
            if cur.fetchone()["db"] != "error_kb":
                raise WorkspaceError("应用库不匹配")
            yield cur
            conn.commit()
    except pymysql.MySQLError:
        raise WorkspaceError("应用库操作未完成，请核对连接及表结构") from None


def audit(cur, uid, action, key="", scope=None, outcome="ok"):
    p, e = scope or (None, None)
    cur.execute(
        """INSERT INTO aiops_audit_log
      (actor_id,platform_id,environment_id,action,object_key,trace_id,outcome)
      VALUES(%s,%s,%s,%s,%s,%s,%s)""",
        (uid, p, e, action, str(key)[:128], secrets.token_hex(16), outcome),
    )


def identity(cur, uid, version):
    cur.execute(
        """SELECT u.id,u.display_name name,l.must_change,l.is_admin FROM aiops_user u
        JOIN aiops_login l ON u.id=l.user_id
        WHERE u.id=%s AND u.status='active' AND l.version=%s""",
        (uid, version),
    )
    row = cur.fetchone()
    if not row:
        return None
    cur.execute(
        """SELECT p.code,p.id pid,e.id eid FROM aiops_user_platform g
      JOIN aiops_platform p ON g.platform_id=p.id AND p.enabled=1
      JOIN aiops_environment e ON e.id=g.environment_id AND e.platform_id=p.id AND e.enabled=1
      WHERE g.user_id=%s AND g.status='active' AND g.role_code='operator' AND e.code='intranet'
      AND (g.valid_from IS NULL OR g.valid_from<=NOW()) AND (g.valid_until IS NULL OR g.valid_until>NOW())""",
        (uid,),
    )
    return dict(
        row, scopes={r["code"]: (r["pid"], r["eid"]) for r in cur.fetchall()}, version=version
    )


def grant_user(cur, name, encoded, platforms, admin=False):
    cur.execute(
        "INSERT INTO aiops_user(provider,subject_id,display_name) VALUES ('local',%s,%s)",
        (name, name),
    )
    uid = cur.lastrowid
    cur.execute(
        "INSERT INTO aiops_login(user_id,pass_hash,is_admin) VALUES(%s,%s,%s)",
        (uid, encoded, admin),
    )
    for platform in platforms:
        cur.execute(
            """INSERT INTO aiops_user_platform(user_id,platform_id,environment_id,role_code,status)
          SELECT %s,p.id,e.id,'operator','active' FROM aiops_platform p JOIN aiops_environment e
          ON p.id=e.platform_id WHERE p.code=%s AND e.code='intranet' AND p.enabled AND e.enabled""",
            (uid, platform),
        )
        if cur.rowcount != 1:
            raise WorkspaceError("平台环境未启用")
    return uid
