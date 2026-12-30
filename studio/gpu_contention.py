"""Private renderer contention signals; the transient worker owns the real lock."""
from contextlib import contextmanager
import errno
import fcntl
from pathlib import Path

LOCK_BUSY_EXIT = 73
_MARKER = ".shared-lock-busy"


class SharedGpuLockBusy(RuntimeError):
    pass


@contextmanager
def shared_gpu_lock(path):
    with Path(path).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno in (errno.EAGAIN, errno.EACCES):
                raise SharedGpuLockBusy from error
            raise
        yield


def can_try_shared_gpu(path):
    """Skip a known busy lock, but let the child report genuine lock errors."""
    try:
        with shared_gpu_lock(path):
            return True
    except SharedGpuLockBusy:
        return False
    except OSError:
        return True


def run_gpu_worker(worker, args):
    try:
        worker(*args)
    except SharedGpuLockBusy:
        # The render adapter creates a fresh, private stage for each invocation.
        (Path(args[1]) / _MARKER).touch(exist_ok=False)
        raise SystemExit(LOCK_BUSY_EXIT) from None


def check_gpu_contention(status, stage):
    if status == LOCK_BUSY_EXIT and (stage / _MARKER).is_file():
        raise SharedGpuLockBusy
