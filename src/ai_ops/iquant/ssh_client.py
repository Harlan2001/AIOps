# -*- coding: utf-8 -*-
"""iQuant 日志 SSH/SFTP 客户端（无 agent 拉取，基于 paramiko）。

封装登录与文件读取，供 log_collector 使用：
  - 支持密码或私钥登录（默认不使用系统 ssh-agent、不自动搜索本地密钥）；
  - stat_file：返回 (size, inode)，用于增量与轮转判断；
  - read_range：从 byte offset 读取指定长度，循环读满。

paramiko 为可选依赖，仅在真正连接时延迟导入：未安装时核心功能与其他
测试不受影响，启用日志采集才会给出明确的安装提示。所有底层异常统一
抛 SshLogError，不向主流程泄漏 paramiko/网络异常。
"""


class SshLogError(Exception):
    """SSH/SFTP 连接或文件读取失败。"""


class SshLogClient:
    """单台服务器的 SFTP 只读客户端。"""

    def __init__(self, host, port=22, username="admin", password=None,
                 key_filename=None, timeout=10):
        if not host:
            raise SshLogError("缺少 SSH host")
        self.host = host
        self.port = int(port or 22)
        self.username = username
        self.password = password
        self.key_filename = key_filename
        self.timeout = int(timeout or 10)
        self._client = None
        self._sftp = None

    def connect(self):
        """建立 SSH 连接并打开 SFTP 通道。"""
        try:
            import paramiko
        except ImportError as e:
            raise SshLogError(
                "缺少 paramiko 依赖，请先安装：pip install paramiko") from e

        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        kwargs = {
            "hostname": self.host, "port": self.port,
            "username": self.username, "timeout": self.timeout,
            "allow_agent": False, "look_for_keys": False,
        }
        if self.key_filename:
            kwargs["key_filename"] = self.key_filename
        if self.password:
            kwargs["password"] = self.password
        try:
            client.connect(**kwargs)
            self._sftp = client.open_sftp()
        except Exception as e:
            client.close()
            raise SshLogError("SSH 连接/认证失败：%s" % e) from e
        self._client = client
        return self

    def _ensure(self):
        if self._sftp is None:
            self.connect()

    def stat_file(self, path):
        """返回文件 (字节大小, inode)。"""
        self._ensure()
        try:
            st = self._sftp.stat(path)
        except Exception as e:
            raise SshLogError("stat 失败 %s：%s" % (path, e)) from e
        size = int(st.st_size)
        inode = int(getattr(st, "st_ino", 0) or 0)
        if inode <= 0:
            # 部分 SFTP 服务不回传 inode（恒为 0），回退 shell stat 取真实 inode，
            # 保证轮转检测与指纹分代可靠；回退失败不致命，退化为仅靠大小截断判断。
            inode = self._shell_inode(path)
        return size, inode

    def _shell_inode(self, path):
        """经 shell stat 取真实 inode（SFTP 不回传时的回退路径）。"""
        try:
            _in, out, _err = self._client.exec_command(
                "stat -c %i " + self._shell_quote(path), timeout=self.timeout)
            txt = out.read().decode("utf-8", "replace").strip()
            return int(txt) if txt.isdigit() else 0
        except Exception:
            return 0

    def exec_shell(self, command, timeout=None):
        """执行远程 shell 命令，返回 (exit_code, stdout, stderr) 文本。

        供主动探测（进程/监听端口/本地健康端点）使用，复用已建立的 SSH
        连接，不额外打开通道；命令字符串由调用方经 _shell_quote 安全拼接。
        超时或连接异常统一抛 SshLogError，不泄漏 paramiko 异常。
        """
        self._ensure()
        wait = int(timeout or self.timeout)
        try:
            _in, out, err = self._client.exec_command(command, timeout=wait)
            exit_code = out.channel.recv_exit_status()
            stdout = out.read().decode("utf-8", "replace")
            stderr = err.read().decode("utf-8", "replace")
        except Exception as e:
            raise SshLogError("远程命令执行失败：%s" % e) from e
        return int(exit_code), stdout, stderr

    @staticmethod
    def _shell_quote(value):
        """单引号包裹并转义内部单引号，防止路径特殊字符破坏 shell 命令。"""
        return "'" + str(value).replace("'", "'\"'\"'") + "'"

    def read_range(self, path, offset, length):
        """从 offset 读取至多 length 字节（循环读满），返回 bytes。"""
        self._ensure()
        remaining = int(length)
        chunks = []
        try:
            fh = self._sftp.open(path, "rb")
            fh.seek(int(offset))
            while remaining > 0:
                buf = fh.read(remaining)
                if not buf:
                    break
                chunks.append(buf)
                remaining -= len(buf)
            fh.close()
        except Exception as e:
            raise SshLogError("读取失败 %s：%s" % (path, e)) from e
        return b"".join(chunks)

    def close(self):
        """关闭 SFTP 与 SSH 连接。"""
        if self._client is not None:
            self._client.close()
        self._client = None
        self._sftp = None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
