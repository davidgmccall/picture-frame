#! /usr/bin/env python3

"""Pictures Info Database"""

# pylint: disable=consider-using-f-string,invalid-name,too-many-lines

import argparse
import datetime
import glob
import json
import os
import pathlib
import re
import shutil
import signal
import socket
import sqlite3
import sys
import threading
import tempfile
from contextlib import closing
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

from pictureframe.configuration import ConfigurationError, DATABASE_REQUIRED, load_config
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


_exception_reporter = ExceptionReporter()
display_handles_catalog_locks = ContextVar("display_handles_catalog_locks", default=False)


def is_catalog_locked(error):
    """Recognize SQLite busy and lock results, including extended result codes."""
    code = getattr(error, "sqlite_errorcode", 0)
    return isinstance(error, sqlite3.OperationalError) and code & 0xff in (
        sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED,
    )


def check_catalog_readable(path):
    """Check whether a catalog read can proceed without adding a busy wait."""
    uri = pathlib.Path(path).absolute().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=0)) as connection:
        connection.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()


def log_exception(e, additional=None, push_over=True):
    """Log an exception and optionally send a notification."""
    if display_handles_catalog_locks.get() and is_catalog_locked(e):
        return
    _exception_reporter.report(e, logger=logger, hostname=HOSTNAME,
                               filename=__file__, additional=additional,
                               notify=push_over, app_token=os.environ.get("PUSHOVER_DB_APP_TOKEN") or None)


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
        if IMPORT_DIR and HOSTNAME:
            destination = os.path.join(IMPORT_DIR, HOSTNAME + os.path.basename(self.path))
            with _database_lock, tempfile.TemporaryDirectory(prefix="picture-backup-", dir=IMPORT_DIR) as scratch:
                backup_path = os.path.join(scratch, "backup.db")
                with closing(sqlite3.connect(backup_path)) as bk:
                    self.conn.backup(bk)
                    _verify_integrity(bk)
                shutil.move(backup_path, destination)

    def close(self):
        """Close database"""
        try:
            self.conn.close()
        # pylint: disable=broad-exception-caught
        except Exception as e:
            log_exception(e)
            raise

    def select(self, query, params=None):
        """Select query"""
        try:
            cursor = self.conn.cursor()
            wrapper = CursorWrapper(cursor)
            try:
                wrapper.execute(query, params)
            except BaseException:
                cursor.close()
                raise
            return wrapper
        # pylint: disable=broad-exception-caught
        except Exception as e:
            log_exception(e)
            raise

    def fetchall(self, query, params=None):
        """Fetch all rows"""
        with self.select(query, params) as cursor:
            return cursor.fetchall()

    def fetchone(self, query, params=None):
        """Fetch one row"""
        with self.select(query, params) as cursor:
            return cursor.fetchone()

    def execute(self, query, params=None):
        """Execute query"""
        self.commit(query, params)

    def commit(self, query=None, params=None, tries=60, *, many=False, statements=None):
        """Commit one statement or an atomic batch; retry only lock contention."""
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


def merge_db(conn_db, import_db_filename, remove=True):
    """Merge import database"""
    if os.path.isfile(import_db_filename):
        if logger:
            logger.info(f"merge_db({conn_db.path},{import_db_filename})")
        with _database_lock:
            with Connection(import_db_filename, import_db=False, copy=False) as imcon:
                rows = [tuple(row[key] for key in (
                    "path", "timestamp", "year", "month", "day", "rotation", "show",
                    "rotation_mirror")) for row in imcon.fetchall("select * from pictures")]
                rows = [(_local_import_path(conn_db, path), *fields) for path, *fields in rows]
                conn_db.commit(
                    """insert into pictures (path, timestamp, year, month, day, rotation, show, rotation_mirror)
                    values (?,?,?,?,?,?,?,?) on conflict (path)
                    do update set rotation=excluded.rotation, show=excluded.show,
                        rotation_mirror=CASE
                            WHEN excluded.rotation_mirror IS NULL AND excluded.rotation = pictures.rotation
                            THEN pictures.rotation_mirror ELSE excluded.rotation_mirror END""", rows, many=True)
                conn_db.commit(
                    "INSERT OR IGNORE INTO text_keeps(path) VALUES (?)",
                    [(_local_import_path(conn_db, row["path"]),) for row in imcon.fetchall("SELECT path FROM text_keeps")],
                    many=True,
                )
            conn_db.backup()
            if remove:
                os.remove(import_db_filename)


