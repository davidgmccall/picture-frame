#! /usr/bin/env python3

"""Pictures Info Database"""

# pylint: disable=consider-using-f-string,invalid-name,too-many-lines

import argparse
import datetime
import fcntl
import glob
import json
import os
import pathlib
import re
import shutil
import signal
import socket
import sqlite3
import hashlib
import sys
import threading
import tempfile
from contextlib import closing, contextmanager
from contextvars import ContextVar
import time
from pictureframe import photo_metadata, photo_queries, photo_scanner
from pictureframe.image_processing import read_photo_dimensions
from pictureframe.photo_scanner import find_files
from pictureframe.photo_metadata import (
    person_name_rules as _person_name_rules,
    scan_person_names as _scan_person_names,
)
from pictureframe.diagnostics import ExceptionReporter
from pictureframe.log_paths import fallback_log_path

from pictureframe.configuration import (ConfigurationError, DATABASE_REQUIRED,
                                        database_journal_mode, load_config)
try:
    from libxmp.utils import file_to_dict
except (ImportError, OSError):
    file_to_dict = None
from unbuflogger import UnbufferedLogger

_normalize_person_name = photo_metadata.normalize_person_name

HOSTNAME = socket.gethostname()
IN_REVIEW = False
SKIP_TEXT_ONLY = False
logger = None  # pylint: disable=invalid-name
PEOPLE = ()
THREAD_QUIT = False
IMPORT_DIR = None
_database_lock = threading.RLock()
_import_workers_lock = threading.Lock()
_import_workers = set()


def is_in_review():
    """Return the current database navigation mode."""
    return bool(IN_REVIEW)


def toggle_review(mode=True):
    """Switch navigation mode without exposing state mutation to callers."""
    global IN_REVIEW
    IN_REVIEW = False if IN_REVIEW == mode else mode


def is_in_text_review():
    return IN_REVIEW == photo_queries.TEXT_REVIEW


def adapt_date(val):
    """Adapt datetime.date to date."""
    return val.strftime("%Y-%m-%d %H:%M:%S")


def adapt_datetime(val):
    """Adapt datetime.datetime to timezone-naive date."""
    return val.replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")


sqlite3.register_adapter(datetime.date, adapt_date)
sqlite3.register_adapter(datetime.datetime, adapt_datetime)


def convert_datetime(val):
    """Convert stored date/time values using the existing database format."""
    if isinstance(val, (bytes, bytearray)):
        val_str = val.decode()
        if re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", val_str):
            val_str = re.sub(r"\..*$", "", val_str)
            if len(val_str) == 19 and val_str.isascii():
                try:
                    return datetime.datetime.fromisoformat(val_str)
                except ValueError:
                    pass
            return datetime.datetime.strptime(val_str, "%Y-%m-%d %H:%M:%S")
    if isinstance(val, (int, float)):
        return datetime.datetime.fromtimestamp(int(val))
    return val


for _type in ("date", "datetime", "timestamp"):
    sqlite3.register_converter(_type, convert_datetime)


def _database_notification_interval():
    """Read the optional process-local cooldown, using a safe default."""
    try:
        seconds = int(os.environ.get("PICTURE_FRAME_DB_NOTIFY_COOLDOWN", "300"))
    except ValueError:
        return 300
    return seconds if 0 <= seconds <= 86400 else 300


_exception_reporter = ExceptionReporter(deduplicate=True, repeat_interval=_database_notification_interval())
display_handles_catalog_locks = ContextVar("display_handles_catalog_locks", default=False)


def is_catalog_locked(error):
    """Recognize SQLite busy and lock results, including extended result codes."""
    code = getattr(error, "sqlite_errorcode", 0)
    return isinstance(error, sqlite3.OperationalError) and code & 0xff in (
        sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED,
    )


def _gui_catalog_context():
    """Only GUI callbacks need immediate access; workers may wait normally."""
    return (display_handles_catalog_locks.get()
            and threading.current_thread() is threading.main_thread())


@contextmanager
def _catalog_access():
    """Do not wait for a worker holding the local catalog mutex on Tk."""
    if not _database_lock.acquire(blocking=not _gui_catalog_context()):
        error = sqlite3.OperationalError("photo catalog is busy in another thread")
        error.sqlite_errorcode = sqlite3.SQLITE_BUSY
        raise error
    try:
        yield
    finally:
        _database_lock.release()


def _catalog_connection(path):
    """Keep implicit imports and backups off the GUI polling/navigation path."""
    if _gui_catalog_context():
        return Connection(path, timeout=0, copy=False, import_db=False)
    return Connection(path)


def check_catalog_readable(path):
    """Check whether a catalog read can proceed without adding a busy wait."""
    uri = pathlib.Path(path).absolute().as_uri() + "?mode=ro"
    with _catalog_access(), closing(sqlite3.connect(uri, uri=True, timeout=0)) as connection:
        connection.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()


def log_exception(e, additional=None, push_over=True):
    """Log an exception and optionally send a notification."""
    if display_handles_catalog_locks.get() and is_catalog_locked(e):
        return
    _exception_reporter.report(e, logger=logger, hostname=HOSTNAME,
                               filename=__file__, additional=additional,
                               notify=push_over,
                               notification_key="catalog-lock" if is_catalog_locked(e) else None,
                               app_token=os.environ.get("PUSHOVER_DB_APP_TOKEN") or None)


class CursorWrapper:
    """Database Cursor"""

    def __init__(self, cursor):
        self.cursor = cursor

    def __enter__(self):
        return self.cursor

    def __exit__(self, exec_class, exc, _traceback):
        self.cursor.close()

    def execute(self, query, params=None):
        """Execute query"""
        if query and params:
            return self.cursor.execute(query, params)

        return self.cursor.execute(query)

    def fetchone(self):
        """Fetch one row"""
        return self.cursor.fetchone()

    def fetchall(self):
        """Fetch all rows"""
        return self.cursor.fetchall()


