"""应用用例。只依赖 Python 业务对象，不依赖 FastAPI 或 Pydantic。"""


class InvalidInput(ValueError):
    """输入不满足当前业务约束。"""


class NotFound(LookupError):
    """对象不存在或不属于请求的平台。"""


class Conflict(Exception):
    """部署限制或工作流状态阻止继续。"""


class Unavailable(Exception):
    """业务所需的存储暂不可用。"""


def call_store(operation, *args, **kwargs):
    """将历史和监控共用的存储异常转成应用错误，不向接口暴露连接信息。"""
    from ai_ops.store.connection import PlatformRequired

    try:
        return operation(*args, **kwargs)
    except PlatformRequired as exc:
        raise InvalidInput(str(exc)) from exc
    except Exception as exc:
        raise Unavailable(
            "诊断结果存储未就绪（请核对旧日志表、连接与权限）：%s"
            % type(exc).__name__
        ) from exc
