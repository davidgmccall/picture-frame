#!/usr/bin/env python3
"""Private implementation of deploy-webserver.bash; no server launch.

The shell wrapper holds a host-local flock for mutating operations. Journaled
snapshots contain only managed paths and immutable content-addressed file data.
"""
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import shutil
import stat
from subprocess import SubprocessError  # nosec B404 - only catches subprocess exceptions
import sys
import tempfile

from pictureframe.deployment_filesystem import (
    DeploymentError, require, entry, tree_state, managed_entry,
    write_json, read_json, replace_entry,
)
from pictureframe.deployment_dependencies import (
    validate_source, dependency_key, validate_dependencies, install_dependencies,
    dependencies_current,
)
from pictureframe.deployment_backups import (
    FILES, ROOTS, validate_map, save_blob, save_tree, load_backup,
    list_backups, prune_backups,
)
from pictureframe.web_assets import (ASSET_DIRECTORIES as ASSETS, ASSET_SUFFIXES,
                                     ASSET_EXCLUDED_NAMES)

def snapshot(root):
    states = {}

    def visit(name):
        path = root / name
        value = managed_entry(path, name)
        if value is None:
            return
        states[name] = value
        # Dependencies are one opaque, fingerprinted tree; assets are individual entries.
        if value == ['dir'] and name.split('/')[0] in ASSETS:
            for child in sorted(path.iterdir()):
                visit(f'{name}/{child.name}')

    for name in ROOTS:
        visit(name)
    return states


def desired(source):
    result = {}
    origins = {}
    for name in FILES:
        if name == 'index.html':
            result[name] = result['frame.html']
            origins[name] = origins['frame.html']
        else:
            path = source / name
            value = entry(path)
            require(value and value[0] == 'file', f'Expected regular source file: {path}')
            result[name] = value
            origins[name] = path

    def visit(name):
        path = source / name
        if path.name.startswith('.') or path.name in ASSET_EXCLUDED_NAMES:
            return
        mode = path.lstat().st_mode
        # Skip development artwork and other non-runtime regular files without
        # hashing them. Never follow a source asset symlink or special file.
        if stat.S_ISREG(mode) and not path.name.endswith(ASSET_SUFFIXES):
            return
        value = entry(path)
        require(value and value[0] in ('file', 'dir'), f'Unsafe asset source: {path}')
        if value == ['dir']:
            for child in sorted(path.iterdir()):
                visit(f'{name}/{child.name}')
            # Keep the two required roots; omit empty or development-only trees.
            if name in ASSETS or any(key.startswith(name + '/') for key in result):
                result[name] = value
        else:
            result[name] = value
            origins[name] = path

    for name in ASSETS:
        require(entry(source / name) == ['dir'], f'Expected real asset directory: {name}')
        visit(name)
    return result, origins


def allowed_existing(current, previous, target):
    for name, value in current.items():
        # Legacy deployment owned only the fixed top-level symlink names.
        if '/' not in name and value[0] == 'link':
            continue
        # Adopt identical regular files; never overwrite unknown differing data.
        require(value == previous.get(name) or value == target.get(name),
                f'Refusing to overwrite unmanaged or modified entry: {name}')


def directory_state(value):
    return value is not None and value[0] in ('dir', 'tree')


def compatible(current, before, after):
    for name in current.keys() | before.keys() | after.keys():
        value, old, new = current.get(name), before.get(name), after.get(name)
        # Directory type transitions require removal before creation. An
        # interruption may leave that entry absent; descendants are checked too.
        gap = value is None and old != new and (directory_state(old) or directory_state(new))
        require(value == old or value == new or gap,
                f'Unexpected change since deployment: {name}')


