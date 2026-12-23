"""本地游标文件的跨进程互斥。"""

import errno
import os
from pathlib import Path


class InterProcessLock:
    """基于文件的非阻塞跨进程锁（Windows msvcrt / POSIX flock）。

    多 Uvicorn worker 都会注册进程内调度 job；此锁保证同一游标文件对应的
    采集同一时刻只在一个进程执行，避免重复请求/诊断与临时游标文件互相覆盖。
    锁文件保留不删除，句柄关闭或进程退出即自动释放。
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self._fh = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt

                # Windows locking 需要一个实际存在的字节区间。
                fh.seek(0, os.SEEK_END)
                if fh.tell() == 0:
                    fh.write(b"0")
                    fh.flush()
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            fh.close()
            conflicts = {
                errno.EACCES,
                errno.EAGAIN,
                errno.EWOULDBLOCK,
                errno.EDEADLK,
                getattr(errno, "EDEADLOCK", errno.EDEADLK),
            }
            if e.errno in conflicts:
                return False
            # ENOTSUP、句柄耗尽、I/O 错误等不是锁竞争，必须暴露而非假装被占用。
            raise
        self._fh = fh
        return True

    def release(self) -> None:
        fh, self._fh = self._fh, None
        if fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            fh.close()
