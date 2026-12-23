"""所有 pytest 入口共用离线环境，收集测试模块前先隔离开发机配置。"""
import os
import socket
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


def _deny_external(host):
    # 本机回环仅供模拟 HTTP 服务和事件循环使用。域名在 DNS 解析前即拦截。
    if host not in ("127.0.0.1", "::1"):
        pytest.fail("离线测试禁止外部网络访问，请在调用处注入替身", pytrace=True)


def pytest_configure(config):
    """临时文件随本轮测试清理，退出时恢复环境，避免影响同进程的其他调用。"""
    work = TemporaryDirectory(prefix="aiops-tests-")
    config.add_cleanup(work.cleanup)
    patch = pytest.MonkeyPatch()
    config.add_cleanup(patch.undo)
    for name in list(os.environ):
        if name.startswith("AIOPS_"):
            patch.delenv(name)
    for kind in ("config", "state", "reports"):
        directory = Path(work.name) / kind
        directory.mkdir()
        patch.setenv(f"AIOPS_{kind.upper()}_DIR", str(directory))
    # 避免本机代理把回环模拟请求转发出去。
    patch.setenv("no_proxy", "127.0.0.1,::1")

    resolve = socket.getaddrinfo

    def local_resolve(host, *args, **kwargs):
        _deny_external(host)
        return resolve(host, *args, **kwargs)

    def deny_datagram(*args, **kwargs):
        pytest.fail("离线测试禁止发送网络数据报")

    def guard_connect(original):
        def local_connect(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                _deny_external(address[0])
            return original(sock, address)
        return local_connect

    patch.setattr(socket, "getaddrinfo", local_resolve)
    patch.setattr(socket.socket, "sendto", deny_datagram)
    for method in ("connect", "connect_ex"):
        patch.setattr(socket.socket, method, guard_connect(getattr(socket.socket, method)))


@pytest.fixture(scope="session", autouse=True)
def no_live_services():
    """保留调度注册与 SQL 校验，在真实启动或打开连接前拦截，允许用例局部替换。"""
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    from ai_ops.engine import db
    from ai_ops.iquant.ssh_client import SshLogClient

    def deny(*args, **kwargs):
        pytest.fail("离线测试禁止启动后台调度或连接数据库、SSH，请检查替身")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(AsyncIOScheduler, "start", deny)
        patch.setattr(db.py_opengauss, "open", deny)
        patch.setattr(db.driver.default, "fit", deny)
        patch.setattr(SshLogClient, "connect", deny)
        yield