def transition(destination, target, before, after, blobs, staging):
    current = snapshot(destination)
    compatible(current, before, after)
    # Remove obsolete children before parents, and incompatible directory
    # types before creating their replacement. Same-type files replace atomically.
    for name in sorted(current, key=lambda n: (-n.count('/'), n)):
        old, new = current[name], target.get(name)
        if new is None or (old != new and (directory_state(old) or directory_state(new))):
            replace_entry(destination, name, None, old, blobs, staging)
            del current[name]
            print(f'Removed: {name}', flush=True)
    for name in sorted(target, key=lambda n: (n.count('/'), n)):
        old, new = current.get(name), target[name]
        if old != new:
            replace_entry(destination, name, new, old, blobs, staging)
            print(f'Updated: {name}', flush=True)
    require(snapshot(destination) == target, 'Deployment verification failed')


def clean_staging(staging):
    for path in staging.iterdir():
        if path.name == 'entry' and (path.is_symlink() or path.is_file()):
            path.unlink()
        elif path.name in ('dependency-old', 'dependency-new') and entry(path) == ['dir']:
            shutil.rmtree(path)
        else:
            raise DeploymentError('Unexpected staging contents')


def finish(destination, backup, metadata, direction, manifest, pending):
    target = metadata['after' if direction == 'apply' else 'before']
    # The journal owns this unique, deterministic staging directory. A killed
    # process can leave a temporary entry or one of the staged dependency trees.
    staging = destination / ('.picture-frame-stage-' + backup.name)
    if staging.exists() or staging.is_symlink():
        require(entry(staging) == ['dir'], 'Unsafe staging directory')
        clean_staging(staging)
    else:
        staging.mkdir(mode=0o700)
    try:
        transition(destination, target, metadata['before'], metadata['after'],
                   backup / 'blobs', staging)
        write_json(manifest, metadata['manifest_after' if direction == 'apply' else 'manifest_before'])
    finally:
        clean_staging(staging)
        staging.rmdir()
    pending.unlink()


def _recover_pending(mode, destination, argument, existing_pending, manifest, pending, previous):
    backup = Path(existing_pending['backup'])
    metadata = load_backup(backup, destination)
    if mode == '--dry-run':
        raise DeploymentError(f'Interrupted transaction pending: {backup}; apply or roll back first')
    if mode == '--rollback':
        require(Path(argument).resolve() == backup, 'Finish or roll back the pending transaction first')
    else:
        direction = existing_pending['direction']
        require(direction in ('apply', 'rollback'), 'Invalid pending operation')
        print(f'Recovering interrupted {direction}: {backup}', flush=True)
        finish(destination, backup, metadata, direction, manifest, pending)
        previous = validate_map(read_json(manifest))
    return previous


def _state_directory(mode):
    # Ownership metadata is persistent state, not disposable cache data.
    cache = Path.home() / '.local' / 'state' / 'picture-frame'
    if mode not in ('--dry-run', '--list-backups'):
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.path.lexists(cache):
        info = cache.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
                and not info.st_mode & 0o077, 'Unsafe deployment state directory (expected owner-only directory)')
    return cache


def main(mode, destination, argument):
    cache = _state_directory(mode)
    key = hashlib.sha256(os.fsencode(destination)).hexdigest()
    manifest = cache / f'web-manifest-{key}.json'
    pending = cache / f'web-pending-{key}.json'
    previous = validate_map(read_json(manifest)) if os.path.lexists(manifest) else {}
    existing_pending = read_json(pending) if os.path.lexists(pending) else None
    if mode == '--list-backups':
        list_backups(cache, destination, existing_pending)
        return
    if mode == '--prune':
        prune_backups(cache, destination, pending, int(argument))
        return
    if existing_pending:
        previous = _recover_pending(mode, destination, argument, existing_pending,
                                    manifest, pending, previous)
    if mode == '--rollback':
        backup = Path(argument).resolve()
        metadata = load_backup(backup, destination)
        require(previous in (metadata['manifest_before'], metadata['manifest_after']),
                'Manifest changed since deployment')
        compatible(snapshot(destination), metadata['before'], metadata['after'])
        write_json(pending, {'backup': str(backup), 'direction': 'rollback'})
        finish(destination, backup, metadata, 'rollback', manifest, pending)
        print('PASS: Previous deployment restored. No service restart requested.')
        return
    with ExitStack() as resources:
        deploy(mode, destination, Path(argument), cache, manifest, pending, previous, resources)


