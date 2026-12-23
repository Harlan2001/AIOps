"""本机工作台入口。认证先于业务接口，旧离线模式不开放持久化接口。"""

import re
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr
from starlette.concurrency import run_in_threadpool

from ai_ops.application import InvalidInput, access, archive
from ai_ops.platforms import Platform, source_platform
from ai_ops.store.workspace import audit, grant_user, transaction

router = APIRouter(prefix="/v1/workspace")
COOKIE = "aiops_sid"
LOCAL = {"localhost", "127.0.0.1", "::1"}


def local(request):
    origin = request.headers.get("origin")
    if (
        not request.client
        or request.client.host not in LOCAL
        or request.url.hostname not in LOCAL
        or (origin and urlsplit(origin).hostname not in LOCAL)
    ):
        raise HTTPException(403, "当前只开放本机登录")


def token(request):
    return request.cookies.get(COOKIE, "")


def required(request):
    if not access.enabled():
        raise HTTPException(404, "本机工作台未启用")
    local(request)


def scope_for(path, params, body):
    if path.startswith(("/v1/iquant/", "/v1/diagnose/")):
        return "iquant"
    if path == "/v1/records":
        return "dimple"
    if path in ("/v1/diagnoses", "/v1/diagnoses/stats", "/v1/diagnoses/monitor-summary"):
        return {"metal": "dimple", "ficc": "iquant"}.get(params.get("line"))
    if path == "/v1/batch-diagnose":
        if not body.get("items") and source_platform(body.get("source")) == "dimple":
            return "dimple"
        return None
    if (path.startswith("/v1/inspections") and body) or path == "/v1/diagnose":
        return body.get("platform")
    return params.get("platform")


async def guard(request: Request):
    path = request.scope["route"].path
    if not access.enabled():
        if path.startswith(("/v1/workspace", "/v1/operations")):
            raise HTTPException(404)
        return
    local(request)
    actor = await run_in_threadpool(access.lookup, token(request))
    if not actor or request.headers.get("x-workspace-user", actor["name"]) != actor["name"]:
        raise HTTPException(401, "请重新登录")
    if actor["must_change"]:
        raise HTTPException(403, "请先修改初始密码")
    body = {}
    if request.method == "POST" and await request.body():
        body = await request.json()
        if not isinstance(body, dict):
            raise HTTPException(422)
    platform = scope_for(path, request.query_params, body)
    if path == "/v1/workspace/users":
        if not actor["is_admin"]:
            raise HTTPException(403)
    elif platform not in actor["scopes"]:
        if platform is not None or not {"dimple", "iquant"} <= actor["scopes"].keys():
            raise HTTPException(403, "无此平台权限")
    request.state.actor = actor
    request.state.scope = actor["scopes"].get(platform)
    if request.method != "GET":
        await run_in_threadpool(record_request, actor["id"], path, request.state.scope)


def record_request(uid, path, scope):
    with transaction() as cur:
        audit(cur, uid, "request", path, scope, "requested")


class Credentials(BaseModel):
    name: str = Field(max_length=64)
    password: SecretStr = Field(max_length=128)


class Password(BaseModel):
    current: SecretStr = Field(max_length=128)
    new: SecretStr = Field(max_length=128)


class NewUser(Credentials):
    platforms: list[Platform] = Field(min_length=1, max_length=2)


class Save(BaseModel):
    key: str = Field(pattern=r"^[0-9a-zA-Z-]{8,80}$")
    version: int = Field(ge=0)
    data: dict | None


@router.get("/session")
def session(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not access.enabled():
        return dict(enabled=False)
    local(request)
    actor = access.lookup(token(request))
    if not actor:
        return dict(enabled=True)
    return dict(
        enabled=True,
        name=actor["name"],
        admin=bool(actor["is_admin"]),
        change=bool(actor["must_change"]),
        platforms=list(actor["scopes"]),
    )


@router.post("/login")
def login(body: Credentials, request: Request, response: Response):
    required(request)
    sid = access.login(body.name, body.password.get_secret_value())
    if not sid:
        raise HTTPException(401, "账号或密码错误")
    access.logout(token(request))
    response.set_cookie(
        COOKIE, sid, httponly=True, samesite="strict", secure=request.url.scheme == "https"
    )
    return {"ok": True}


@router.post("/password")
def password(body: Password, request: Request, response: Response):
    required(request)
    actor = access.lookup(token(request))
    if not actor:
        raise HTTPException(401)
    access.change_password(actor, body.current.get_secret_value(), body.new.get_secret_value())
    return logout(request, response)


@router.post("/logout")
def logout(request: Request, response: Response):
    required(request)
    access.logout(token(request))
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.post("/users", dependencies=[Depends(guard)])
def add_user(body: NewUser, request: Request):
    secret = body.password.get_secret_value()
    actor = request.state.actor
    if (
        not re.fullmatch("[a-zA-Z0-9_-]{2,48}", body.name)
        or len(secret) < 10
        or not set(body.platforms) <= actor["scopes"].keys()
    ):
        raise InvalidInput("请检查账号、初始密码长度和授权范围")
    with transaction() as cur:
        cur.execute(
            "SELECT id FROM aiops_user WHERE provider='local' AND subject_id=%s", (body.name,)
        )
        if cur.fetchone():
            raise InvalidInput("账号已存在")
        uid = grant_user(cur, body.name, access.encode(secret), set(body.platforms))
        audit(cur, actor["id"], "create_operator", uid)
    return {"ok": True}


@router.get("/threads", dependencies=[Depends(guard)])
def threads(platform: Platform, request: Request):
    return archive.recent(request.state.actor["id"], request.state.scope)


@router.post("/threads", dependencies=[Depends(guard)])
def save(platform: Platform, body: Save, request: Request):
    return archive.save(
        request.state.actor["id"], request.state.scope, body.key, body.version, body.data
    )


def install(app):
    from fastapi.exception_handlers import request_validation_exception_handler
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # 凭据、诊断文本及交接内容均不随校验错误回显。
        if request.url.path.startswith(("/v1/workspace/", "/v1/operations/")):
            return JSONResponse(status_code=422, content={"detail": "输入格式或长度不符合要求"})
        return await request_validation_exception_handler(request, exc)

    app.include_router(router)
    app.router.dependencies.append(Depends(guard))