def _verify_integrity(connection):
    """Reject a database snapshot that fails SQLite integrity checking."""
    if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise sqlite3.DatabaseError("Database integrity check failed")


def copy(from_path, to_path):
    """Copy file from / to paths"""
    if logger:
        logger.info(f"copy({from_path},{to_path})")
    with _database_lock:
        try:
            with tempfile.TemporaryDirectory(prefix="picture-copy-", dir=os.path.dirname(os.path.abspath(to_path))) as scratch:
                snapshot = os.path.join(scratch, "snapshot.db")
                uri = pathlib.Path(from_path).resolve().as_uri() + "?mode=ro"
                with closing(sqlite3.connect(uri, uri=True)) as source, closing(sqlite3.connect(snapshot)) as target:
                    source.backup(target)
                    _verify_integrity(target)
                    target.execute("SELECT id, path, timestamp, year, month, day, rotation, show, lastShownTS FROM pictures LIMIT 0")
                    target.execute("SELECT id, name FROM grp_name LIMIT 0")
                    target.execute("SELECT id, name FROM person LIMIT 0")
                    target.execute("SELECT id, person_id, picture_id FROM people LIMIT 0")
                    target.execute("SELECT id, group_id, person_id FROM groups LIMIT 0")
                os.replace(snapshot, to_path)
        except (OSError, sqlite3.Error) as exc:
            error = exc
        else:
            return
    log_exception(error, additional=f"unable to copy '{from_path}' to '{to_path}'")


def update_import_dbs(import_dir, file_tuple, row, *, keep_only=False):
    """Update import databases"""
    if logger:
        logger.info(f"update_import_dbs({import_dir},{file_tuple})")

    def thread_func():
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
                with _database_lock:
                    if THREAD_QUIT:
                        break
                    with tempfile.TemporaryDirectory(prefix="picture-import-") as scratch:
                        tmp_cp_db = os.path.join(scratch, "import.db")
                        if os.path.exists(import_db):
                            shutil.copyfile(import_db, tmp_cp_db)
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
                        shutil.move(tmp_cp_db, import_db)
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
    with _database_lock:
        try:
            with Connection(path) as condb:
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


