"""内网运维界面。平台与环境来自工作台认证，客户端不能传库名或 SQL。"""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from ai_ops.application import InvalidInput, business, dashboard, patrol
from ai_ops.application import observations as obs
from ai_ops.platforms import Platform
from ai_ops.store import observations as repo
from ai_ops.store import patrol as records

router = APIRouter(prefix="/v1/operations")


@router.get("/sample")
def summary(platform: Platform, request: Request):
    return repo.overview(request.state.scope[1], obs.now().date())


@router.post("/sample")
def sample(platform: Platform, request: Request):
    return obs.sample(platform, request.state.actor["id"], request.state.scope)


@router.get("/events")
def events(
    platform: Platform,
    request: Request,
    group: str | None = Query(None, pattern="^[a-f0-9]{64}$"),
    offset: int = Query(ge=0, default=0),
    service: str | None = Query(None, min_length=1, max_length=128),
):
    if not group and not service:
        raise InvalidInput("请选择服务或异常分组")
    return repo.events(request.state.scope[1], obs.now().date(), group, offset, service)


class WatchTarget(BaseModel, extra="forbid"):
    service: str = Field(min_length=1, max_length=128)
    group_key: str = Field(default="", pattern="^([a-f0-9]{64})?$")
    active: bool = Field(strict=True)


@router.get("/watchlist")
def watchlist(platform: Platform, request: Request):
    return obs.watchlist(request.state.actor["id"], request.state.scope)


@router.post("/watchlist")
def set_watch(platform: Platform, body: WatchTarget, request: Request):
    obs.set_watch(request.state.actor["id"], request.state.scope, **body.model_dump())
    return {"ok": True}


@router.get("/business")
def business_checks(platform: Platform):
    return business.summary(platform)


class Plan(BaseModel):
    phase: Literal["pre", "live", "post"]
    due: datetime | None = None


class PatrolHandling(BaseModel):
    key: int
    revision: int
    operation: Literal["ack", "urgent", "mute", "note", "done"]
    note: str = Field(default="", max_length=350)


@router.get("/board")
def board(platform: Platform, request: Request):
    return dict(records.board(request.state.scope[1], patrol.clock()), automatic=patrol.automatic())


@router.post("/plan")
def plan(platform: Platform, body: Plan, request: Request):
    return patrol.schedule(
        platform, request.state.scope, request.state.actor["id"], body.phase, body.due
    )


@router.post("/execute")
def execute(platform: Platform, key: int, request: Request):
    return patrol.execute(platform, request.state.scope, request.state.actor["id"], key)


@router.post("/handle")
def handle(platform: Platform, body: PatrolHandling, request: Request):
    patrol.action(request.state.scope, request.state.actor["id"], **body.model_dump())
    return {"ok": True}


@router.get("/dashboard")
def overview(platform: Platform, request: Request, days: int = Query(7, ge=7, le=30)):
    return dashboard.summary(platform, request.state.scope[1], days)


@router.get("/notices")
def notices(platform: Platform, request: Request):
    return dict(platform=platform, **patrol.notices(request.state.scope[1]))
