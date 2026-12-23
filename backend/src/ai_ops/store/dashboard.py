"""仅聚合指定环境的现场采样、巡检及告警，不混入诊断和人工回放。"""

from ai_ops.store.workspace import transaction


def totals(env, stamp, start):
    day = stamp.date()
    with transaction() as cur:
        cur.execute(
            """SELECT s.day,s.checked,COUNT(o.id) total FROM
          (SELECT day,MAX(checked) checked FROM aiops_sample WHERE env=%s AND day BETWEEN %s AND %s
             AND (added>0 OR JSON_SEARCH(details,'one','已读取') IS NOT NULL
               OR JSON_SEARCH(details,'one','尾部采样') IS NOT NULL OR JSON_SEARCH(details,'one','仅最近500条') IS NOT NULL)
             GROUP BY day) s
          LEFT JOIN aiops_observation o ON o.day=s.day AND o.env=%s
          GROUP BY s.day,s.checked ORDER BY s.day""",
            (env, start, day, env),
        )
        trend = cur.fetchall()
        cur.execute(
            """SELECT COUNT(*) due,COUNT(CASE WHEN finished IS NOT NULL THEN 1 END) finished,
            COUNT(CASE WHEN state='failed' THEN 1 END) failed,
            COUNT(CASE WHEN state='waiting' THEN 1 END) missed,
            COUNT(CASE WHEN state='alert' THEN 1 END) abnormal,
            COUNT(CASE WHEN state='review' THEN 1 END) review_count
            FROM aiops_patrol WHERE env=%s AND due BETWEEN %s AND %s""",
            (env, day, stamp),
        )
        runs = cur.fetchone()
        cur.execute(
            """SELECT COUNT(CASE WHEN closed IS NULL AND ack_at IS NULL AND handled_at IS NULL THEN 1 END) pending,
          COUNT(CASE WHEN closed IS NULL THEN 1 END) unresolved,
          COUNT(CASE WHEN closed>=%s THEN 1 END) recovered,
          COUNT(CASE WHEN handled_at>=%s THEN 1 END) handled,
          AVG(CASE WHEN closed>=%s THEN TIMESTAMPDIFF(SECOND,opened,closed) END) recovery_seconds,
          COUNT(CASE WHEN seen>=%s AND hits>1 THEN 1 END) repeated
          FROM aiops_incident WHERE env=%s""",
            (day, day, day, day, env),
        )
        return dict(trend=trend, runs=runs, work=cur.fetchone())