def _select_eligible_pictures(path, params, *, anniversary=False):
    """Select visible pictures eligible for display, oldest shown first."""
    return fetchall(path, *photo_queries.eligible_pictures(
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
    with _database_lock, Connection(path) as conn:
        conn.conn.execute("BEGIN")
        count_sql, offset_sql, params = photo_queries.eligible_offset_queries(older, PEOPLE, skip_text_only=SKIP_TEXT_ONLY)
        count = conn.fetchone(count_sql, params)[0]
        if not count:
            return None, ""
        offset, name = choose_offset(count)
        row = conn.fetchone(offset_sql, params + (offset,))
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
    return _update_picture(path, pict_id, "update pictures set rotation = ? where id = ?;", rotation)


def update_manual_rotation(path, pict_id, rotation, mirrored):
    """Save a rotation relative to raw pixels, including an explicit zero."""
    return _update_picture(
        path, pict_id, "update pictures set rotation = ?, rotation_mirror = ? where id = ?;",
        rotation, int(mirrored),
    )


def update_show(path, pict_id, show):
    """Update show picture info."""
    return _update_picture(path, pict_id, "update pictures set show = ? where id = ?;", show)


def keep_text_photo(path, pict_id):
    """Save a Keep decision only for a photo currently in the OCR review queue."""
    def keep(conn):
        row = conn.fetchone(
            "SELECT path FROM pictures WHERE id=? AND show=1 AND " + photo_queries.TEXT_SKIPPED, (pict_id,)
        )
        if row is not None:
            conn.execute("INSERT OR IGNORE INTO text_keeps(path) VALUES (?)", (row["path"],))
        return row
    return _run_locked(path, keep)


def remove_missing_picture(path, picture_path):
    """Remove picture records and their people associations atomically."""
    with _database_lock, Connection(path) as condb:
        condb.commit(statements=(
            ("delete from people where picture_id in (select id from pictures where path = ?)", (picture_path,)),
            ("delete from pictures where path = ?", (picture_path,)),
        ))


def get_shown_index(path, row, unavailable=()):
    """Get index of picture being shown"""
    index = fetchone(path, *photo_queries.shown_index(row, unavailable, IN_REVIEW, PEOPLE))[0]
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
    num_row = fetchone(path, query, (days_ago.strftime(date_format), now.strftime(date_format)))
    return num_row[0] if num_row else 0


def get_num_displayed(path, unavailable=()):
    """Get number displayed"""
    return fetchone(path, *photo_queries.num_displayed(unavailable, IN_REVIEW, PEOPLE))[0]


def prior(path, row):
    """Get previous picture info."""
    if IN_REVIEW:
        return fetchone(path, *photo_queries.prior(row, IN_REVIEW, PEOPLE))
    new_row = fetchone(path, *photo_queries.prior(row, False, PEOPLE))
    if new_row is None:
        return None
    return new_row if get_shown_index(path, new_row) <= 99 else row


# pylint: disable=redefined-builtin
def next(path, row):
    """Get next picture info."""
    return fetchone(path, *photo_queries.next_picture(row, IN_REVIEW, PEOPLE))


def home(path, _row):
    """Get first picture info."""
    return fetchone(path, *photo_queries.home(IN_REVIEW, PEOPLE))


def end(path, _row):
    """Get last picture info."""
    if IN_REVIEW:
        return fetchone(path, *photo_queries.end(IN_REVIEW, PEOPLE))
    rows = fetchall(path, *photo_queries.end(False, PEOPLE))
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
    """Preserve the legacy path on a failed rename, or remove its stale row."""
    old_path = re.sub(r"[0-9]{4}/[0-9]{4}-[0-9]{2}/", r"", path)
    # update to new path
    if old_path != path:
        rowid = condb.fetchone(
            "select id from pictures where path = ?", (old_path,)
        )
        if rowid is not None:
            if os.path.exists(old_path):
                logger.info(f"Updating path from {old_path} to {path}")
                try:
                    condb.execute(
                        "update pictures set path=? where path = ?",
                        (
                            path,
                            old_path,
                        ),
                    )
                # pylint: disable=broad-exception-caught
                except Exception as e:
                    log_exception(
                        e,
                        f"Unable to update path from {old_path} to {path}",
                    )
                    path = old_path
            else:
                condb.execute(
                    "delete from pictures where id = ?", (rowid[0],)
                )

    return path


def _sync_scan_people(condb, rowid, names):
    """Reconcile tagged people; an empty subject list leaves existing tags intact."""
    if names:
        for row in condb.fetchall(
            (
                "select name,people.id "
                "from people,person "
                "where person.id = person_id and picture_id = ?"
            ),
            (rowid,),
        ):
            if row[0] not in names:
                logger.debug("-db %s", row[0])
                condb.execute("delete from people where id = ?", (row[1],))
            else:
                logger.debug("=nm %s", row[0])
                names.remove(row[0])

        for name in names:
            logger.debug("+++ %s", name)
            condb.execute(
                """insert or ignore into person (name)
                values (?)""",
                (name,),
            )
            condb.execute(
                """insert or ignore into people (person_id, picture_id)
                select id, ? from person where name = ?""",
                (rowid, name),
            )


def _store_scanned_picture(condb, path, time_info, names, old_json):
    """Store a scanned photo and reconcile its people using the open connection."""
    year, month, day, timestamp = time_info
    path = _resolve_legacy_scan_path(condb, path)
    show = (
        "Backcountry2013" not in names
        and "Basement 2018" not in names
        and path not in old_json["doNotShow"]
    )
    rotation = old_json["rotate"].get(path, 0)
    condb.execute(
        (
            "insert or ignore into pictures "
            "(path, timestamp, year, month, day, rotation, show) "
            "values (?, ?, ?, ?, ?, ?, ?)"
        ),
        (path, timestamp, year, month, day, rotation, show),
    )
    rowid = condb.fetchone(
        "select id from pictures where path = ?", (path,)
    )[0]
    logger.debug((rowid, path, timestamp, year, month, day, rotation, show))
    _sync_scan_people(condb, rowid, names)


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

        condb.execute(
            """DELETE from pictures where path like "%gif" or path like "%.log%" """
        )
        paths = condb.fetchall("select distinct path from pictures;")

    logger.info("Removing database entries that do not exist on the file system")
    with scan_connection() as condb:
        number_pictures = condb.fetchone("select count(*) from pictures;")[0]
        logger.info(f"Starting #{number_pictures} pictures")

    for p in paths:
        try:
            os.stat(os.path.join(local_dir, p[0]))
        except FileNotFoundError as exc:
            if not os.path.isdir(local_dir):
                raise OSError(f"Photo directory unavailable: {local_dir}") from exc
            logger.debug("--- %s", p[0])
            with scan_connection() as condb:
                condb.commit(statements=(
                    ("delete from people where picture_id in "
                     "(select id from pictures where path = ?)", p),
                    ("delete from pictures where path = ?", p),
                ))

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


def main():
    """Main for picture frame"""
    global logger
    global IMPORT_DIR

    if file_to_dict is None:
        print("Picture scanning unavailable: install Python XMP Toolkit and libexempi.", file=sys.stderr)
        return 1

    try:
        config = load_config(sys.argv[0], HOSTNAME, DATABASE_REQUIRED)
        name_rules = _person_name_rules(config[HOSTNAME])
    except ConfigurationError as exc:
        sys.exit(str(exc))

    settings = config[HOSTNAME]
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
    with photo_scanner.scan_connections(
        lambda: Connection(frame_db), lambda: bool(IMPORT_DIR)
    ) as scan_connection:
        try:
            old_json = photo_scanner.load_legacy_settings(db_load_old_json, frame_file, exclude_file)

            num_files_processed = _scan_files(local_dir, scan_regexp, old_json, scan_connection, name_rules)

            logger.info(f"Total Files Processed #{num_files_processed}")

            _finish_scan(local_dir, scan_connection)
            if settings.get("FLAG_TEXT_ONLY", False):
                try:
                    counts = flag_text_only_batch(frame_db, local_dir, int(settings.get("TEXT_SCAN_LIMIT", 48)),
                                                  settings.get("TEXT_SCAN_LANGUAGE", "eng"),
                                                  executable=settings.get("TEXT_OCR_EXECUTABLE", "tesseract"))
                    logger.info("Text-only scan results: %s", counts)
                except OSError as exc:
                    logger.warning("Text-only scan unavailable: %s", exc)

            if model := settings.get("FACE_SCAN_MODEL"):
                try:
                    counts = scan_photo_faces(frame_db, local_dir, model,
                                             int(settings.get("FACE_SCAN_LIMIT", 96)))
                    logger.info("Face scan results: %s", dict(counts))
                except (OSError, ValueError) as exc:
                    logger.warning("Face scan unavailable: %s", exc)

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
