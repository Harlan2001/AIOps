"""一次性巡检计划和告警。计划与执行共用一条记录，按环境加锁串行更新事件。"""

import json

from ai_ops.store.workspace import audit, transaction


def enqueue(scope, uid, phase, due, mode):
    with transaction() as cur:
        cur.execute(
            """INSERT INTO aiops_patrol(env,owner,phase,due,mode,state)
           VALUES(%s,%s,%s,%s,%s,'waiting')""",
            (scope[1], uid, phase, due, mode),
        )
        key = cur.lastrowid
        audit(cur, uid, "plan", key, scope)
        return key


def claim(env, key, stamp):
    with transaction() as cur:
        cur.execute(
            """UPDATE aiops_patrol SET state='running',started=%s
            WHERE id=%s AND env=%s AND state='waiting' AND due<=%s AND due>=DATE(%s)""",
            (stamp, key, env, stamp, stamp),
        )
        if not cur.rowcount:
            return None
        cur.execute("SELECT phase FROM aiops_patrol WHERE id=%s", (key,))
        return cur.fetchone()["phase"]


def pending(stamp):
    with transaction() as cur:
        cur.execute(
            """SELECT t.id,t.owner,t.env,p.id pid,p.code FROM aiops_patrol t
          JOIN aiops_environment e ON e.id=t.env AND e.enabled AND e.code='intranet'
          JOIN aiops_platform p ON e.platform_id=p.id AND p.enabled
          JOIN aiops_user u ON u.id=t.owner AND u.status='active'
          JOIN aiops_user_platform g ON g.user_id=t.owner AND g.environment_id=e.id AND g.status='active'
            AND g.role_code='operator' AND (g.valid_from IS NULL OR g.valid_from<=NOW())
            AND (g.valid_until IS NULL OR g.valid_until>NOW())
          WHERE t.mode='plan' AND t.state='waiting' AND t.due BETWEEN DATE(%s) AND %s
          AND p.code IN ('dimple','iquant') ORDER BY t.due LIMIT 6""",
            (stamp, stamp),
        )
        return cur.fetchall()


def finish(scope, uid, key, stamp, state, items):
    env = scope[1]
    with transaction() as cur:
        cur.execute("SELECT id FROM aiops_environment WHERE id=%s FOR UPDATE", (env,))
        cur.fetchone()
        cur.execute(
            """UPDATE aiops_patrol SET state=%s,finished=%s,evidence=%s
          WHERE id=%s AND env=%s AND state='running'""",
            (state, stamp, json.dumps(items), key, env),
        )
        if not cur.rowcount:
            return
        for item in items:
            if item["state"] not in ("alert", "normal") or (
                state == "failed" and item["state"] == "normal"
            ):
                continue
            metric = item["key"]
            # 累计型报警在新交易日另起事件，避免昨天已处置的记录遮住今天的异常。
            if not item.get("recoverable"):
                metric += "-" + stamp.strftime("%Y%m%d")
            cur.execute(
                """SELECT id,seen,closed FROM aiops_incident WHERE env=%s AND metric=%s
               ORDER BY id DESC LIMIT 1 FOR UPDATE""",
                (env, metric),
            )
            last = cur.fetchone()
            if last and (last["closed"] or last["seen"]) >= stamp:
                continue
            if item["state"] == "alert":
                if last and not last["closed"]:
                    cur.execute(
                        """UPDATE aiops_incident SET seen=%s,hits=hits+1,evidence=%s,revision=revision+1
                         WHERE id=%s""",
                        (stamp, json.dumps(item), last["id"]),
                    )
                else:
                    cur.execute(
                        """INSERT INTO aiops_incident(env,metric,title,opened,seen,evidence)
                      VALUES(%s,%s,%s,%s,%s,%s)""",
                        (env, metric, item["name"], stamp, stamp, json.dumps(item)),
                    )
            elif last and not last["closed"] and item.get("recoverable"):
                cur.execute(
                    "UPDATE aiops_incident SET closed=%s,revision=revision+1 WHERE id=%s",
                    (stamp, last["id"]),
                )
        audit(cur, uid, "patrol_result", key, scope, state)


