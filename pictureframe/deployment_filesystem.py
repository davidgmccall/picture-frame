"""Filesystem primitives for deployment; no transaction or backup ownership."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile


class DeploymentError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise DeploymentError(message)


def file_fingerprint(path):
    # Do not follow a symlink or block on a FIFO substituted after lstat.
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        mode = os.fstat(stream.fileno()).st_mode
        require(stat.S_ISREG(mode), f'Not a regular file: {path}')
        checksum = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(chunk)
        return checksum.hexdigest(), stat.S_IMODE(mode)


def digest(path):
    return file_fingerprint(path)[0]


def entry(path, *, include_mode=False):
    """Never follow a final symlink or read special files."""
    try:
        mode = path.lstat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return None
    if stat.S_ISLNK(mode):
        return ['link', os.readlink(path)]
    if stat.S_ISREG(mode):
        checksum, file_mode = file_fingerprint(path)
        value = ['file', checksum]
        if include_mode:
            value.append(file_mode)
        return value
    if stat.S_ISDIR(mode):
        return ['dir']
    raise DeploymentError(f'Unexpected special file: {path}')


def tree_state(root):
    """Fingerprint dependency contents and executable bits without following links."""
    records = {}
    for directory, dirs, files in os.walk(root, followlinks=False, onerror=_raise):
        parent = Path(directory)
        prefix = parent.relative_to(root).parts
        for name in dirs + files:
            path = parent / name
            value = entry(path, include_mode=True)
            require(value is not None, f'Dependency entry disappeared: {path}')
            if value[0] == 'link':
                require(not os.path.isabs(value[1]) and os.path.commonpath((root, (parent / value[1]).resolve())) == str(root),
                        f'Unsafe dependency link: {path}')
            records['/'.join((*prefix, name))] = value
    return ['tree', hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()]


def _raise(error):
    raise error


def managed_entry(path, name):
    value = entry(path)
    if name == 'node_modules' and value == ['dir']:
        return tree_state(path)
    return value


def write_json(path, data):
    # Same-directory rename means readers see the old or new complete JSON.
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False,
                                     prefix='.json-', encoding='utf-8') as stream:
        temporary = Path(stream.name)
        try:
            json.dump(data, stream, sort_keys=True)
            stream.write('\n')
            stream.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def read_json(path):
    require(not path.is_symlink() and path.is_file(), f'Invalid metadata: {path}')
    return json.loads(path.read_text(encoding='utf-8'))


def replace_entry(destination, name, value, old, blobs, staging):
    path = destination / name
    # All parent components must still be real directories.
    parent = path.parent
    while parent != destination:
        require(entry(parent) == ['dir'], f'Unsafe destination parent: {parent}')
        parent = parent.parent
    require(managed_entry(path, name) == old, f'Destination changed during deployment: {name}')
    if value is None:
        if old[0] == 'tree':
            path.rename(staging / 'dependency-old')
        elif old == ['dir']:
            path.rmdir()  # Never recursively remove an unknown file.
        else:
            path.unlink()
        return
    if value[0] == 'tree':
        temporary = staging / 'dependency-new'
        shutil.copytree(blobs / (value[1] + '.tree'), temporary, symlinks=True)
        require(tree_state(temporary) == value, 'Staged dependency content mismatch')
        require(managed_entry(path, name) is None, f'Destination changed during deployment: {name}')
        temporary.rename(path)
        return
    if value == ['dir']:
        path.mkdir()
        return
    _replace_file_or_link(path, name, value, old, blobs, staging)


def _replace_file_or_link(path, name, value, old, blobs, staging):
    # Stage on the destination filesystem. For absent entries, use link(2)
    # (regular files) or symlink(2) so a late-arriving file is never overwritten.
    if value[0] == 'link' and old is None:
        path.symlink_to(value[1])
        return
    temporary = staging / 'entry'
    temporary.unlink(missing_ok=True)
    if value[0] == 'file':
        shutil.copyfile(blobs / value[1], temporary)
        temporary.chmod(0o644)
    else:
        temporary.symlink_to(value[1])
    require(managed_entry(path, name) == old, f'Destination changed during deployment: {name}')
    if old is None:
        os.link(temporary, path)
        temporary.unlink()
    else:
        os.replace(temporary, path)
