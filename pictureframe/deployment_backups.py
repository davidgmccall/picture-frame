"""Managed snapshot validation, backup storage and retention policy.

Transaction orchestration and pending-journal ownership stay in the deployer.
"""
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import sys

from .deployment_filesystem import DeploymentError, require, entry, tree_state, _raise, read_json
from .web_assets import ASSET_DIRECTORIES as ASSETS

FILES = ('frameweb.js', 'frame.js', 'frame.html', 'frame.css', 'rolling-log.js',
         'server-config.js', 'package.json', 'package-lock.json', 'index.html')
OBSOLETE = ('frontdoor.js', 'kitchen.js', 'loft-basement.js')
ROOTS = FILES + ASSETS + ('node_modules',) + OBSOLETE
BACKUPS_TO_KEEP = 5


def _validate_managed_path(name):
    path = PurePosixPath(name)
    require(not path.is_absolute() and str(path) == name and '..' not in path.parts
            and path.parts and path.parts[0] in ROOTS
            and (len(path.parts) == 1 or path.parts[0] in ASSETS),
            f'Invalid managed path: {name}')
    return path


def _validate_managed_state(name, value):
    require(isinstance(value, list) and (value == ['dir'] or
            (len(value) == 2 and (value[0] in ('file', 'link') or (name == 'node_modules' and value[0] == 'tree')) and isinstance(value[1], str))),
            f'Invalid state: {name}')
    if value[0] in ('file', 'tree'):
        require(len(value[1]) == 64 and all(c in '0123456789abcdef' for c in value[1]),
                f'Invalid file digest: {name}')


def validate_map(states):
    require(isinstance(states, dict), 'Invalid snapshot')
    for name, value in states.items():
        path = _validate_managed_path(name)
        _validate_managed_state(name, value)
        if len(path.parts) > 1:
            require(states.get(str(path.parent)) == ['dir'], f'Invalid parent: {name}')
    return states


def save_blob(path, value, blobs):
    blob = blobs / value[1]
    if not blob.exists():
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, 'rb') as stream, blob.open('xb') as output:
            require(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), f'Not a regular file: {path}')
            shutil.copyfileobj(stream, output)
    require(entry(blob) == value, f'File changed while taking snapshot: {path}')


def save_tree(path, value, blobs):
    tree = blobs / (value[1] + '.tree')
    shutil.copytree(path, tree, symlinks=True)
    require(entry(tree) == ['dir'] and tree_state(tree) == value,
            f'Dependency tree changed while taking snapshot: {path}')


def backup_metadata(path, destination):
    require(path.is_dir() and not path.is_symlink(), 'Invalid backup directory')
    require((path / 'transaction.json').is_file(),
            'Not a copy-deployment backup; use the migration backup for legacy links')
    metadata = read_json(path / 'transaction.json')
    require(isinstance(metadata, dict) and metadata.get('version') in (1, 2)
            and metadata.get('destination') == str(destination),
            'Backup belongs to another destination or format')
    for name in ('before', 'after', 'manifest_before', 'manifest_after'):
        validate_map(metadata[name])
    return metadata


def unchanged_tree(metadata):
    return (metadata['version'] == 2
            and metadata['before'].get('node_modules') == metadata['after'].get('node_modules'))


def load_backup(path, destination):
    metadata = backup_metadata(path, destination)
    require(entry(path / 'blobs') == ['dir'], 'Invalid backup blobs directory')
    for states in (metadata['before'], metadata['after']):
        for value in states.values():
            if value[0] == 'file':
                require(entry(path / 'blobs' / value[1]) == value, 'Missing or damaged backup content')
            if value[0] == 'tree' and not unchanged_tree(metadata):
                tree = path / 'blobs' / (value[1] + '.tree')
                require(entry(tree) == ['dir'] and tree_state(tree) == value, 'Missing or damaged dependency backup')
    return metadata


def backup_inventory(cache, destination):
    """Return recognized snapshots for this destination, newest first."""
    records = []
    for path in cache.glob('web-files.*'):
        try:
            backup_metadata(path, destination)
            timestamp = (path / 'transaction.json').stat().st_mtime_ns
        except (DeploymentError, OSError, ValueError, KeyError, TypeError):
            # Unknown, incomplete or other-destination entries are never pruned.
            continue
        records.append((timestamp, path))
    return [path for _, path in sorted(records, reverse=True)]


def backup_size(path):
    """Logical bytes of regular files; never traverse symlinks."""
    total = 0
    for directory, _, files in os.walk(path, followlinks=False, onerror=_raise):
        for name in files:
            info = (Path(directory) / name).lstat()
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total


def list_backups(cache, destination, existing_pending):
    print(f'Backups for {destination} (logical bytes; not an integrity audit):')
    for path in backup_inventory(cache, destination):
        active = ' [pending]' if existing_pending and existing_pending['backup'] == str(path) else ''
        print(f'{backup_size(path):12d}  {path}{active}')
    print('Unrecognized/incomplete and other-destination backups are excluded.')


def _validate_prunable_backup(path, destination):
    require({item.name for item in path.iterdir()} == {'blobs', 'transaction.json'}
            and entry(path / 'blobs') == ['dir'], 'Unexpected backup contents')
    metadata = load_backup(path, destination)
    expected = set()
    for states in (metadata['before'], metadata['after']):
        for value in states.values():
            if value[0] == 'file':
                expected.add(value[1])
            elif value[0] == 'tree' and not unchanged_tree(metadata):
                expected.add(value[1] + '.tree')
    require({item.name for item in (path / 'blobs').iterdir()} == expected,
            'Unexpected backup blobs')


def prune_backups(cache, destination, pending, keep=BACKUPS_TO_KEEP, newest=None):
    require(keep >= 1, 'Keep count must be at least one')
    require(not pending.exists() and not pending.is_symlink(), 'Interrupted transaction pending; pruning refused')
    records = backup_inventory(cache, destination)
    if len(records) <= keep:
        return
    # The just-committed backup is newest even if the wall clock moved backwards.
    records.sort(key=lambda path: path == newest, reverse=True)
    retained = 0
    for path in records:
        stage = destination / ('.picture-frame-stage-' + path.name)
        if stage.exists() or stage.is_symlink():
            print(f'Preserving backup with staging directory: {path}')
            continue
        try:
            _validate_prunable_backup(path, destination)
        except (DeploymentError, OSError, ValueError, KeyError, TypeError) as error:
            print(f'Preserving invalid backup: {path}: {error}', file=sys.stderr)
            continue
        if retained < keep:
            retained += 1
        else:
            shutil.rmtree(path)
            print(f'Pruned: {path}')
