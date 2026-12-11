"""Explicit, offline WAL pilot for raspad. Never used by normal startup."""
import argparse
import configparser
from contextlib import ExitStack, closing, contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
import re
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile

HOST = 'raspad'
INIS = ('picture-frame.ini', 'picturesDB5.ini')
SIDECARS = ('-wal', '-shm', '-journal')
LOCKS = ('.wal-pilot.lock', '.scan.lock', '.sync-worker.lock', '.sync-restore.lock')


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def source_check(root, manifest):
    bad = []
    lines = manifest.read_text().splitlines()
    require(bool(lines), 'Empty runtime source manifest')
    for line in lines:
        expected, name = line.split('  ', 1)
        path = root / name
        if not path.is_file() or sha(path) != expected:
            bad.append(name)
    if bad:
        print('Runtime source mismatches (update before pilot):', *bad, sep='\n  ')
    else:
        print('PASS: verified runtime source manifest')
    return not bad


def config_values(root, data):
    # Use the application's actual interpolation without exporting INI values
    # into this process or printing credentials. Resolve each file separately.
    sys.path.insert(0, str(root))
    try:
        from envconfigparser.parser import EnvInterpolation
        parser = configparser.ConfigParser(interpolation=EnvInterpolation())
        try:
            parser.read_string(data.decode('utf-8'))
        except (configparser.Error, UnicodeError):
            raise RuntimeError('Invalid private INI syntax; inspect locally') from None
        section = HOST if parser.has_section(HOST) else parser.default_section
        settings = parser[section]
        try:
            path = settings['FRAME_DB']
            mode = settings.get('DATABASE_JOURNAL_MODE', 'DELETE')
        except (configparser.Error, KeyError, ValueError, TypeError):
            raise RuntimeError('Cannot resolve FRAME_DB or journal setting; inspect private INI locally') from None
        require(isinstance(mode, str) and mode.strip().upper() in ('DELETE', 'WAL'), 'Invalid journal configuration')
        require(isinstance(path, str) and Path(path).is_absolute(), 'FRAME_DB must be an absolute expanded path')
        return Path(path), mode.strip().upper()
    finally:
        sys.path.pop(0)


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1,
            f'Expected a regular, singly linked file owned by this user: {path}')
    return info


def fixed_runtime(version):
    # Conservative upstream-version gate. Vendor backports need separate review.
    return version >= (3, 51, 3) or version[:2] == (3, 50) and version >= (3, 50, 7) or version[:2] == (3, 44) and version >= (3, 44, 6)


def get_catalog(root):
    configs = {}
    paths = []
    for name in INIS:
        path = root / name
        regular(path)
        data = path.read_bytes()
        catalog, mode = config_values(root, data)
        configs[path] = data
        paths.append(catalog)
        print(f'{name}: FRAME_DB={catalog}; creation policy={mode}')
    require(paths[0] == paths[1], 'The two configured catalog paths differ')
    catalog = paths[0]
    require(catalog == catalog.resolve(strict=True), 'Use a canonical catalog path without symlinks or ..')
    regular(catalog)
    require(not any(part.casefold() in ('dropbox', 'onedrive', 'google drive', 'nextcloud') for part in catalog.parts), 'Catalog is in a common cloud-sync directory; move it before WAL')
    filesystem = subprocess.check_output(['findmnt', '-n', '-o', 'FSTYPE', '--target', str(catalog)], text=True, timeout=10).strip()
    require(filesystem == 'ext4', f'Pilot requires the tested ext4 filesystem, got {filesystem}')
    return catalog, configs


def host_override(data, desired):
    """Change only the raspad override, preserving other sections and comments."""
    text = data.decode('utf-8')
    newline = '\r\n' if '\r\n' in text else '\n'
    lines = text.splitlines(keepends=True)
    headings = [(i, m.group(1)) for i, line in enumerate(lines)
                if (m := re.match(r'^\s*\[([^]]+)\]', line))]
    for j, (start, name) in enumerate(headings):
        if name != HOST:
            continue
        end = headings[j+1][0] if j+1 < len(headings) else len(lines)
        for i in range(start+1, end):
            if re.match(r'^\s*DATABASE_JOURNAL_MODE\s*[:=]', lines[i], re.I):
                # Reject continuation lines instead of silently altering syntax.
                if i+1 < end and re.match(r'^\s+[^\s#;\[]', lines[i+1]):
                    raise RuntimeError('Multiline or ambiguous journal setting; edit manually')
                lines[i] = f'DATABASE_JOURNAL_MODE = {desired}{newline}'
                return ''.join(lines).encode('utf-8')
        # Insert immediately after the section header, before existing options.
        if not lines[start].endswith(('\n', '\r')):
            lines[start] += newline
        lines.insert(start+1, f'DATABASE_JOURNAL_MODE = {desired}{newline}')
        return ''.join(lines).encode('utf-8')
    return (text + ('' if not text or text.endswith('\n') else newline) +
            newline + f'[{HOST}]{newline}DATABASE_JOURNAL_MODE = {desired}{newline}').encode('utf-8')


