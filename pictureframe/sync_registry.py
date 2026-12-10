"""Dormant configuration and persistent recipient registry for local catalogs."""
import ast
from dataclasses import dataclass
from pathlib import Path

from pictureframe import sync_delivery, sync_messages as sm


@dataclass(frozen=True)
class SyncSettings:
    enabled: bool
    hostname: str
    catalog: str
    hosts: tuple
    transfer_dir: str | None
    retry_seconds: int
    batch_size: int


def _host(value):
    if not isinstance(value, str) or not sm._HOST_PATTERN.fullmatch(value):
        raise ValueError('Invalid synchronization hostname')
    return value


def _catalog(value):
    if (not isinstance(value, str) or not value.endswith('.db') or
            value in ('.db', '..db') or '/' in value or '\\' in value or
            '\x00' in value or len(value) > 255):
        raise ValueError('Invalid synchronization catalog basename')
    return value


def _boolean(value):
    if type(value) is bool:
        return value
    if isinstance(value, str):
        if value.lower() in ('true', 'yes', '1', 'on'):
            return True
        if value.lower() in ('false', 'no', '0', 'off'):
            return False
    raise ValueError('Invalid SYNC_ENABLED')


def _integer(value, name, maximum):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError(f'Invalid {name}')
    return value


def load_settings(section, *, hostname, catalog):
    """Parse INI section (typed or ordinary ConfigParser) without I/O.

    Disabled legacy installations need no new keys. The roster includes the
    local host and all intended peers, not just those currently online.
    This function never activates the protocol or tests remote availability.
    """
    hostname, catalog = _host(hostname), _catalog(catalog)
    try:
        enabled = _boolean(section.get('SYNC_ENABLED', False))
        raw = section.get('SYNC_HOSTS', [])
        if isinstance(raw, str):
            raw = ast.literal_eval(raw)
        if not isinstance(raw, (list, tuple)):
            raise ValueError('SYNC_HOSTS must be a list of hostname/catalog pairs')
        hosts = {}
        for entry in raw:
            if not isinstance(entry, (list, tuple)) or len(entry) != 2:
                raise ValueError('Invalid SYNC_HOSTS entry')
            name, target = _host(entry[0]), _catalog(entry[1])
            if name in hosts:
                raise ValueError('Duplicate SYNC_HOSTS entry')
            hosts[name] = target
        if hosts and hosts.get(hostname) != catalog:
            raise ValueError('SYNC_HOSTS must include matching local hostname and catalog')
        if enabled and len(hosts) < 2:
            raise ValueError('SYNC_HOSTS must include at least one recipient')
        directory = section.get('SYNC_TRANSFER_DIR', None)
        if directory in (None, '', 'None'):
            directory = None
        elif not isinstance(directory, str) or not Path(directory).is_absolute() or '\x00' in directory:
            raise ValueError('SYNC_TRANSFER_DIR must be an absolute path')
        # EnvConfigParser appends a slash to *_DIR values. Compare the same
        # lexical directory consistently, without resolving symlinks or doing I/O.
        if directory is not None:
            directory = directory.rstrip('/') or '/'
        if enabled and directory is None:
            raise ValueError('SYNC_TRANSFER_DIR is required when enabled')
        retry = _integer(section.get('SYNC_RETRY_SECONDS', 30), 'SYNC_RETRY_SECONDS', 86400)
        batch = _integer(section.get('SYNC_BATCH_SIZE', 32), 'SYNC_BATCH_SIZE', 10000)
    except (SyntaxError, TypeError, RecursionError) as exc:
        raise ValueError('Invalid synchronization configuration') from exc
    return SyncSettings(enabled, hostname, catalog, tuple(sorted(hosts.items())), directory, retry, batch)


def _identity(connection, settings):
    if sync_delivery._file_catalog(connection) != settings.catalog:
        raise ValueError('Registry catalog does not match configuration')
    if not settings.enabled:
        raise ValueError('Synchronization registry is disabled')


def reconcile(connection, settings):
    """Explicitly register configured peers in an idle, local SQLite catalog.

    Missing entries are retained; route changes require an explicit future
    migration. No discovery, expiry, deletion or network access occurs.
    Caller must ensure the connection is local and has a bounded busy timeout.
    """
    _identity(connection, settings)
    if connection.in_transaction:
        raise ValueError('Delivery requires an idle connection')
    # Read identity and the complete retained roster in one SQLite snapshot.
    # Only a fully matching registry can bypass the write transaction. Missing
    # or changed state is rechecked by the existing transactional path.
    if (sync_delivery._has_table(connection, 'sync_registry_identity') and
            sync_delivery._has_table(connection, 'sync_host_registry')):
        rows = connection.execute('''SELECT i.hostname,i.catalog,r.hostname,r.catalog
            FROM sync_registry_identity AS i LEFT JOIN sync_host_registry AS r ON 1=1
            WHERE i.singleton=1''').fetchall()
        if rows and tuple(rows[0][:2]) == (settings.hostname, settings.catalog):
            retained = {row[2]: row[3] for row in rows if row[2] is not None}
            if all(retained.get(host) == catalog for host, catalog in settings.hosts
                   if host != settings.hostname):
                return retained
    with sync_delivery._transaction(connection):
        connection.execute('''CREATE TABLE IF NOT EXISTS sync_registry_identity (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), hostname TEXT NOT NULL,
            catalog TEXT NOT NULL)''')
        connection.execute('INSERT OR IGNORE INTO sync_registry_identity VALUES (1,?,?)',
                           (settings.hostname, settings.catalog))
        _check_identity(connection, settings)
        connection.execute('''CREATE TABLE IF NOT EXISTS sync_host_registry (
            hostname TEXT PRIMARY KEY, catalog TEXT NOT NULL)''')
        for host, catalog in settings.hosts:
            if host == settings.hostname:
                continue
            row = connection.execute('SELECT catalog FROM sync_host_registry WHERE hostname=?', (host,)).fetchone()
            if row is not None and row[0] != catalog:
                raise ValueError(f'Registry route changed for {host}; explicit migration required')
            connection.execute('INSERT OR IGNORE INTO sync_host_registry VALUES (?,?)', (host, catalog))
        result = _recipients(connection)
    return result


def _check_identity(connection, settings):
    row = connection.execute('SELECT hostname,catalog FROM sync_registry_identity WHERE singleton=1').fetchone()
    if row is None or tuple(row) != (settings.hostname, settings.catalog):
        raise ValueError('Registry belongs to another host or catalog')


def _recipients(connection):
    return dict(connection.execute('SELECT hostname,catalog FROM sync_host_registry ORDER BY hostname'))


def recipients(connection, settings):
    """Return the persisted fan-out roster; absent registry fails closed."""
    _identity(connection, settings)
    _check_identity(connection, settings)
    return _recipients(connection)
