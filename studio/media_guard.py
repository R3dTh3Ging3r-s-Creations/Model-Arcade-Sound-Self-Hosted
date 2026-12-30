"""Process-wide admission pilot for a private Studio master store (no sweeper)."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import stat


class MediaGuardBusy(BlockingIOError):
    """A different process currently holds an incompatible media lock."""


def guard_path(master_root: Path) -> Path:
    root = Path(master_root).absolute()
    return root.with_name(root.name + ".media.lock")


@contextmanager
def hold_media(master_root: Path, *, exclusive: bool = False):
    """Lease one same-inode advisory lock for the scope of allowed I/O.

    Keep the guard inode in place for the lifetime of the database. Each
    lease uses an independent file description; no unpinning by another
    thread's close. The exclusive path is only a non-mutating pilot.
    """
    path = guard_path(master_root)
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW |
                         os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
    try:
        st = os.fstat(descriptor)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
                or st.st_mode & 0o077 or st.st_nlink != 1):
            raise ValueError("Master media guard must be a private single-link regular file")
        try:
            fcntl.flock(descriptor, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise MediaGuardBusy("Studio media is busy") from error
        if not os.path.samestat(st, path.lstat()):
            raise ValueError("Master media guard identity changed during admission")
        yield
    finally:
        os.close(descriptor)
