"""Host-local activation permission; no transport I/O on the GUI path."""
import json
from pathlib import Path
import socket
import stat
import os
from pictureframe import sync_interlock as fence, sync_registry as registry


def marker():
    return fence._state_dir()/'activation-v2.json'


def identity(settings, path):
    return dict(host=settings.hostname,catalog=str(Path(path).resolve(strict=True)),
                hosts=[list(p) for p in settings.hosts],transfer=settings.transfer_dir,
                retry=settings.retry_seconds,batch=settings.batch_size)


def require_activation(section, hostname, path):
    f=marker()
    try:
        info=f.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode & 0o077:
            raise ValueError('Unsafe activation marker')
        data=json.loads(f.read_bytes())
        settings=registry.load_settings(section,hostname=hostname,catalog=Path(path).name)
        if (hostname!=socket.gethostname() or data.get('identity')!=identity(settings,path)
                or data.get('version')!=2 or not fence._blocked(fence._directory())):
            raise ValueError('Activation identity or fence mismatch')
        return settings
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        raise ValueError('Synchronization migration activation not authorized on this host') from exc
