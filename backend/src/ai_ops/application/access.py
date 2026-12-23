"""单进程本机登录。授权逐请求查库，重启或修改密码后需重新登录。"""

import hashlib
import hmac
import secrets
from collections import OrderedDict
from threading import Lock
from time import monotonic

from ai_ops import config
from ai_ops.application import InvalidInput
from ai_ops.store.workspace import audit, identity, transaction


def enabled():
    return (config._setting("AIOPS_WORKSPACE_ENABLED") or "false").lower() not in (
        "0",
        "false",
        "off",
    )


def encode(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=2, maxmem=64 << 20
    )
    return salt + "." + digest.hex()


def matches(password, encoded):
    return hmac.compare_digest(encode(password, encoded.split(".")[0]), encoded)


_sessions = OrderedDict()
_attempts = []
_lock = Lock()


def logout(token):
    with _lock:
        _sessions.pop(token, None)


def lookup(token):
    with _lock:
        record = _sessions.get(token)
        if not record or record[0] <= monotonic():
            _sessions.pop(token, None)
            return None
    with transaction() as cur:
        return identity(cur, *record[1:])


def login(name, password):
    now = monotonic()
    with _lock:
        _attempts[:] = [t for t in _attempts if now - t < 60]
        if len(_attempts) >= 10:
            raise InvalidInput("尝试过多，请稍后再试")
        _attempts.append(now)
    with transaction() as cur:
        cur.execute(
            """SELECT l.* FROM aiops_login l JOIN aiops_user u ON u.id=l.user_id
          WHERE u.provider='local' AND u.subject_id=%s AND u.status='active'""",
            (name,),
        )
        row = cur.fetchone()
        if not row or not matches(password, row["pass_hash"]):
            audit(cur, None, "login", outcome="denied")
            return None
        uid = row["user_id"]
        audit(cur, uid, "login")
    token = secrets.token_urlsafe(32)
    with _lock:
        if len(_sessions) >= 256:
            _sessions.popitem(last=False)
        _sessions[token] = (now + 28800, uid, row["version"])
    return token


def change_password(actor, current, new):
    if len(new) < 10 or new == current or not new.strip():
        raise InvalidInput("新密码至少 10 位，且不能与原密码相同")
    with transaction() as cur:
        cur.execute(
            "SELECT pass_hash FROM aiops_login WHERE user_id=%s AND version=%s FOR UPDATE",
            (actor["id"], actor["version"]),
        )
        row = cur.fetchone()
        if not row or not matches(current, row["pass_hash"]):
            raise InvalidInput("原密码不正确")
        cur.execute(
            "UPDATE aiops_login SET pass_hash=%s,must_change=0,version=version+1 WHERE user_id=%s",
            (encode(new), actor["id"]),
        )
        audit(cur, actor["id"], "change_password")