class Connection:
    """Picture Info Database Connection"""

    scanner_reads = ContextVar("scanner_reads", default=False)
    wal_catalog = None

    @classmethod
    def configure_journal(cls, settings, path):
        """Only the configured active catalog may be created in WAL mode."""
        cls.wal_catalog = (os.path.realpath(path)
                           if database_journal_mode(settings) == 'WAL' else None)

    def _prepare_new_catalog(self, kwargs):
        if (self.wal_catalog is not None and not kwargs.get('uri')
                and os.path.realpath(self.path) == self.wal_catalog):
            from pictureframe.catalog_journal import prepare_wal_catalog
            prepare_wal_catalog(self.path)

    def __init__(self, path, **kwargs):
        self.conn = None
        try:
            self.path = path
            copy_db = kwargs.pop("copy", True)
            import_db = kwargs.pop("import_db", True)

            if "detect_types" not in kwargs:
                kwargs["detect_types"] = (
                    sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES
                )

            self._prepare_new_catalog(kwargs)
            self.conn = sqlite3.connect(self.path, **kwargs)

            self.conn.row_factory = sqlite3.Row

            # Check the actual database on every open, including replaced files.
            if not self._schema_ready():
                self._initialize_schema()
                self._ensure_photo_metadata_columns()

            self._import_or_backup(import_db, copy_db)

        # pylint: disable=broad-exception-caught
        except BaseException as e:
            if self.conn is not None:
                try:
                    self.conn.close()
                except Exception as close_error:
                    e.add_note(f"Database cleanup failed: {close_error}")
            if isinstance(e, Exception):
                log_exception(e)
            raise

    def _import_or_backup(self, import_db, copy_db):
        """Prefer pending imports over an ordinary connection backup."""
        if import_db and IMPORT_DIR:
            filename = HOSTNAME + os.path.basename(self.path)
            stem, extension = os.path.splitext(filename)
            base, suffix = os.path.splitext(stem)
            import_db_name = os.path.join(
                IMPORT_DIR, (base if suffix else stem) + ".import" + extension
            )
            merge_db(self, import_db_name)
        elif copy_db:
            self.backup()

    def _schema_ready(self):
        """Check required tables and indexes without opening a write transaction."""
        return self.fetchone("""SELECT (SELECT count(*) FROM sqlite_master WHERE
            (type = 'table' AND name IN ('pictures', 'grp_name', 'person', 'people', 'groups', 'text_keeps'))
            OR (type = 'index' AND tbl_name = 'pictures' AND name IN
                ('pictures_anniversary_idx', 'pictures_eligible_idx', 'pictures_history_idx',
                 'pictures_review_idx'))) = 10
            AND (SELECT count(*) FROM pragma_table_info('pictures')
                 WHERE name IN ('width', 'height', 'dimensions_file_stamp', 'rotation_mirror', 'text_only', 'text_scan_stamp', 'face_scan_key', 'face_bounds')) = 8""")[0] == 1

    def _initialize_schema(self):
        """Create missing schema objects, including indexes on older databases."""
        self.execute("CREATE TABLE IF NOT EXISTS text_keeps (path TEXT NOT NULL PRIMARY KEY)")
        # make sure tables exist
        self.execute(""" CREATE TABLE IF NOT EXISTS
                          pictures(
                           id integer PRIMARY KEY,
                           path text NOT NULL UNIQUE,
                           timestamp timestamp,
                           year integer,
                           month integer,
                           day integer,
                           rotation integer NOT NULL,
                           show BOOL NOT NULL,
                           lastShownTS timestamp,
                           width integer,
                           height integer,
                           dimensions_file_stamp text,
                           rotation_mirror integer,
                           text_only integer,
                           text_scan_stamp text,
                           face_scan_key text,
                           face_bounds text
                         ); """)

        self.execute("""CREATE TABLE IF NOT EXISTS
                         "grp_name" (
                           "id"	INTEGER NOT NULL,
                           "name"	TEXT NOT NULL UNIQUE,
                           PRIMARY KEY("id")
                         );""")

        self.execute("""CREATE TABLE IF NOT EXISTS
                        "person" (
                          "id"	INTEGER NOT NULL,
                          "name"	TEXT NOT NULL UNIQUE,
                          PRIMARY KEY("id")
                        );""")

        self.execute("""CREATE TABLE IF NOT EXISTS
                         "people" (
                          "id"	INTEGER NOT NULL,
                          "person_id"	INTEGER NOT NULL,
                          "picture_id"	INTEGER NOT NULL,
                          FOREIGN KEY("picture_id") REFERENCES "pictures"("id"),
                          UNIQUE("picture_id","person_id"),
                          FOREIGN KEY("person_id") REFERENCES "person"("id"),
                          PRIMARY KEY("id")
                        );""")

        self.execute("""CREATE TABLE IF NOT EXISTS
                         "groups" (
                           "id"	integer NOT NULL,
                           "group_id"	INTEGER NOT NULL,
                           "person_id"	INTEGER NOT NULL,
                           FOREIGN KEY("person_id") REFERENCES "person"("id"),
                           PRIMARY KEY("id"),
                           UNIQUE("group_id","person_id"),
                           FOREIGN KEY("group_id") REFERENCES "grp_name"("id")
                         )""")

        # Partial indexes exclude hidden pictures and preserve selection order.
        self.execute("""CREATE INDEX IF NOT EXISTS pictures_anniversary_idx
            ON pictures(month, day, lastShownTS, timestamp DESC)
            WHERE show = 1""")
        self.execute("""CREATE INDEX IF NOT EXISTS pictures_eligible_idx
            ON pictures(lastShownTS, timestamp DESC)
            WHERE show = 1""")

        # History includes hidden pictures; review selects hidden pictures only.
        self.execute("""CREATE INDEX IF NOT EXISTS pictures_history_idx
            ON pictures(lastShownTS) WHERE lastShownTS IS NOT NULL""")
        self.execute("""CREATE INDEX IF NOT EXISTS pictures_review_idx
            ON pictures(timestamp) WHERE show = 0""")

    def _ensure_photo_metadata_columns(self):
        """Upgrade older catalogs atomically, including concurrent first opens."""
        self.conn.execute("BEGIN IMMEDIATE")
        with self.conn:
            columns = {row["name"] for row in self.fetchall("PRAGMA table_info(pictures)")}
            for name, statement in (
                ("width", "ALTER TABLE pictures ADD COLUMN width integer"),
                ("height", "ALTER TABLE pictures ADD COLUMN height integer"),
                ("dimensions_file_stamp", "ALTER TABLE pictures ADD COLUMN dimensions_file_stamp text"),
                ("rotation_mirror", "ALTER TABLE pictures ADD COLUMN rotation_mirror integer"),
                ("text_only", "ALTER TABLE pictures ADD COLUMN text_only integer"),
                ("text_scan_stamp", "ALTER TABLE pictures ADD COLUMN text_scan_stamp text"),
                ("face_scan_key", "ALTER TABLE pictures ADD COLUMN face_scan_key text"),
                ("face_bounds", "ALTER TABLE pictures ADD COLUMN face_bounds text"),
            ):
                if name not in columns:
                    self.conn.execute(statement)

    def __enter__(self):
        return self

    def __exit__(self, exec_class, exc, _traceback):
        self.close()

    def backup(self):
        """Backup database"""
        from pictureframe.sync_interlock import legacy_access
        with legacy_access() as allowed:
            if not allowed:
                return
            if IMPORT_DIR and HOSTNAME:
                destination = os.path.join(IMPORT_DIR, HOSTNAME + os.path.basename(self.path))
                with _database_lock, tempfile.TemporaryDirectory(prefix="picture-backup-", dir=None if _is_rclone_transfer(destination) else IMPORT_DIR) as scratch:
                    backup_path = os.path.join(scratch, "backup.db")
                    with closing(sqlite3.connect(backup_path)) as bk:
                        self.conn.backup(bk)
                        _normalize_transfer_snapshot(bk)
                    if _is_rclone_transfer(destination):
                        _publish_transfer_snapshot(backup_path, destination)
                    else:
                        shutil.move(backup_path, destination)

    def close(self):
        """Close database"""
        try:
            self.conn.close()
        # pylint: disable=broad-exception-caught
        except Exception as e:
            log_exception(e)
            raise

    @contextmanager
    def _read_busy_timeout(self, limit_ms):
        """Cap the SQLite busy handler for a read, restoring it before writes."""
        if not isinstance(self.conn, sqlite3.Connection):
            yield
            return
        with closing(self.conn.execute("PRAGMA busy_timeout")) as cursor:
            previous = cursor.fetchone()[0]
        if previous <= limit_ms:
            yield
            return
        with closing(self.conn.execute(f"PRAGMA busy_timeout={limit_ms}")):
            pass
        try:
            yield
        finally:
            with closing(self.conn.execute(f"PRAGMA busy_timeout={previous}")):
                pass

    def _read_once(self, query, params, method, limit_ms):
        """Close failed cursors and materialized reads; transfer streaming ownership."""
        cursor = None
        try:
            with self._read_busy_timeout(limit_ms):
                cursor = self.conn.cursor()
                wrapper = CursorWrapper(cursor)
                wrapper.execute(query, params)
                if method is not None:
                    return getattr(wrapper, method)()
            cursor = None
            return wrapper
        finally:
            if cursor is not None:
                cursor.close()

    def _read(self, query, params, method=None):
        """Retry only SQLite contention, never replay a read inside a transaction."""
        gui = display_handles_catalog_locks.get()
        attempts = 1 if gui else (40 if self.scanner_reads.get() else 4)
        limit_ms = 0 if gui else 250
        try:
            attempt = 0
            while True:
                try:
                    return self._read_once(query, params, method, limit_ms)
                except sqlite3.OperationalError as error:
                    if (attempt + 1 == attempts or not is_catalog_locked(error)
                            or self.conn.in_transaction):
                        raise
                    time.sleep(0.05)
                    attempt += 1
        # pylint: disable=broad-exception-caught
        except Exception as error:
            log_exception(error)
            raise

    def select(self, query, params=None):
        """Open a read cursor; iteration after return is not replayed."""
        return self._read(query, params)

    def fetchall(self, query, params=None):
        """Materialize a read query, retrying before returning any rows."""
        return self._read(query, params, "fetchall")

    def fetchone(self, query, params=None):
        """Read one row, retrying before returning it."""
        return self._read(query, params, "fetchone")

    # A V1 receipt does not identify its photo path. Protect the entire catalog
    # once any synchronization schema exists, including partial installations.
    _NO_SYNC_HISTORY = ("NOT EXISTS (SELECT 1 FROM main.sqlite_master "
                        "WHERE lower(name) GLOB 'sync_*')")

    def has_sync_history(self):
        """Check for synchronization schema without creating any objects."""
        return not bool(self.fetchone("SELECT " + self._NO_SYNC_HISTORY)[0])

    def remove_picture_rows(self, picture_path=None, *, excluded_formats=False):
        """Remove only legacy rows; recheck the guard within the write transaction."""
        if not excluded_formats and not isinstance(picture_path, str):
            raise ValueError("A photograph path is required")
        if self.has_sync_history():
            return False
        if excluded_formats:
            where = "(path LIKE '%gif' OR path LIKE '%.log%')"
            params = ()
        else:
            where = "path = ?"
            params = (picture_path,)
        # Both statements check history again under the same SQLite transaction.
        # A competing activation cannot interleave after the first write starts.
        predicate = where + " AND " + self._NO_SYNC_HISTORY
        self.commit(statements=(
            ("DELETE FROM people WHERE picture_id IN "
             "(SELECT id FROM pictures WHERE " + predicate + ")", params),
            ("DELETE FROM pictures WHERE " + predicate, params),
        ))
        return not self.has_sync_history()

    def execute(self, query, params=None):
        """Execute query"""
        self.commit(query, params)

    def commit(self, query=None, params=None, tries=60, *, many=False, statements=None):
        """Commit one statement or an atomic batch; retry only lock contention."""
        if _gui_catalog_context():
            tries = min(tries, 1)
        while tries > 0:
            started = False
            try:
                self.conn.execute("begin")
                started = True
                self._execute_statements(query, params, many, statements)
                self.conn.commit()
                return
            except BaseException as e:
                if started:
                    try:
                        self.conn.rollback()
                    except Exception as rollback_error:
                        e.add_note(f"Database rollback failed: {rollback_error}")
                        raise e from rollback_error
                tries -= 1
                retryable = _is_retryable_lock_error(e)
                if tries > 0 and retryable:
                    time.sleep(0.1)
                else:
                    if isinstance(e, Exception):
                        log_exception(e)
                    raise

    def _execute_statements(self, query, params, many, statements):
        """Dispatch statements inside the transaction owned by commit."""
        if statements is not None:
            for statement, arguments in statements:
                self.conn.execute(statement, arguments)
        elif many:
            self.conn.executemany(query, params)
        elif query and params:
            self.conn.execute(query, params)
        elif query:
            self.conn.execute(query)