def handle(scope, uid, key, revision, action, note, stamp):
    with transaction() as cur:
        cur.execute(
            """SELECT id FROM aiops_incident WHERE env=%s AND id=%s AND revision=%s AND closed IS NULL FOR UPDATE""",
            (scope[1], key, revision),
        )
        if not cur.fetchone():
            return False
        fragment = {
            "ack": "handler=%s,ack_at=%s",
            "mute": "muted_until=DATE_ADD(%s,INTERVAL 1 HOUR)",
            "urgent": "urgent=1",
            "note": "handler=%s",
            "done": "handled_at=%s,handler=%s",
        }[action]
        args = {
            "ack": (uid, stamp),
            "mute": (stamp,),
            "urgent": (),
            "note": (uid,),
            "done": (stamp, uid),
        }[action]
        cur.execute(
            f"UPDATE aiops_incident SET {fragment},revision=revision+1 WHERE id=%s", (*args, key)
        )
        cur.execute(
            "INSERT INTO aiops_handling(incident,actor,operation,note,at_time) VALUES(%s,%s,%s,%s,%s)",
            (key, uid, action, note, stamp),
        )
        audit(cur, uid, "incident_" + action, key, scope)
        return True


def board(env, stamp):
    with transaction() as cur:
        cur.execute(
            """SELECT id,phase,due,mode,state,started,finished,evidence FROM aiops_patrol
            WHERE env=%s AND due>=DATE_SUB(DATE(%s),INTERVAL 7 DAY) AND due<DATE_ADD(DATE(%s),INTERVAL 2 DAY) ORDER BY due DESC LIMIT 80""",
            (env, stamp, stamp),
        )
        runs = list(cur.fetchall())
        for r in runs:
            r["evidence"] = json.loads(r["evidence"] or "[]")
            if r["state"] == "waiting" and r["due"] <= stamp:
                r["state"] = "missed" if r["due"].date() == stamp.date() else "expired"
        cur.execute(
            """SELECT a.*,u.display_name handler_name FROM aiops_incident a LEFT JOIN aiops_user u ON u.id=a.handler
            WHERE a.env=%s AND (a.closed IS NULL OR a.closed>=DATE(%s))
            ORDER BY a.closed IS NULL DESC,a.urgent DESC,a.seen DESC LIMIT 100""",
            (env, stamp),
        )
        alerts = list(cur.fetchall())
        for a in alerts:
            a["muted"] = bool(a["muted_until"] and a["muted_until"] > stamp)
            a["evidence"] = json.loads(a["evidence"])
        cur.execute(
            """SELECT h.incident,h.operation,h.at_time,h.note,u.display_name actor FROM aiops_handling h
           JOIN aiops_incident a ON h.incident=a.id JOIN aiops_user u ON u.id=h.actor
           WHERE a.env=%s ORDER BY h.id DESC LIMIT 100""",
            (env,),
        )
        return dict(runs=runs, alerts=alerts, notes=cur.fetchall())


def notice_rows(env, stamp):
    """只读取本环境的摘要，不在首页轮询全量证据、交接文本或发起采集。"""
    with transaction() as cur:
        cur.execute(
            """SELECT id,phase,due,state,started,finished FROM aiops_patrol
          WHERE env=%s AND due>=DATE(%s) AND due<DATE_ADD(DATE(%s),INTERVAL 1 DAY)
          ORDER BY id""",
            (env, stamp, stamp),
        )
        runs = cur.fetchall()
        cur.execute(
            """SELECT id,title,urgent,ack_at,seen,JSON_UNQUOTE(JSON_EXTRACT(evidence,'$.phase')) phase
            FROM aiops_incident WHERE env=%s AND closed IS NULL AND handled_at IS NULL
            AND (muted_until IS NULL OR muted_until<=%s)
            ORDER BY urgent DESC,seen DESC,id DESC LIMIT 100""",
            (env, stamp),
        )
        alerts = cur.fetchall()
        cur.execute(
            """SELECT COUNT(*) total,MAX(collected) collected FROM aiops_observation
          WHERE env=%s AND day=%s""",
            (env, stamp.date()),
        )
        return runs, alerts, cur.fetchone()
