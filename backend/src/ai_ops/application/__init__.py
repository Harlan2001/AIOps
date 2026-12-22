"""应用用例。只依赖 Python 业务对象，不依赖 FastAPI 或 Pydantic。"""


class InvalidInput(ValueError):
    """输入不满足当前业务约束。"""


class NotFound(LookupError):
    """对象不存在或不属于请求的平台。"""


class Conflict(Exception):
    """部署限制或工作流状态阻止继续。"""


class Unavailable(Exception):
    """业务所需的存储暂不可用。"""