def _is_retryable_lock_error(e):
    """Recognize SQLite lock contention, including extended error codes."""
    code = getattr(e, "sqlite_errorcode", None)
    return isinstance(e, sqlite3.OperationalError) and (
        (code is not None and code & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED))
        or (code is None and "locked" in str(e).lower()))


def _local_import_path(conn_db, path):
    """Match Camera Uploads edits across hosts with different directory spellings."""
    spaced, compact = "Camera Uploads/", "CameraUploads/"
    if path.startswith(spaced):
        alternate = compact + path.removeprefix(spaced)
    elif path.startswith(compact):
        alternate = spaced + path.removeprefix(compact)
    else:
        return path
    match = conn_db.fetchone(
        "SELECT path FROM pictures WHERE path IN (?,?) ORDER BY path = ? DESC LIMIT 1",
        (path, alternate, path),
    )
    return path if match is None else match["path"]


_IMPORT_PICTURES_SQL = """insert into pictures (path, timestamp, year, month, day, rotation, show, rotation_mirror)
                    values (?,?,?,?,?,?,?,?) on conflict (path)
                    do update set rotation=excluded.rotation, show=excluded.show,
                        rotation_mirror=CASE
                            WHEN excluded.rotation_mirror IS NULL AND excluded.rotation = pictures.rotation
                            THEN pictures.rotation_mirror ELSE excluded.rotation_mirror END"""
_IMPORT_KEEPS_SQL = "INSERT OR IGNORE INTO text_keeps(path) VALUES (?)"


class _CameraImportDeferred(Exception):
    """Retain the complete incoming transfer; do not discard blocked edits."""


def _merge_camera_fenced_once(conn_db, rows, keeps):
    """Apply the scanner admission rule to legacy imports, atomically.

    Existing exact paths and established aliases retain their usual import
    behavior. Never infer an identity from a matching basename. If any new
    camera identity is blocked, roll back the entire transfer and retain it.
    """
    conn = conn_db.conn
    if conn.in_transaction:
        raise RuntimeError("Legacy import requires an idle database connection")
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE").close()
            for path, *fields in rows:
                path = _local_import_path(conn_db, path)
                if photo_scanner.camera_parts(path) is not None:
                    with closing(conn.execute("SELECT 1 FROM pictures WHERE path=?", (path,))) as cur:
                        existing = cur.fetchone() is not None
                    if not existing and not photo_scanner.camera_insert_allowed(conn, path):
                        raise _CameraImportDeferred()
                conn.execute(_IMPORT_PICTURES_SQL, (path, *fields)).close()
            for path in keeps:
                path = _local_import_path(conn_db, path)
                if photo_scanner.camera_parts(path) is not None:
                    with closing(conn.execute("SELECT 1 FROM pictures WHERE path=?", (path,))) as cur:
                        existing = cur.fetchone() is not None
                    # A camera override must refer to an established identity.
                    # Do not create a new path-only root or ambiguous override.
                    if not existing:
                        raise _CameraImportDeferred()
                conn.execute(_IMPORT_KEEPS_SQL, (path,)).close()
    except _CameraImportDeferred:
        if conn.in_transaction:
            raise RuntimeError("Deferred import failed to roll back")
        if logger:
            logger.warning("Deferred legacy Camera Uploads import; complete transfer retained")
        return False
    return True



def _merge_camera_fenced(conn_db, rows, keeps):
    """Retain the legacy bounded lock-retry behavior for an atomic import."""
    attempts = 1 if _gui_catalog_context() else 60
    attempt = 0
    while True:
        try:
            return _merge_camera_fenced_once(conn_db, rows, keeps)
        except Exception as error:
            if (conn_db.conn.in_transaction or not _is_retryable_lock_error(error)
                    or attempt + 1 == attempts):
                log_exception(error)
                raise
            time.sleep(0.1)
            attempt += 1


