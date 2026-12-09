"""Host-local, persistent legacy synchronization fence. No remote I/O."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import stat


class LegacySyncBlocked(RuntimeError):
    """A legacy operation is not permitted during or after cutover."""


def _state_dir():
    return Path.home() / '.local/state/picture-frame/legacy-sync'


def _directory():
    from pictureframe.sync_worker import filesystem_type, _LOCAL_FILESYSTEMS
    directory = _state_dir()
    parent = directory
    while not parent.exists():
        parent = parent.parent
    if filesystem_type(parent) not in _LOCAL_FILESYSTEMS:
        raise LegacySyncBlocked('Legacy interlock state must reside on a local filesystem')
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.is_symlink() or filesystem_type(directory) not in _LOCAL_FILESYSTEMS:
        raise LegacySyncBlocked('Unsafe legacy interlock directory')
    info = directory.stat()
    if info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise LegacySyncBlocked('Legacy interlock directory must be private and owned by the running user')
    return directory


@contextmanager
def _lock(directory, operation):
    fd = os.open(directory/'gate.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise LegacySyncBlocked('Invalid legacy lock file')
        try:
            fcntl.flock(fd, operation | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def _blocked(directory):
    try:
        (directory/'blocked').lstat()
    except FileNotFoundError:
        return False
    return True  # Even a partial or malformed marker fails closed.


@contextmanager
def legacy_access():
    """Hold shared access for the complete legacy operation, or skip it."""
    directory = _directory()
    with _lock(directory, fcntl.LOCK_SH) as locked:
        yield locked and not _blocked(directory)


@contextmanager
def require_legacy():
    """Reject legacy metadata edits instead of reporting a false success."""
    with legacy_access() as allowed:
        if not allowed:
            raise LegacySyncBlocked('Legacy operations are blocked; synchronization cutover is in progress or complete')
        yield


@contextmanager
def exclusive_cutover():
    """Acquire an exclusive, nonblocking fence for a future migration driver."""
    directory = _directory()
    with _lock(directory, fcntl.LOCK_EX) as locked:
        if not locked:
            raise LegacySyncBlocked('Legacy operations are still running; stop them and retry')
        yield directory


def block_legacy():
    """Persist the fence after all cooperating operations have drained.

    Not called by installation or application startup. No automatic unblock.
    """
    with exclusive_cutover() as directory:
        if not _blocked(directory):
            fd = os.open(directory/'blocked', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(b'legacy synchronization blocked\n')
                stream.flush()
                os.fsync(stream.fileno())
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
