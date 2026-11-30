"""Private fallback log storage for the frame and database."""
import os
import stat
from pathlib import Path


def fallback_log_path(name):
    """Prepare a private log under the user's state directory."""
    state = Path(os.environ.get('XDG_STATE_HOME', ''))
    if not state.is_absolute():
        state = Path.home() / '.local' / 'state'
    directory = state / 'picture-frame'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise PermissionError('Unsafe fallback log directory')
    directory.chmod(0o700)
    path = directory / name
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
            raise PermissionError('Unsafe fallback log file')
        os.fchmod(fd, 0o600)
    finally:
        os.close(fd)
    return str(path)