def merge_db(conn_db, import_db_filename, remove=True):
    """Merge import database"""
    from pictureframe.sync_interlock import legacy_access
    with legacy_access() as allowed:
        if not allowed:
            return
        if os.path.isfile(import_db_filename):
            if logger:
                logger.info(f"merge_db({conn_db.path},{import_db_filename})")
            with _database_lock, _import_publication_lock(import_db_filename):
                version = os.stat(import_db_filename)
                with _local_snapshot_source(import_db_filename) as local, Connection(str(local), import_db=False, copy=False) as imcon:
                    rows = [tuple(row[key] for key in (
                        "path", "timestamp", "year", "month", "day", "rotation", "show",
                        "rotation_mirror")) for row in imcon.fetchall("select * from pictures")]
                    keeps = [row["path"] for row in imcon.fetchall("SELECT path FROM text_keeps")]
                    if photo_scanner.camera_catalog(HOSTNAME, conn_db.path):
                        if not _merge_camera_fenced(conn_db, rows, keeps):
                            return
                    else:
                        rows = [(_local_import_path(conn_db, path), *fields) for path, *fields in rows]
                        conn_db.commit(_IMPORT_PICTURES_SQL, rows, many=True)
                        conn_db.commit(_IMPORT_KEEPS_SQL,
                                       [(_local_import_path(conn_db, path),) for path in keeps],
                                       many=True)
                conn_db.backup()
                if remove:
                    current = os.stat(import_db_filename)
                    if (version.st_size, version.st_mtime_ns, version.st_ino) != (current.st_size, current.st_mtime_ns, current.st_ino):
                        raise OSError("Import changed during merge; retaining it for the next attempt")
                    os.remove(import_db_filename)


def _is_rclone_transfer(path):
    """Recognize a Linux rclone mount, including paths reached via symlinks."""
    resolved = pathlib.Path(path).resolve()
    matches = []
    with open('/proc/self/mountinfo', encoding='utf-8') as mounts:
        for line in mounts:
            left, right = line.rstrip().split(' - ', 1)
            mount = pathlib.Path(re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), left.split()[4]))
            if resolved == mount or mount in resolved.parents:
                matches.append((len(mount.parts), right.split()[0]))
    return bool(matches and max(matches)[1] == 'fuse.rclone')


def _reject_transfer_sidecars(path):
    for suffix in ('-wal', '-shm', '-journal'):
        if os.path.lexists(str(path) + suffix):
            raise sqlite3.DatabaseError(f'Unexpected SQLite sidecar: {path}{suffix}')


@contextmanager
def _local_snapshot_source(path):
    """Stage immutable rclone transfer files locally; never open SQLite on the mount."""
    source = pathlib.Path(path).resolve(strict=True)
    if not _is_rclone_transfer(source):
        yield source
        return
    _reject_transfer_sidecars(source)
    with tempfile.TemporaryDirectory(prefix='picture-download-') as scratch:
        staged = pathlib.Path(scratch) / 'download.db'
        # Byte transport is safe only for completed standalone transfer files,
        # not active databases. Reject WAL headers before SQLite opens the copy.
        before = source.stat()
        shutil.copyfile(source, staged)
        after = source.stat()
        _reject_transfer_sidecars(source)
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or staged.stat().st_size != before.st_size:
            raise OSError(f'Transfer changed during download: {source}')
        with staged.open('rb') as stream:
            header = stream.read(100)
        if len(header) != 100 or header[:16] != b'SQLite format 3\x00' or header[18:20] != b'\x01\x01':
            raise sqlite3.DatabaseError(f'Not a standalone DELETE transfer: {source}')
        with closing(sqlite3.connect(staged.as_uri() + '?mode=ro', uri=True)) as conn:
            _verify_integrity(conn)
        yield staged


@contextmanager
def _import_publication_lock(path):
    """Serialize cooperating publishers/consumers on this host, not on Dropbox."""
    directory = pathlib.Path.home() / '.local/state/picture-frame/import-locks'
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = hashlib.sha256(os.fsencode(pathlib.Path(path).resolve())).hexdigest()
    with open(directory / (key + '.lock'), 'a+b') as lock:
        deadline = time.monotonic() + 2.0
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        yield


def _publish_transfer_snapshot(source, destination):
    """Upload a complete, closed database under a private name, then rename."""
    destination = pathlib.Path(destination)
    _reject_transfer_sidecars(destination)
    with tempfile.TemporaryDirectory(prefix='.picture-transfer-', dir=destination.parent) as scratch:
        staged = pathlib.Path(scratch) / 'snapshot.part'
        shutil.copyfile(source, staged)
        _reject_transfer_sidecars(destination)
        os.replace(staged, destination)


def _stage_import_database(source, target):
    """Use SQLite backup for existing metadata, including local WAL sources."""
    with _local_snapshot_source(source) as local, closing(sqlite3.connect(local.as_uri() + '?mode=ro', uri=True, timeout=0)) as original, closing(sqlite3.connect(target)) as staged:
        original.backup(staged, progress=_restore_busy, sleep=0)
        _normalize_transfer_snapshot(staged)


def _normalize_transfer_snapshot(connection):
    """Make a private backup destination a self-contained DELETE database."""
    mode = connection.execute("PRAGMA journal_mode=DELETE").fetchone()
    if mode is None or mode[0].lower() != "delete":
        raise sqlite3.DatabaseError("Unable to normalize transfer snapshot to DELETE journal mode")
    _verify_integrity(connection)


def _verify_integrity(connection):
    """Reject a database snapshot that fails SQLite integrity checking."""
    if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise sqlite3.DatabaseError("Database integrity check failed")


def _validate_catalog_snapshot(target):
    """Check the required catalog tables before publishing or restoring."""
    target.execute("SELECT id, path, timestamp, year, month, day, rotation, show, lastShownTS FROM pictures LIMIT 0")
    target.execute("SELECT id, name FROM grp_name LIMIT 0")
    target.execute("SELECT id, name FROM person LIMIT 0")
    target.execute("SELECT id, person_id, picture_id FROM people LIMIT 0")
    target.execute("SELECT id, group_id, person_id FROM groups LIMIT 0")


def _restore_busy(status, remaining, total):
    """Abort SQLite's online backup retry loop on contention."""
    if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        error = sqlite3.OperationalError("photo catalog restore is busy; retry the import later")
        error.sqlite_errorcode = status
        raise error


def restore_catalog(from_path, to_path):
    """Restore a validated snapshot in place; never replace an active catalog inode."""
    source_path = pathlib.Path(from_path).resolve(strict=True)
    destination = pathlib.Path(to_path).resolve(strict=True)
    if source_path.samefile(destination):
        raise ValueError("Cannot restore a catalog from itself")
    # The scanner takes this same lock before opening its catalog. Acquire it
    # before the local mutex, matching the scanner's lock order.
    with scanner_process_lock(destination) as available:
        if not available:
            _restore_busy(sqlite3.SQLITE_BUSY, 0, 0)
        token = display_handles_catalog_locks.set(True)
        try:
            with _catalog_access(), tempfile.TemporaryDirectory(prefix="picture-restore-") as scratch:
                snapshot = os.path.join(scratch, "snapshot.db")
                with _local_snapshot_source(source_path) as local, closing(sqlite3.connect(local.as_uri() + "?mode=ro", uri=True, timeout=0)) as source, closing(sqlite3.connect(snapshot)) as staged:
                    source.backup(staged, progress=_restore_busy, sleep=0)
                    _normalize_transfer_snapshot(staged)
                    _validate_catalog_snapshot(staged)
                    # mode=rw refuses to create a missing destination. SQLite
                    # handles destination locking and atomic rollback itself.
                    from pictureframe.sync_restore import restore_guard, restore_snapshot
                    if _is_rclone_transfer(destination):
                        raise ValueError("Restoration requires a local catalog")
                    with restore_guard(destination), closing(sqlite3.connect(destination.as_uri() + "?mode=rw", uri=True, timeout=0)) as target:
                        restore_snapshot(staged, target, progress=_restore_busy)
        finally:
            display_handles_catalog_locks.reset(token)


def copy(from_path, to_path):
    """Copy file from / to paths"""
    from pictureframe.sync_interlock import require_legacy
    with require_legacy():
        if logger:
            logger.info(f"copy({from_path},{to_path})")
        with _database_lock:
            try:
                with tempfile.TemporaryDirectory(prefix="picture-copy-", dir=None if _is_rclone_transfer(to_path) else os.path.dirname(os.path.abspath(to_path))) as scratch:
                    snapshot = os.path.join(scratch, "snapshot.db")
                    with _local_snapshot_source(from_path) as local, closing(sqlite3.connect(local.as_uri() + "?mode=ro", uri=True)) as source, closing(sqlite3.connect(snapshot)) as target:
                        source.backup(target)
                        _normalize_transfer_snapshot(target)
                        _validate_catalog_snapshot(target)
                    if _is_rclone_transfer(to_path):
                        _publish_transfer_snapshot(snapshot, to_path)
                    else:
                        os.replace(snapshot, to_path)
            except (OSError, sqlite3.Error) as exc:
                error = exc
            else:
                return
        log_exception(error, additional=f"unable to copy '{from_path}' to '{to_path}'")


