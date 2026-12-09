"""Background synchronization orchestration; application activation stays gated."""
from bisect import bisect_right
from contextlib import closing
import fcntl
import os
from pathlib import Path
import re
import sqlite3
import stat
import threading

from pictureframe import sync_consumer, sync_delivery, sync_edits, sync_messages, sync_registry

# Fail closed for unknown or network filesystems. Extend only after validation.
_LOCAL_FILESYSTEMS = frozenset(('ext2', 'ext3', 'ext4', 'xfs', 'btrfs', 'f2fs', 'tmpfs', 'overlay', 'zfs'))


def filesystem_type(path):
    resolved = Path(path).resolve(strict=True)
    matches = []
    with open('/proc/self/mountinfo', encoding='utf-8') as stream:
        for line in stream:
            left, right = line.rstrip().split(' - ', 1)
            mount = Path(re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), left.split()[4]))
            if resolved == mount or mount in resolved.parents:
                matches.append((len(mount.parts), right.split()[0]))
    if not matches:
        raise OSError('Unable to identify filesystem')
    depth = max(n for n, _ in matches)
    types = {kind for n, kind in matches if n == depth}
    if len(types) != 1:
        raise OSError('Ambiguous filesystem mount')
    return types.pop()


class SyncWorker:
    """One daemon per local catalog; never calls GUI or notification services."""
    def __init__(self, path, settings, logger):
        self.path = Path(path)
        self.settings = settings
        self.logger = logger
        self.stop_event = threading.Event()
        self.thread = None
        self._lifecycle_lock = threading.Lock()
        self._cursor = ''
        self._last_problem = None

    def start(self):
        with self._lifecycle_lock:
            if self.thread is not None or not self.settings.enabled:
                return False
            self.thread = threading.Thread(target=self._run, name='picture-frame-sync', daemon=True)
            self.thread.start()
            return True

    def stop(self, timeout=0.25):
        self.stop_event.set()
        if self.thread is None:
            return True
        if self.thread is threading.current_thread():
            return False
        self.thread.join(timeout)
        return not self.thread.is_alive()

    def _report(self, problem):
        if problem != self._last_problem:
            if problem:
                self.logger.error('Synchronization deferred: %s', problem)
            elif self._last_problem:
                self.logger.info('Synchronization worker recovered')
            self._last_problem = problem

    def _local_path(self):
        path = self.path.resolve(strict=True)
        if not path.is_file() or filesystem_type(path) not in _LOCAL_FILESYSTEMS:
            raise ValueError('Synchronization requires an existing local catalog')
        if path.name != self.settings.catalog:
            raise ValueError('Synchronization catalog filename mismatch')
        return path

    def _run(self):
        # Persistent lock file, never unlinked. All cooperating worker processes
        # on this host use the same resolved local catalog path.
        while not self.stop_event.is_set():
            try:
                path = self._local_path()
                with open(str(path) + '.sync-worker.lock', 'a+b') as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    while not self.stop_event.is_set():
                        try:
                            result = self.cycle()
                            self._report('one or more message operations failed' if result['errors'] else None)
                        except Exception as exc:
                            self._report(type(exc).__name__)
                        self.stop_event.wait(self.settings.retry_seconds)
            except Exception as exc:
                self._report(type(exc).__name__)
                self.stop_event.wait(self.settings.retry_seconds)

    def cycle(self):
        """One pass; caller is the lock-owning worker (or isolated test).

        Bounds message attempts, not directory enumeration or individual FUSE
        latency. No write transaction spans any transport operation.
        """
        result = dict(published=0, acknowledged=0, applied=0, duplicate=0,
                      deferred=0, errors=0)
        if not self.settings.enabled or self.stop_event.is_set():
            return result
        path = self._local_path()
        cfg = self.settings
        limit = min(cfg.batch_size, 1000)
        from pictureframe.sync_restore import restore_guard
        with restore_guard(path, exclusive=False), closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, timeout=.25)) as conn:
            peers = sync_registry.reconcile(conn, cfg)
            directory = Path(cfg.transfer_dir)
            if filesystem_type(directory) != 'fuse.rclone' or not directory.is_dir():
                raise OSError('Synchronization transfer directory is not on rclone')
            if self.stop_event.is_set():
                return result
            outgoing = sync_delivery.deliver_pending(conn, directory, sender=cfg.hostname, limit=limit)
            result['published'] = outgoing['published']
            result['acknowledged'] = outgoing['acknowledged']
            result['errors'] += len(outgoing['errors'])
            if not self.stop_event.is_set():
                self._receive(conn, directory, peers, limit, result)
        return result

    def _receive(self, conn, directory, peers, limit, result):
        cfg = self.settings
        # Rotate through the entire filename space, including deferred/corrupt
        # files and other recipients' messages, instead of retrying the first
        # lexical batch forever. Never remove any transport files.
        names = sorted(p.name for p in directory.iterdir() if sync_messages.NAME_PATTERN.fullmatch(p.name))
        start = bisect_right(names, self._cursor)
        for name in (names[start:] + names[:start])[:limit]:
            if self.stop_event.is_set():
                break
            self._cursor = name
            path = directory / name
            try:
                if not stat.S_ISREG(path.lstat().st_mode):
                    raise ValueError('Not a regular message file')
                data = sync_messages._read_bounded(path)
                if sync_messages.message_name(data) != name:
                    raise ValueError('Invalid published message name')
                body = sync_messages.decode_message(data)
                if (body['recipient'], body['catalog']) != (cfg.hostname, cfg.catalog):
                    continue
                if body['sender'] not in peers:
                    raise ValueError('Unregistered synchronization sender')
                if self.stop_event.is_set():
                    break
                outcome = sync_consumer.consume_message(conn, data, recipient=cfg.hostname, catalog=cfg.catalog)
                result[outcome] += 1
                if outcome != sync_consumer.DEFERRED and not self.stop_event.is_set():
                    sync_delivery.publish_receipt(conn, directory, data, recipient=cfg.hostname, catalog=cfg.catalog)
            except (OSError, ValueError, sqlite3.Error):
                result['errors'] += 1


def start_application_worker(display, section, hostname, path, logger):
    """Use the same closed activation gate as metadata edits."""
    if getattr(display, '_metadata_sync_worker', None) is not None:
        return
    settings = sync_edits.application_settings(section, hostname, path)
    if settings is not None:
        worker = SyncWorker(path, settings, logger)
        display._metadata_sync_worker = worker
        worker.start()


def stop_application_worker(display):
    worker = getattr(display, '_metadata_sync_worker', None)
    if worker is not None and not worker.stop():
        worker.logger.error('Synchronization worker still waiting for I/O; durable work retained')