def staged_configs(root, catalog, configs, desired):
    result = {}
    for path, original in configs.items():
        updated = host_override(original, desired)
        require(config_values(root, updated) == (catalog, desired), f'Proposed host override failed validation: {path.name}')
        before, after = configparser.ConfigParser(interpolation=None), configparser.ConfigParser(interpolation=None)
        before.read_string(original.decode()); after.read_string(updated.decode())
        # Verify all explicit settings outside the single host override are identical.
        for parser in (before, after):
            if parser.has_section(HOST):
                parser.remove_option(HOST, 'database_journal_mode')
                if not parser._sections[HOST]:
                    parser.remove_section(HOST)
        require(before.defaults() == after.defaults() and before._sections == after._sections,
                'Unexpected configuration changes')
        result[path] = updated
    return result


def sync_dir(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def durable_write(path, data):
    with path.open('xb') as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def replace_config(path, original, updated):
    info = regular(path)
    require(path.read_bytes() == original, f'Configuration changed during maintenance: {path.name}')
    if original == updated:
        return
    fd, temp = tempfile.mkstemp(prefix='.wal-pilot-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            if os.fstat(stream.fileno()).st_gid != info.st_gid:
                os.fchown(stream.fileno(), -1, info.st_gid)
            os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode))
            stream.write(updated)
            stream.flush(); os.fsync(stream.fileno())
        os.replace(temp, path)
        sync_dir(path.parent)
    finally:
        Path(temp).unlink(missing_ok=True)


def running_apps():
    matches = []
    for proc in Path('/proc').iterdir():
        if not proc.name.isdecimal() or int(proc.name) == os.getpid():
            continue
        try:
            if proc.stat().st_uid != os.geteuid():
                continue
            args = (proc / 'cmdline').read_bytes().split(b'\0')
            if any(Path(os.fsdecode(a)).name in ('picture-frame.py', 'picturesDB5.py') for a in args if a):
                matches.append(proc.name)
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return matches


@contextmanager
def maintenance_locks(catalog):
    with ExitStack() as stack:
        for suffix in LOCKS:
            path = Path(str(catalog) + suffix)
            fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid(), f'Unsafe lock: {path}')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not running_apps(), 'Stop slideshow and scanner processes before maintenance')
        yield


def integrity(conn):
    require(conn.execute('PRAGMA integrity_check').fetchall() == [('ok',)], 'SQLite integrity check failed')
    for table in ('pictures', 'person', 'grp_name', 'people', 'groups'):
        require(conn.execute('SELECT 1 FROM sqlite_master WHERE type=\'table\' AND name=?', (table,)).fetchone(),
                f'Not a picture-frame catalog: missing {table}')


def logical_digest(conn):
    digest = hashlib.sha256()
    for line in conn.iterdump():
        digest.update(line.encode('utf-8') + b'\n')
    return digest.hexdigest()


def mode(conn):
    return conn.execute('PRAGMA journal_mode').fetchone()[0].upper()


def backup_progress(status, remaining, total):
    require(status not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED), 'SQLite backup busy')


def make_backup(catalog, conn, configs, digest):
    directory = Path(tempfile.mkdtemp(prefix='.picture-frame-wal-backup-', dir=catalog.parent))
    print(f'Private backup directory: {directory}', flush=True)
    target = directory / 'catalog.db'
    durable_write(target, b'')
    with closing(sqlite3.connect(target, timeout=0)) as backup:
        conn.backup(backup, progress=backup_progress, sleep=0)
        require(backup.execute('PRAGMA journal_mode=DELETE').fetchone() == ('delete',), 'Backup normalization failed')
        integrity(backup)
        require(logical_digest(backup) == digest, 'Backup logical contents differ')
    with closing(sqlite3.connect(target.as_uri()+'?mode=ro', uri=True, timeout=0)) as backup:
        require(mode(backup) == 'DELETE', 'Closed backup did not retain DELETE mode')
        integrity(backup)
        require(logical_digest(backup) == digest, 'Closed backup logical contents differ')
    for path, data in configs.items():
        durable_write(directory / path.name, data)
    require(not any(Path(str(target)+s).exists() for s in SIDECARS), 'Backup has sidecars')
    files = [target, *(directory / p.name for p in configs)]
    for path in files:
        with path.open('rb') as stream:
            os.fsync(stream.fileno())
    durable_write(directory / 'SHA256SUMS', ''.join(f'{sha(p)}  {p.name}\n' for p in files).encode())
    sync_dir(directory); sync_dir(directory.parent)
    print('PASS: verified durable catalog and private configuration backup', flush=True)
    return directory