def update_import_dbs(import_dir, file_tuple, row, *, keep_only=False):
    """Update import databases"""
    from pictureframe.sync_interlock import legacy_access
    with legacy_access() as allowed:
        if not allowed:
            return
        if logger:
            logger.info(f"update_import_dbs({import_dir},{file_tuple})")

        def thread_func():
            from pictureframe.sync_interlock import legacy_access
            with legacy_access() as allowed:
                if not allowed:
                    return
                catalog_suffix = "".join(file_tuple)
                for catalog in glob.glob(os.path.join(import_dir, "*" + glob.escape(catalog_suffix))):
                    if THREAD_QUIT:
                        break
                    name = os.path.basename(catalog)
                    if name.removesuffix(catalog_suffix).removesuffix(".") == HOSTNAME:
                        continue
                    stem, extension = os.path.splitext(catalog)
                    base, suffix = os.path.splitext(stem)
                    import_db = (base if suffix else stem) + ".import" + extension
                    if logger:
                        logger.info(f"update_import_dbs: {import_db}")
                    try:
                        with _database_lock, _import_publication_lock(import_db):
                            if THREAD_QUIT:
                                break
                            with tempfile.TemporaryDirectory(prefix="picture-import-") as scratch:
                                tmp_cp_db = os.path.join(scratch, "import.db")
                                if os.path.exists(import_db):
                                    _stage_import_database(import_db, tmp_cp_db)
                                with Connection(tmp_cp_db, import_db=False, copy=False) as conn:
                                    if keep_only:
                                        conn.execute("INSERT OR IGNORE INTO text_keeps(path) VALUES (?)", (row["path"],))
                                    else:
                                        conn.execute(
                                            (
                                                "insert or replace into pictures "
                                                "(path, timestamp, year, month, day, rotation, show, rotation_mirror) "
                                                "values (?, ?, ?, ?, ?, ?, ?, ?)"
                                            ),
                                            (
                                                row["path"],
                                                row["timestamp"],
                                                row["year"],
                                                row["month"],
                                                row["day"],
                                                row["rotation"],
                                                row["show"],
                                                row["rotation_mirror"] if "rotation_mirror" in row.keys() else None,
                                            ),
                                        )
                                with closing(sqlite3.connect(tmp_cp_db)) as completed:
                                    _normalize_transfer_snapshot(completed)
                                    _validate_catalog_snapshot(completed)
                                _publish_transfer_snapshot(tmp_cp_db, import_db)
                        time.sleep(0.01)
                    except Exception as e:
                        log_exception(e, additional=import_db, push_over=False)

        def tracked_worker():
            try:
                thread_func()
            finally:
                with _import_workers_lock:
                    _import_workers.discard(threading.current_thread())

        with _import_workers_lock:
            if THREAD_QUIT:
                return
            the_thread = threading.Thread(name="update_import_dbs", target=tracked_worker, args=())
            the_thread.daemon = True
            _import_workers.add(the_thread)
            try:
                the_thread.start()
            except BaseException:
                _import_workers.discard(the_thread)
                raise
        return the_thread


def join_import_workers(timeout=0.25):
    """Wait briefly for outstanding import updates without holding database locks."""
    deadline = time.monotonic() + timeout
    with _import_workers_lock:
        workers = tuple(_import_workers)
    stopped = True
    for worker in workers:
        if worker is not threading.current_thread():
            worker.join(max(0, deadline - time.monotonic()))
            stopped = not worker.is_alive() and stopped
    return stopped


def _run_locked(path, operation):
    """Run an operation with the shared connection, lock and error policy."""
    with _catalog_access():
        try:
            with _catalog_connection(path) as condb:
                return operation(condb)
        except Exception as e:
            log_exception(e)
            raise


def _fetch(path, query, params, method):
    """Run a read query under the database lock."""
    return _run_locked(path, lambda condb: getattr(condb, method)(query, params))


def fetchall(path, query, params=None):
    """Get all rows from database"""
    return _fetch(path, query, params, "fetchall")


def fetchone(path, query, params=None):
    """Get one row from database"""
    return _fetch(path, query, params, "fetchone")


def get_people(path):
    """Get people"""
    return fetchall(path, "select distinct name from person order by lower(name);")


def get_groups(path):
    """Get groups"""
    return fetchall(
        path,
        (
            "select grp_name.name, person.name "
            "from groups, grp_name, person "
            "where groups.group_id = grp_name.id "
            "and groups.person_id = person.id "
            "order by lower(grp_name.name), lower(person.name);"
        ),
    )


def assign_people(people_list):
    """Assign people"""
    # pylint: disable=global-statement
    global PEOPLE
    PEOPLE = tuple(people_list or ())
    logger.debug("people=%s", PEOPLE)


def _availability_query(path, query, params=(), *, availability=None):
    from pictureframe import local_availability
    if availability is None:
        availability = local_availability.read(path)
    return local_availability.filter_query(query, params, availability)


def _available_fetchall(path, query, params=()):
    return fetchall(path, *_availability_query(path, query, params))


def _available_fetchone(path, query, params=()):
    return fetchone(path, *_availability_query(path, query, params))


def _select_eligible_pictures(path, params, *, anniversary=False):
    """Select visible pictures eligible for display, oldest shown first."""
    return _available_fetchall(path, *photo_queries.eligible_pictures(
        params, PEOPLE, anniversary=anniversary, skip_text_only=SKIP_TEXT_ONLY))


def get_this_day(path, older, month, day):
    """Get picture info for this day"""
    return _select_eligible_pictures(
        path, (older, month, day), anniversary=True
    )


def get_older_than(path, older):
    """Get picture info older than"""
    return _select_eligible_pictures(path, (older,))


def choose_older_than(path, older, choose_offset):
    """Select one eligible row using a consistent count and ordered offset."""
    from pictureframe import local_availability
    availability = local_availability.read(path)
    with _database_lock, Connection(path) as conn:
        conn.conn.execute("BEGIN")
        count_sql, offset_sql, params = photo_queries.eligible_offset_queries(older, PEOPLE, skip_text_only=SKIP_TEXT_ONLY)
        count = conn.fetchone(*_availability_query(path, count_sql, params, availability=availability))[0]
        if not count:
            return None, ""
        offset, name = choose_offset(count)
        row = conn.fetchone(*_availability_query(path, offset_sql, params + (offset,), availability=availability))
        return row, name


def _update_picture(path, pict_id, query, *values):
    """Update a picture and return its refreshed row under the same lock."""
    def update(condb):
        condb.execute(query, (*values, pict_id))
        return condb.fetchone("select * from pictures where id = ?;", (pict_id,))

    return _run_locked(path, update)


def update_last_shown_ts(path, pict_id, last_shown_ts):
    """Update last shown picture info."""
    return _update_picture(path, pict_id, "update pictures set lastShownTS = ? where id = ?;", last_shown_ts)


def update_rotation(path, pict_id, rotation):
    """Update rotation picture info."""
    from pictureframe.sync_interlock import require_legacy
    with require_legacy():
        return _update_picture(path, pict_id, "update pictures set rotation = ? where id = ?;", rotation)


def metadata_sync_settings(section, hostname, path):
    """Resolve the optional application synchronization route."""
    from pictureframe.sync_edits import application_settings
    return application_settings(section, hostname, path)


