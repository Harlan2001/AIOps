"""归档已完成的界面对话。草稿、口令与可执行审批令牌不跨会话保存。"""

import json
import re

from ai_ops.application import Conflict, InvalidInput
from ai_ops.store.workspace import audit, transaction


def clean(value):
    if isinstance(value, dict):
        return {
            k: clean(v)
            for k, v in value.items()
            if not re.search(
                r"password|passwd|secret|token|authorization|cookie|api[_-]?key|^draft$", k, re.I
            )
        }
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, str):
        value = re.sub(r"(?i)(?:[a-z]+://)[^/\s]+@", "[连接已隐藏]@", value)
        return re.sub(
            r"""(?i)(?:bearer\s+|(?:password|pwd|passwd|密码|secret|token|authorization|cookie|api[_-]?key)["']?\s*[:=]\s*)[^\r\n]+""",
            "[敏感字段已隐藏]",
            value,
        )
    return value


def dumps(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def recent(uid, scope):
    with transaction() as cur:
        cur.execute(
            """SELECT t.snapshot,t.revision,t.conversation_id FROM aiops_thread t
          JOIN aiops_conversation c ON c.id=t.conversation_id
          WHERE t.owner=%s AND c.owner_id=t.owner AND c.platform_id=%s AND c.environment_id=%s
          AND t.environment_id=c.environment_id AND NOT t.hidden
          ORDER BY c.last_active_at DESC,c.id DESC LIMIT 50""",
            (uid, *scope),
        )
        return [
            dict(json.loads(r["snapshot"]), version=r["revision"], archiveId=r["conversation_id"])
            for r in cur.fetchall()
        ]


def _record(cur, uid, cid, index, turn, version):
    result = turn["result"]
    flow = turn.get("flow") or {}
    report = str(result.get("report") or result.get("answer") or "未生成报告")
    cur.execute(
        """INSERT INTO aiops_diagnosis_task(conversation_id,initiator_id,request_key,question,status)
      VALUES(%s,%s,%s,%s,'archived') ON DUPLICATE KEY UPDATE id=LAST_INSERT_ID(id)""",
        (cid, uid, str(index), turn["input"]),
    )
    tid = cur.lastrowid
    for seq, role, body in [
        (2 * index, "user", turn["input"]),
        (2 * index + 1, "assistant", report),
    ]:
        cur.execute(
            """INSERT INTO aiops_message(conversation_id,seq_no,task_id,role_code,body,request_key)
          VALUES(%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE body=%s""",
            (cid, seq, tid, role, body, str(seq), body),
        )
    cur.execute(
        """INSERT INTO aiops_agent_run(task_id,request_key,actor_id,status,rule_version,finished_at)
        VALUES(%s,%s,%s,'archived',%s,NOW())""",
        (tid, str(version), uid, str(flow.get("version") or "ui-snapshot")[:96]),
    )
    rid = cur.lastrowid
    cur.execute(
        """INSERT INTO aiops_diagnosis_result(task_id,run_id,revision,facts,conclusion,advice)
      VALUES(%s,%s,%s,%s,%s,%s)""",
        (tid, rid, version, dumps(result), report, dumps(turn["replies"])),
    )
    result_id = cur.lastrowid
    for n, step in enumerate(flow.get("steps") or []):
        cur.execute(
            """INSERT INTO aiops_agent_step(run_id,seq_no,step_code,status,summary)
          VALUES(%s,%s,%s,%s,%s)""",
            (
                rid,
                n,
                str(step.get("title"))[:96],
                str(step.get("state"))[:32],
                str(step.get("detail")),
            ),
        )
    cur.execute(
        """INSERT INTO aiops_diagnosis_evidence(result_id,run_id,source_type,summary)
      VALUES(%s,%s,'ui_snapshot',%s)""",
        (
            result_id,
            rid,
            dumps(flow.get("evidence") or result.get("rule_res") or turn.get("inspection") or {}),
        ),
    )
    return tid


def save(uid, scope, key, version, data):
    if data is not None:
        data = clean(data)
        turns = data.get("turns")
        if (
            not isinstance(turns, list)
            or not 1 <= len(turns) <= 100
            or data.get("id") != key
            or not isinstance(data.get("active"), int)
            or not 0 <= data["active"] < len(turns)
            or len(dumps(data).encode()) > 2_000_000
        ):
            raise InvalidInput("会话格式或长度不符合要求")
        for t in turns:
            if (
                not isinstance(t, dict)
                or not isinstance(t.get("input"), str)
                or not isinstance(t.get("result"), dict)
                or not isinstance(t.get("replies"), list)
                or not isinstance(t.get("flow", {}), dict)
                or not all(isinstance(s, dict) for s in t.get("flow", {}).get("steps", []))
            ):
                raise InvalidInput("消息不完整")
    with transaction() as cur:
        cur.execute(
            """SELECT * FROM aiops_thread WHERE owner=%s AND environment_id=%s AND client_id=%s FOR UPDATE""",
            (uid, scope[1], key),
        )
        row = cur.fetchone()
        if (row and (row["revision"] != version or row["hidden"])) or (
            not row and (version or data is None)
        ):
            raise Conflict("会话已变更，请刷新后再操作")
        if not row:
            cur.execute(
                """INSERT INTO aiops_conversation(owner_id,platform_id,environment_id,mode,title)
                VALUES(%s,%s,%s,'diagnose',%s)""",
                (uid, *scope, turns[0]["input"][:100]),
            )
            cid = cur.lastrowid
            cur.execute(
                """INSERT INTO aiops_thread(conversation_id,owner,environment_id,client_id,revision,snapshot)
                VALUES(%s,%s,%s,%s,0,'{}')""",
                (cid, uid, scope[1], key),
            )
        else:
            cid = row["conversation_id"]
        ids = []
        if data is not None:
            old = json.loads(row["snapshot"])["turns"] if row else []
            for i, t in enumerate(turns):
                if i < len(old) and old[i] == t:
                    continue
                ids.append(_record(cur, uid, cid, i, t, version + 1))
            cur.execute("UPDATE aiops_conversation SET last_active_at=NOW() WHERE id=%s", (cid,))
        cur.execute(
            """UPDATE aiops_thread SET revision=revision+1,hidden=%s,snapshot=COALESCE(%s,snapshot)
            WHERE conversation_id=%s""",
            (data is None, dumps(data) if data else None, cid),
        )
        audit(cur, uid, "archive" if data else "hide", cid, scope)
        return dict(version=version + 1, archiveId=cid, tasks=ids)