def convert(root, catalog, configs, desired):
    updated = staged_configs(root, catalog, configs, desired)
    with maintenance_locks(catalog):
        for path, original in configs.items():
            require(path.read_bytes() == original, f'Configuration changed before maintenance: {path.name}')
        with closing(sqlite3.connect(catalog.as_uri()+'?mode=rw', uri=True, timeout=0)) as conn:
            require(mode(conn) in ('DELETE', 'WAL'), 'Unsupported existing journal mode')
            require(conn.execute('PRAGMA locking_mode=EXCLUSIVE').fetchone() == ('exclusive',), 'Exclusive SQLite mode failed')
            conn.execute('BEGIN EXCLUSIVE'); conn.commit()
            integrity(conn)
            digest = logical_digest(conn)
            print(f'Before: {mode(conn)}; logical SHA256={digest}', flush=True)
            make_backup(catalog, conn, configs, digest)
            require(not running_apps(), 'Application restarted during maintenance')
            if mode(conn) == 'WAL' and desired == 'DELETE':
                require(conn.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone() == (0, 0, 0), 'Checkpoint busy or incomplete')
            require(conn.execute('PRAGMA journal_mode='+desired).fetchone()[0].upper() == desired, 'Journal conversion failed')
            integrity(conn)
            require(logical_digest(conn) == digest, 'Logical contents changed during conversion')
            for path, data in updated.items():
                replace_config(path, configs[path], data)
        # Reopen read-only: verify persistent mode and logical contents without
        # relying on the converting connection's cached mode.
        with closing(sqlite3.connect(catalog.as_uri()+'?mode=ro', uri=True, timeout=0)) as check:
            require(mode(check) == desired, 'Journal mode did not persist')
            integrity(check)
            require(logical_digest(check) == digest, 'Reopened catalog logical contents changed')
        if desired == 'DELETE':
            require(not any(Path(str(catalog)+s).exists() for s in SIDECARS), 'Unexpected sidecars after DELETE rollback')
        for path in configs:
            require(config_values(root, path.read_bytes()) == (catalog, desired), 'Installed configuration mismatch')
        print(f'PASS: persisted {desired}; catalog contents unchanged; both host overrides verified')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('preflight', 'enable', 'rollback'))
    parser.add_argument('--repo', required=True, type=Path)
    parser.add_argument('--manifest', required=True, type=Path)
    parser.add_argument('--maintenance-confirmed', action='store_true')
    parser.add_argument('--expected-catalog', type=Path, help='Exact active FRAME_DB confirmed from application logs')
    args = parser.parse_args(argv)
    require(socket.gethostname() == HOST and os.geteuid() != 0, 'Run as the normal application user on raspad only')
    root = args.repo.resolve(strict=True)
    ready = source_check(root, args.manifest)
    catalog, configs = get_catalog(root)
    with catalog.open('rb') as stream:
        header = stream.read(100)
    require(header.startswith(b'SQLite format 3\x00') and len(header) == 100, 'Invalid SQLite header')
    print(f'Host: {HOST}; Python: {sys.version.split()[0]}; SQLite: {sqlite3.sqlite_version}; filesystem: ext4')
    print(f'Catalog: {catalog}; header journal bytes: {header[18:20].hex()}; size: {catalog.stat().st_size}')
    print('Running application PIDs:', ', '.join(running_apps()) or 'none detected')
    print('Sidecars:', ', '.join(s for s in SIDECARS if Path(str(catalog)+s).exists()) or 'none')
    print('SQLite upstream WAL-reset fix version gate:', 'PASS' if fixed_runtime(sqlite3.sqlite_version_info) else 'BLOCKED; fixed runtime or independently verified vendor backport required')
    require(ready, 'Runtime source differs; do not convert')
    if args.action == 'preflight':
        print('PASS: read-only pilot preflight; no catalog or INI changes')
        return
    require(args.maintenance_confirmed, 'Stop applications, disable their scheduled/automatic restarts and confirm maintenance first')
    require(args.expected_catalog == catalog, 'Specify the exact confirmed active catalog with --expected-catalog')
    # The physical host probe must run on this catalog directory, not /tmp.
    if args.action == 'enable':
        require(fixed_runtime(sqlite3.sqlite_version_info), 'SQLite runtime does not meet upstream WAL-reset fix version gate')
        probe = args.manifest.resolve().parent / 'wal-host-probe.py'
        subprocess.run([sys.executable, str(probe), str(catalog.parent)], check=True)
    desired = 'WAL' if args.action == 'enable' else 'DELETE'
    convert(root, catalog, configs, desired)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'FAIL: {type(exc).__name__}: {exc}', file=sys.stderr)
        print('Do not restart if maintenance was attempted. Retain backups; inspect actual journal mode and both INIs before retrying.', file=sys.stderr)
        sys.exit(1)