def _sync_metadata_edit(path, pict_id, sync_settings, operation, *values):
    """No implicit legacy import, backup or remote SQLite on the edit path."""
    from pictureframe.sync_edits import edit_picture
    with _catalog_access():
        try:
            if _is_rclone_transfer(path):
                raise ValueError('Synchronization catalog must be local')
            uri = pathlib.Path(path).absolute().as_uri() + "?mode=rw"
            timeout = 0 if _gui_catalog_context() else 0.25
            with closing(sqlite3.connect(uri, uri=True, timeout=timeout,
                    detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES)) as conn:
                conn.row_factory = sqlite3.Row
                return edit_picture(conn, sync_settings, pict_id, operation, *values)
        except Exception as e:
            log_exception(e)
            raise


def update_manual_rotation(path, pict_id, rotation, mirrored, *, sync_settings=None):
    """Save a rotation relative to raw pixels, including an explicit zero."""
    if sync_settings is not None:
        return _sync_metadata_edit(path, pict_id, sync_settings, "manual_rotation", rotation, mirrored)
    from pictureframe.sync_interlock import require_legacy
    with require_legacy():
        return _update_picture(
            path, pict_id, "update pictures set rotation = ?, rotation_mirror = ? where id = ?;",
            rotation, int(mirrored),
        )


def update_show(path, pict_id, show, *, sync_settings=None):
    """Update show picture info."""
    if sync_settings is not None:
        return _sync_metadata_edit(path, pict_id, sync_settings, "show", show)
    from pictureframe.sync_interlock import require_legacy
    with require_legacy():
        return _update_picture(path, pict_id, "update pictures set show = ? where id = ?;", show)


def keep_text_photo(path, pict_id, *, sync_settings=None):
    """Save a Keep decision only for a photo currently in the OCR review queue."""
    if sync_settings is not None:
        return _sync_metadata_edit(path, pict_id, sync_settings, "keep_text")
    from pictureframe.sync_interlock import require_legacy
    with require_legacy():
        def keep(conn):
            row = conn.fetchone(
                "SELECT path FROM pictures WHERE id=? AND show=1 AND " + photo_queries.TEXT_SKIPPED, (pict_id,)
            )
            if row is not None:
                conn.execute("INSERT OR IGNORE INTO text_keeps(path) VALUES (?)", (row["path"],))
            return row
        return _run_locked(path, keep)


def remove_missing_picture(path, picture_path):
    """Compatibility entry point: local absence never authorizes deletion.

    Reviewed cleanup is handled separately with fresh server evidence.
    Do not open the catalog from this display-time path.
    """
    if logger:
        logger.debug("Retaining missing photograph metadata: %s", picture_path)
    return False


def get_shown_index(path, row, unavailable=()):
    """Get index of picture being shown"""
    index = _available_fetchone(path, *photo_queries.shown_index(row, unavailable, IN_REVIEW, PEOPLE))[0]
    return max(1, index)


def get_num_new_past_days(path, days):
    """Get num new pictures in the past days"""
    now = datetime.datetime.now()
    days_ago = now - datetime.timedelta(days=days)
    date_format = "%Y-%m-%d %H:%M:%S"
    query = (
        "SELECT count(timestamp) "
        "FROM pictures "
        "WHERE timestamp >= ? "
        "AND timestamp < ?"
    )
    num_row = _available_fetchone(path, query, (days_ago.strftime(date_format), now.strftime(date_format)))
    return num_row[0] if num_row else 0


def get_num_displayed(path, unavailable=()):
    """Get number displayed"""
    return _available_fetchone(path, *photo_queries.num_displayed(unavailable, IN_REVIEW, PEOPLE))[0]


def prior(path, row):
    """Get previous picture info."""
    if IN_REVIEW:
        return _available_fetchone(path, *photo_queries.prior(row, IN_REVIEW, PEOPLE))
    new_row = _available_fetchone(path, *photo_queries.prior(row, False, PEOPLE))
    if new_row is None:
        return None
    return new_row if get_shown_index(path, new_row) <= 99 else row


# pylint: disable=redefined-builtin
def next(path, row):
    """Get next picture info."""
    return _available_fetchone(path, *photo_queries.next_picture(row, IN_REVIEW, PEOPLE))


def home(path, _row):
    """Get first picture info."""
    return _available_fetchone(path, *photo_queries.home(IN_REVIEW, PEOPLE))


def end(path, _row):
    """Get last picture info."""
    if IN_REVIEW:
        return _available_fetchone(path, *photo_queries.end(IN_REVIEW, PEOPLE))
    rows = _available_fetchall(path, *photo_queries.end(False, PEOPLE))
    return rows[-1] if rows else None


def get_by_id(path, pict_id):
    """Get picture info by id"""
    return fetchone(path, """ select * from pictures where id = ?;""", (pict_id,))


# pylint: disable=global-statement,too-many-locals,too-many-statements,too-many-branches
def dump(xmp):
    for key, entries in xmp.items():
        for index, entry in enumerate(entries):
            if index == 0:
                logger.debug(f" key={key}")
            logger.debug(f"  '{entry[0]}'='{entry[1]}'")


def get_time_info(xmp, filename):
    """Interpret metadata with the current database exception reporter."""
    return photo_metadata.get_time_info(xmp, filename, log_exception)


def _resolve_legacy_scan_path(condb, path):
    """Retain both identities until a relocation is proven by content evidence.

    Keep this hook for existing recovery adapters. A year/month pathname
    resemblance cannot authorize either a rename or deletion.
    """
    return path


def _sync_scan_people(condb, rowid, names):
    """Reconcile nonempty tags inside the scanner's existing transaction."""
    if not names:
        return
    conn = condb.conn
    with closing(conn.execute(
        "select name,people.id from people,person "
        "where person.id = person_id and picture_id = ?", (rowid,)
    )) as cursor:
        existing = {row[0]: row[1] for row in cursor.fetchall()}
    wanted = set(names)
    for name, association in existing.items():
        if name not in wanted:
            with closing(conn.execute("delete from people where id = ?", (association,))):
                pass
    for name in names:
        if name not in existing:
            with closing(conn.execute("insert or ignore into person (name) values (?)", (name,))):
                pass
            with closing(conn.execute(
                "insert or ignore into people (person_id, picture_id) "
                "select id, ? from person where name = ?", (rowid, name)
            )):
                pass


def _store_scanned_picture(condb, path, time_info, names, old_json, *, write_pause=0.008):
    """Skip unchanged photos; commit a changed photo and its tags atomically."""
    conn = condb.conn
    if conn.in_transaction:
        raise RuntimeError("Scanner requires an idle database connection")
    year, month, day, timestamp = time_info
    # Resolve only the actual scanned path; never guess a relocation.
    path = _resolve_legacy_scan_path(condb, path)
    names = tuple(dict.fromkeys(names))
    wanted = set(names)
    if names:
        rows = condb.fetchall(
            "select p.id, person.name from pictures p "
            "left join people on people.picture_id=p.id "
            "left join person on person.id=people.person_id where p.path=?", (path,)
        )
        if rows and {row[1] for row in rows if row[1] is not None} == wanted:
            return
    elif condb.fetchone("select id from pictures where path=?", (path,)) is not None:
        return

    show = (
        "Backcountry2013" not in names
        and "Basement 2018" not in names
        and path not in old_json["doNotShow"]
    )
    rotation = old_json["rotate"].get(path, 0)
    # Limit each SQLite busy wait, and retry the whole transaction only after
    # rollback. File I/O, EXIF extraction and logging stay outside this scope.
    attempts = 40 if condb.scanner_reads.get() else 8
    with condb._read_busy_timeout(250):
        attempt = 0
        while True:
            # total_changes includes rolled-back writes, so sample each attempt separately.
            before_changes = conn.total_changes
            try:
                with conn:
                    with closing(conn.execute("BEGIN IMMEDIATE")):
                        pass
                    with closing(conn.execute("select id from pictures where path=?", (path,))) as cursor:
                        row = cursor.fetchone()
                    if row is None:
                        if (HOSTNAME.split('.')[0] == 'clevo'
                                and photo_scanner.camera_catalog(HOSTNAME, condb.path)
                                and not photo_scanner.camera_insert_allowed(conn, path)):
                            logger.debug("Deferred new Camera Uploads catalog identity: %s", path)
                            return
                        with closing(conn.execute(
                            "insert or ignore into pictures "
                            "(path, timestamp, year, month, day, rotation, show) "
                            "values (?, ?, ?, ?, ?, ?, ?)",
                            (path, timestamp, year, month, day, rotation, show),
                        )):
                            pass
                        with closing(conn.execute("select id from pictures where path=?", (path,))) as cursor:
                            row = cursor.fetchone()
                        if row is None:
                            raise sqlite3.IntegrityError("Scanned picture was not stored")
                    _sync_scan_people(condb, row[0], names)
                changed = conn.total_changes != before_changes
                break
            except Exception as error:
                # A failed rollback must not trigger further work on this connection.
                if conn.in_transaction:
                    raise
                if not _is_retryable_lock_error(error) or attempt + 1 == attempts:
                    log_exception(error)
                    raise
                time.sleep(0.05)
                attempt += 1
    # Give readers and other writers a scheduling opportunity only after a
    # successful changing commit, with the original busy timeout restored.
    if changed and write_pause:
        time.sleep(write_pause)
    logger.debug((row[0], path, timestamp, year, month, day, rotation, show))


