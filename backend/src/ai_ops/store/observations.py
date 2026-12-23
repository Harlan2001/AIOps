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
        return dict(day=day, sample=sample, groups=groups, services=cur.fetchall())


def events(env, day, group, offset):
    with transaction() as cur:
        cur.execute(
            """SELECT a.id,a.service,a.occurred,a.summary,a.collected,
            (SELECT GROUP_CONCAT(DISTINCT b.service) FROM aiops_observation b
              WHERE b.env=a.env AND b.day=a.day AND b.trace=a.trace AND b.service<>a.service) related
            FROM aiops_observation a WHERE a.env=%s AND a.day=%s AND a.group_key=%s
            ORDER BY a.occurred DESC,a.id DESC LIMIT 50 OFFSET %s""",
            (env, day, group, offset),
        )
        return cur.fetchall()
