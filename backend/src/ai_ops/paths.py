# -*- coding: utf-8 -*-
"""全项目唯一的路径解析层。

优先级统一为：AIOPS_* 环境变量 > 仓库根下 var/（开发态，自动探测仓库根）
> 容器默认路径 /app。
- 开发态：后端工程位于 <仓库根>/backend，配置和运行数据仍从仓库根读取；
- 容器/已安装态：探测不到仓库根，路径全部来自环境变量或 /app 默认值，
  绝不靠 cwd 或 __file__ 上两级猜测。

var/ 整体 gitignore：模型、数据集、报告、KB 快照等运行时资产不入库，
镜像构建时 COPY 内部制品或运行时挂载。
"""
import os
from pathlib import Path

# 环境变量 -> (开发态相对仓库根路径, 容器默认路径)
_DIRS = {
    "config": ("config", "/app/config"),
    "reports": ("var/reports", "/app/reports"),
    "state": ("var/state", "/app/state"),
}


def _detect_repo_root():
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file() and (parent / "src" / "ai_ops").is_dir():
            if parent.name == "backend" and (parent.parent / "frontend" / "package.json").is_file():
                return parent.parent
            return parent
    return None


REPO_ROOT = _detect_repo_root()


def _dir(kind, *, env, create=False):
    value = os.environ.get(env)
    if value:
        path = Path(value)
    elif REPO_ROOT:
        rel, _container = _DIRS[kind]
        path = REPO_ROOT / rel
    else:
        _rel, container = _DIRS[kind]
        path = Path(container)
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def config_dir():
    return _dir("config", env="AIOPS_CONFIG_DIR")


def config_file(name):
    """配置文件路径（name 不带扩展名），如 config_file('db') -> config/db.yaml。"""
    return config_dir() / (name + ".yaml")


def knowledge_root(value):
    """相对知识包路径以项目根为基准。安装态使用 /app，空配置仍保持禁用检索。"""
    if not value:
        return ""
    path = Path(value)
    if not path.is_absolute():
        path = (REPO_ROOT or Path("/app")) / path
    return str(path)


def reports_dir():
    return _dir("reports", env="AIOPS_REPORTS_DIR", create=True)


def state_dir():
    """运行时状态目录（游标/增量位置等，gitignore，不入库）。"""
    return _dir("state", env="AIOPS_STATE_DIR", create=True)


def state_file(name):
    """状态文件路径，如 state_file('dimple_cursor') -> var/state/dimple_cursor.json。"""
    return state_dir() / (name + ".json")