def _scan_files(local_dir, scan_regexp, old_json, scan_connection, name_rules):
    num_files_processed = 0
    for filename in find_files(local_dir, "*"):
        if (
            re.match(r"^\./\..*$", filename)
            or re.match(r"^\./.*#$", filename)
            or not scan_regexp.match(filename)
        ):
            continue

        xmp = file_to_dict(filename)
        logger.debug(filename)

        names = _scan_person_names(xmp, name_rules)

        filename = re.sub("12:00:00:00", "12:00:00", filename)
        (year, month, day, timestamp) = get_time_info(xmp, filename)
        if (year, month, day, timestamp) == (None, None, None, None):
            dump(xmp)
            continue

        num_files_processed += 1
        if num_files_processed % 1000 == 0:
            logger.info(f"Processed #{num_files_processed} files")
        path = filename.replace(local_dir, "")
        with scan_connection() as condb:
            _store_scanned_picture(condb, path, (year, month, day, timestamp), names, old_json)

    return num_files_processed


def _finish_scan(local_dir, scan_connection):
    if not local_dir or not os.path.isdir(local_dir):
        raise OSError(f"Photo directory unavailable: {local_dir}")
    with scan_connection() as condb:
        max_timestamp = condb.fetchone("select max(timestamp) from pictures;")[0]
        logger.info(f"Max File Timestamp {max_timestamp}")
        condb.execute("""insert or ignore into grp_name (name) values ("Family")""")
        condb.execute(
            "insert or ignore into groups (group_id,person_id) "
            "select grp_name.id, person.id "
            "from grp_name, person "
            'where grp_name.name = "Family" and '
            'person.name in ( "Alyssa", "David", "Diep", "Lucky" );'
        )

        # Preserve excluded-format metadata as well. Availability filtering
        # keeps these rows out of display selection without deleting them.
        paths = condb.fetchall("select distinct path from pictures;")

    logger.info("Checking local photograph availability without removing catalog entries")
    with scan_connection() as condb:
        number_pictures = condb.fetchone("select count(*) from pictures;")[0]
        logger.info(f"Starting #{number_pictures} pictures")

    retained = 0
    for p in paths:
        try:
            os.stat(os.path.join(local_dir, p[0]))
        except FileNotFoundError as exc:
            if not os.path.isdir(local_dir):
                raise OSError(f"Photo directory unavailable: {local_dir}") from exc
            retained += 1
    if retained:
        logger.info("Retained %s unavailable catalog rows for reviewed cleanup", retained)

    with scan_connection() as condb:
        number_pictures = condb.fetchone("select count(*) from pictures;")[0]
        logger.info(f"Ending #{number_pictures} pictures (after)")
        max_timestamp = condb.fetchone("select max(timestamp) from pictures;")[0]
        logger.info(f"Ending Max Picture Timestamp {max_timestamp}")
        changed = _refresh_photo_dimensions(local_dir, condb)
        logger.info("Refreshed dimensions for %s photos", changed)



def _dimension_file_stamp(filename):
    stat = os.stat(filename)
    return f"{stat.st_mtime_ns}:{stat.st_ctime_ns}:{stat.st_size}"


def _dimension_update(local_dir, row):
    filename = os.path.join(local_dir, row["path"])
    previous = row["dimensions_file_stamp"]
    try:
        stamp = _dimension_file_stamp(filename)
        if stamp == previous and row["width"] and row["height"]:
            return None
        dimensions = read_photo_dimensions(filename)
        if _dimension_file_stamp(filename) != stamp:
            return None  # Replaced while reading. Retry on the next scan.
    except OSError:
        return None

    if dimensions is None:
        if row["width"] is None and row["height"] is None:
            return None
        # A replaced or damaged file should fall back to a header check.
        dimensions, stamp = (None, None), None
    return (*dimensions, stamp, row["id"], row["path"], previous)


def _refresh_photo_dimensions(local_dir, condb, batch_size=128):
    """Backfill and refresh headers in batches as part of the periodic scan."""
    updated = 0
    cursor = condb.fetchone("SELECT min(id) FROM pictures")[0]
    while cursor is not None:
        rows = condb.fetchall(
            "SELECT id, path, width, height, dimensions_file_stamp FROM pictures "
            "WHERE id >= ? ORDER BY id LIMIT ?", (cursor, batch_size),
        )
        if not rows:
            break
        updates = [update for row in rows if (update := _dimension_update(local_dir, row)) is not None]
        if updates:
            condb.commit(
                "UPDATE pictures SET width=?, height=?, dimensions_file_stamp=? "
                "WHERE id=? AND path=? AND dimensions_file_stamp IS ?",
                updates, many=True,
            )
            updated += len(updates)
        if len(rows) < batch_size or rows[-1]["id"] == 2**63 - 1:
            break
        cursor = rows[-1]["id"] + 1
    return updated


def flag_text_only_batch(frame_db, local_dir, limit=48, language="eng", *, paths=(), executable="tesseract"):
    """Update only the local catalog, without imports or backup publishing."""
    from pictureframe.text_review import flag_catalog_rows

    with Connection(frame_db, copy=False, import_db=False) as connection:
        return flag_catalog_rows(connection, local_dir, limit, language, _dimension_file_stamp,
                                 paths=paths, executable=executable)


def scan_photo_faces(frame_db, local_dir, model, limit=96):
    """Detect faces in a bounded set of catalog photos without publishing imports."""
    from pictureframe.face_scan import scan_face_batch

    model = pathlib.Path(__file__).resolve().parent / pathlib.Path(model).expanduser()
    with Connection(frame_db, copy=False, import_db=False) as connection:
        return scan_face_batch(connection, local_dir, model, limit, _dimension_file_stamp)


@contextmanager
def scanner_process_lock(path):
    """Keep one scanner per canonical catalog path on this host."""
    lock_path = str(pathlib.Path(path).resolve()) + ".scan.lock"
    # Leave the inode in place: unlinking a held lock permits a second owner.
    with open(lock_path, "a+b") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def main():
    """Main for picture frame"""

    if file_to_dict is None:
        print("Picture scanning unavailable: install Python XMP Toolkit and libexempi.", file=sys.stderr)
        return 1

    try:
        config = load_config(sys.argv[0], HOSTNAME, DATABASE_REQUIRED)
        name_rules = _person_name_rules(config[HOSTNAME])
    except ConfigurationError as exc:
        sys.exit(str(exc))

    settings = config[HOSTNAME]
    Connection.configure_journal(settings, settings["FRAME_DB"])
    with scanner_process_lock(settings["FRAME_DB"]) as acquired:
        if not acquired:
            print(f"Skipping picture scan: another scanner holds {settings['FRAME_DB']}", file=sys.stderr)
            return 0
        token = Connection.scanner_reads.set(True)
        try:
            return _scan_catalog(settings, name_rules)
        finally:
            Connection.scanner_reads.reset(token)


