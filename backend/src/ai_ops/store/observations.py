"""以原始记录定位信息幂等归档。同一天重新采样不重复计数。"""

import json

from ai_ops.store.workspace import audit, transaction


def append(uid, scope, day, stamp, items, details):
    env = scope[1]
    with transaction() as cur:
        added = 0
        for item in items:
            cur.execute(
                """INSERT INTO aiops_observation(env,day,collected,source,service,event_key,group_key,trace,occurred,summary)
             VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE id=id""",
                (env, day, stamp, *item),
            )
            added += int(cur.rowcount == 1)
        cur.execute(
            "INSERT INTO aiops_sample(env,day,checked,details,added) VALUES(%s,%s,%s,%s,%s)",
            (env, day, stamp, json.dumps(details), added),
        )
        audit(cur, uid, "sample", cur.lastrowid, scope)
    return added


def _hourly(cur, env, day, services=None):
    """按微服务与小时汇总当日已采集异常，用于前端时段热力矩阵。"""
    sql = """SELECT service,SUBSTR(occurred,1,2) hour,COUNT(*) total
             FROM aiops_observation
             WHERE env=%s AND day=%s AND occurred IS NOT NULL AND occurred<>''"""
    params = [env, day]
    if services is not None:
        unique = sorted({s for s in services if s})
        if not unique:
            return []
        sql += " AND service IN (" + ",".join(["%s"] * len(unique)) + ")"
        params.extend(unique)
    sql += " GROUP BY service,SUBSTR(occurred,1,2) ORDER BY hour,service"
    cur.execute(sql, tuple(params))
    return [row for row in cur.fetchall() if row.get("hour") and len(str(row["hour"])) == 2]


def overview(env, day):
    with transaction() as cur:
        cur.execute(
            "SELECT checked,details,added FROM aiops_sample WHERE env=%s AND day=%s ORDER BY id DESC LIMIT 1",
            (env, day),
        )
        sample = cur.fetchone()
        if sample:
            sample["details"] = json.loads(sample["details"])
        cur.execute(
            """SELECT service,group_key,COUNT(*) total,MIN(occurred) first_at,MAX(occurred) last_at,
          MIN(summary) example FROM aiops_observation WHERE env=%s AND day=%s
          GROUP BY service,group_key ORDER BY total DESC,last_at DESC LIMIT 200""",
            (env, day),
        )
        groups = cur.fetchall()
        cur.execute(
            """SELECT service,COUNT(*) total,MAX(occurred) last_at FROM aiops_observation
          WHERE env=%s AND day=%s GROUP BY service ORDER BY total DESC""",
            (env, day),
        )
        services = cur.fetchall()
        return dict(
            day=day,
            sample=sample,
            groups=groups,
            services=services,
            hourly=_hourly(cur, env, day),
        )


def events(env, day, group, offset, service=None):
    filters = []
    params = [env, day]
    if group:
        filters.append("a.group_key=%s")
        params.append(group)
    if service:
        filters.append("a.service=%s")
        params.append(service)
    if not filters:
        return []
    with transaction() as cur:
        cur.execute(
            """SELECT a.id,a.service,a.occurred,a.summary,a.collected,
            (SELECT GROUP_CONCAT(DISTINCT b.service) FROM aiops_observation b
              WHERE b.env=a.env AND b.day=a.day AND b.trace=a.trace AND b.service<>a.service) related
            FROM aiops_observation a WHERE a.env=%s AND a.day=%s AND """
            + " AND ".join(filters)
            + " ORDER BY a.occurred DESC,a.id DESC LIMIT 50 OFFSET %s",
            (*params, offset),
        )
        return cur.fetchall()


def watchlist(uid, env, day):
    """按个人关注项匹配当日全部采样，不受概况前 200 组的限制。"""
    with transaction() as cur:
        cur.execute(
            "SELECT checked,details FROM aiops_sample WHERE env=%s AND day=%s ORDER BY id DESC LIMIT 1",
            (env, day),
        )
        sample = cur.fetchone()
        cur.execute(
            """SELECT w.service,w.group_key,MIN(e.summary) example,
                      COUNT(a.id) total,MAX(a.occurred) last_at
               FROM aiops_monitor_watch w
               LEFT JOIN aiops_observation e ON e.env=w.env AND e.id=w.example_id
               LEFT JOIN aiops_observation a ON a.env=w.env AND a.day=%s AND a.service=w.service
                 AND (w.group_key='' OR a.group_key=w.group_key)
               WHERE w.owner=%s AND w.env=%s
               GROUP BY w.service,w.group_key ORDER BY last_at DESC,w.service,w.group_key""",
            (day, uid, env),
        )
        items = cur.fetchall()
        hourly = _hourly(cur, env, day, [row["service"] for row in items])
        return sample, items, hourly


def set_watch(uid, scope, day, service, group_key, active):
    """空分组代表整个服务。只保存分组样例的引用，取消时始终限定本人及当前环境。"""
    env = scope[1]
    key = (uid, env, service, group_key)
    with transaction() as cur:
        if active:
            example_id = None
            if group_key:
                cur.execute(
                    """SELECT id FROM aiops_observation WHERE env=%s AND day=%s
                       AND service=%s AND group_key=%s LIMIT 1""",
                    (env, day, service, group_key),
                )
                example = cur.fetchone()
                if not example:
                    return False
                example_id = example["id"]
            cur.execute(
                """INSERT INTO aiops_monitor_watch(owner,env,service,group_key,example_id)
                   VALUES(%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE example_id=%s""",
                (*key, example_id, example_id),
            )
        else:
            cur.execute(
                """DELETE FROM aiops_monitor_watch
                   WHERE owner=%s AND env=%s AND service=%s AND group_key=%s""",
                key,
            )
        audit(cur, uid, "watch" if active else "unwatch", group_key or "service", scope)
        return True