def _prepare_dependencies(mode, destination, source, cache, current, target, key, resources):
    if dependencies_current(destination, current, key):
        validate_dependencies(source, destination)
        target['node_modules'] = current['node_modules']
        dependency_root = destination / 'node_modules'
    elif mode == '--dry-run':
        target['node_modules'] = ['tree', 'install']
        print('Node dependencies require installation (dry run: npm not executed).')
        dependency_root = None
    else:
        staging = Path(resources.enter_context(tempfile.TemporaryDirectory(prefix='web-npm.', dir=cache)))
        dependency_root = install_dependencies(source, staging, key)
        target['node_modules'] = tree_state(dependency_root)
    return dependency_root


def _create_backup(destination, source, cache, current, target, origins,
                   dependency_root, previous, source_target):
    backup = Path(tempfile.mkdtemp(prefix='web-files.', dir=cache))
    blobs = backup / 'blobs'
    blobs.mkdir()
    for name, value in current.items():
        if value[0] == 'file':
            save_blob(destination / name, value, blobs)
        elif value[0] == 'tree' and value != target.get(name):
            save_tree(destination / name, value, blobs)
    for name, path in origins.items():
        save_blob(path, target[name], blobs)
    if current.get('node_modules') != target['node_modules']:
        save_tree(dependency_root, target['node_modules'], blobs)
    require(snapshot(destination) == current, 'Destination changed during snapshot')
    require(desired(source)[0] == source_target, 'Source changed during snapshot')
    metadata = {'version': 2, 'destination': str(destination), 'before': current,
                'after': target, 'manifest_before': previous, 'manifest_after': target}
    write_json(backup / 'transaction.json', metadata)
    return backup, metadata


def deploy(mode, destination, source, cache, manifest, pending, previous, resources):
    target, origins = desired(source)
    identity = validate_source(source, destination)
    require(desired(source)[0] == target, 'Source changed during validation')
    current = snapshot(destination)
    key = dependency_key(source, identity, target)
    # Check ownership before running npm. Never adopt an unknown real dependency tree.
    allowed_existing(current, previous, target)
    dependency_root = _prepare_dependencies(mode, destination, source, cache,
                                            current, target, key, resources)
    # Source snapshot comparisons must exclude the separately staged dependency tree.
    source_target = {name: value for name, value in target.items() if name != 'node_modules'}
    changes = sorted(name for name in current.keys() | target.keys()
                     if current.get(name) != target.get(name))
    print('\nDeployment plan')
    for name in changes:
        print(f'{name}: {current.get(name, ["absent"])[0]} -> {target.get(name, ["absent"])[0]}')
    print(f'Changes: {len(changes)}', flush=True)
    if mode == '--dry-run':
        print('PASS: Dry run; no files changed.')
        return
    if not changes:
        if previous != target:
            write_json(manifest, target)
        print('PASS: Deployment already current.')
        return
    backup, metadata = _create_backup(destination, source, cache, current, target,
                                      origins, dependency_root, previous, source_target)
    write_json(pending, {'backup': str(backup), 'direction': 'apply'})
    print(f'Backup: {backup}', flush=True)
    import shlex
    script = Path(__file__).resolve().with_suffix('.bash')
    print('Rollback: ' + shlex.join(['bash', str(script), '--dest', str(destination),
                                      '--rollback', str(backup)]), flush=True)
    finish(destination, backup, metadata, 'apply', manifest, pending)
    print('PASS: Deployment complete. Generated files and unrelated files were not changed.')
    print('No explicit restart requested. Use your normal picture-frame restart when appropriate.')
    try:
        prune_backups(cache, destination, pending, newest=backup)
    except (DeploymentError, OSError, ValueError, KeyError, TypeError) as error:
        # Deployment has committed; retention failure must not block startup.
        print(f'WARNING: Backup pruning failed: {error}', file=sys.stderr)


if __name__ == '__main__':
    try:
        main(sys.argv[1], Path(sys.argv[2]), sys.argv[3])
    except (DeploymentError, OSError, ValueError, KeyError, TypeError, SubprocessError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        sys.exit(1)