def _scanner_connections(frame_db):
    """Reuse the lazy local connection when legacy publication is fenced off."""
    def legacy_enabled(directory):
        if not directory:
            return False
        from pictureframe.sync_interlock import legacy_access
        with legacy_access() as allowed:
            return allowed

    directory = IMPORT_DIR
    imports_enabled = legacy_enabled(directory)

    def policy():
        nonlocal directory, imports_enabled
        if IMPORT_DIR != directory:
            directory = IMPORT_DIR
            imports_enabled = legacy_enabled(directory)
        return imports_enabled

    def connect():
        if imports_enabled:
            return Connection(frame_db)
        return Connection(frame_db, copy=False, import_db=False)

    return photo_scanner.scan_connections(connect, policy)


def _publish_scan_availability(local_dir, scan_connection):
    from pictureframe import local_availability
    with scan_connection() as condb:
        if _is_rclone_transfer(condb.path):
            if condb.has_sync_history():
                raise ValueError("Availability requires a local catalog")
            return
        if condb.conn.in_transaction:
            raise RuntimeError("Availability observation requires an idle catalog")
        rows = condb.fetchall("SELECT path,width,height,dimensions_file_stamp FROM pictures")
        catalog = condb.path
    snapshot = local_availability.collect(catalog, local_dir, rows, read_photo_dimensions)
    local_availability.publish(catalog, snapshot)
    logger.info("Local availability: %s of %s catalog photos unavailable",
                len(snapshot["unavailable"]), len(rows))


def _scan_catalog(settings, name_rules):
    """Run the scheduled scan while its process lock is held."""
    global logger
    global IMPORT_DIR
    also_stdout = settings["ALSO_STDOUT"]
    db_log_file = settings["DB_LOG_FILE"]
    db_load_old_json = settings["DB_LOAD_OLD_JSON"]
    debug = settings["DEBUG"]
    exclude_file = settings["EXCLUDE_FILE"]
    frame_db = settings["FRAME_DB"]
    frame_file = settings["FRAME_FILE"]
    IMPORT_DIR = settings["IMPORT_DIR"]
    local_dir = settings["LOCAL_DIR"]
    startend = settings["STARTEND"]
    scan_exts = settings["SCAN_EXTS"]
    trace = settings["TRACE"]
    if db_log_file and not os.path.exists(os.path.dirname(db_log_file)):
        db_log_file = fallback_log_path("picturesDB.log")

    scan_regexp = photo_scanner.compile_scan_pattern(scan_exts)
    print(f"See {db_log_file}")

    logger = UnbufferedLogger(db_log_file, debug, trace, also_stdout, startend)
    logger.info(
        "================================================================================"
    )
    logger.info("ALSO_STDOUT      = %s", also_stdout)
    logger.info("DB_LOG_FILE      = %s", db_log_file)
    logger.info("DB_LOAD_OLD_JSON = %s", db_load_old_json)
    logger.info("DEBUG            = %s", debug)
    logger.info("EXCLUDE_FILE     = %s", exclude_file)
    logger.info("FRAME_DB         = %s", frame_db)
    logger.info("FRAME_FILE       = %s", frame_file)
    logger.info("IMPORT_DIR       = %s", IMPORT_DIR)
    logger.info("LOCAL_DIR        = %s", local_dir)
    logger.info("SCAN_EXTS        = %s", scan_exts)
    logger.info("STARTEND         = %s", startend)
    logger.info("TRACE            = %s", trace)

    def quit_cleanly(signum=1, _frame=None):
        # pylint: disable=global-statement
        global THREAD_QUIT
        THREAD_QUIT = True
        sys.exit(signum)

    signal.signal(signal.SIGTERM, quit_cleanly)
    signal.signal(signal.SIGINT, quit_cleanly)
    signal.signal(signal.SIGQUIT, quit_cleanly)

    ret_val = 0
    operation = "load legacy settings"
    started = time.monotonic()
    with _scanner_connections(frame_db) as scan_connection:
        try:
            old_json = photo_scanner.load_legacy_settings(db_load_old_json, frame_file, exclude_file)

            operation = "scan photographs"
            started = time.monotonic()
            num_files_processed = _scan_files(local_dir, scan_regexp, old_json, scan_connection, name_rules)

            logger.info(f"Total Files Processed #{num_files_processed}")

            operation = "finish catalog"
            started = time.monotonic()
            _finish_scan(local_dir, scan_connection)
            operation = "publish availability"
            started = time.monotonic()
            _publish_scan_availability(local_dir, scan_connection)
            operation = "flag text-only photographs"
            started = time.monotonic()
            if settings.get("FLAG_TEXT_ONLY", False):
                try:
                    counts = flag_text_only_batch(frame_db, local_dir, int(settings.get("TEXT_SCAN_LIMIT", 48)),
                                                  settings.get("TEXT_SCAN_LANGUAGE", "eng"),
                                                  executable=settings.get("TEXT_OCR_EXECUTABLE", "tesseract"))
                    logger.info("Text-only scan results: %s", counts)
                except OSError as exc:
                    logger.warning("Text-only scan unavailable: %s", exc)

            operation = "scan faces"
            started = time.monotonic()
            if model := settings.get("FACE_SCAN_MODEL"):
                try:
                    counts = scan_photo_faces(frame_db, local_dir, model,
                                             int(settings.get("FACE_SCAN_LIMIT", 96)))
                    logger.info("Face scan results: %s", dict(counts))
                except (OSError, ValueError) as exc:
                    logger.warning("Face scan unavailable: %s", exc)

        except sqlite3.OperationalError as exc:
            if not is_catalog_locked(exc):
                raise
            logger.error("Scan incomplete: database contention during %s (stage elapsed %.3fs): %s",
                         operation, time.monotonic() - started, exc)
            ret_val = 1
        except OSError as exc:
            logger.error(f"Scan incomplete: {exc}")
            ret_val = 1
        except KeyboardInterrupt:
            ret_val = 1

    logger.info(f"Done({ret_val})")

    return ret_val


def review_text_main(argv):
    """Read the configured catalog and print a JSON report without running a scan."""
    from pictureframe.text_review import review_catalog

    parser = argparse.ArgumentParser(description="Review likely text-only photos without changing the catalog.")
    parser.add_argument("--review-text", action="store_true", required=True)
    parser.add_argument("--limit", type=int, default=72, help="maximum number of photos to inspect")
    parser.add_argument("--language", default="eng", help="installed Tesseract language code")
    parser.add_argument("--catalog", help="override the configured catalog path")
    parser.add_argument("--photo-root", help="override the configured photo directory")
    args = parser.parse_args(argv)
    if args.limit < 1:
        parser.error("--limit must be positive")
    if bool(args.catalog) != bool(args.photo_root):
        parser.error("--catalog and --photo-root must be supplied together")
    try:
        if args.catalog:
            catalog, photo_root = args.catalog, args.photo_root
        else:
            settings = load_config(sys.argv[0], HOSTNAME, DATABASE_REQUIRED)[HOSTNAME]
            catalog, photo_root = settings["FRAME_DB"], settings["LOCAL_DIR"]
        json.dump(review_catalog(catalog, photo_root, args.limit, args.language), sys.stdout, indent=2)
        print()
        return 0
    except (ConfigurationError, OSError, sqlite3.Error) as exc:
        print(f"Text review could not run: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(review_text_main(sys.argv[1:]) if "--review-text" in sys.argv[1:] else main())
