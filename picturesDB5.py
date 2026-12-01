#! /usr/bin/env python3

"""Pictures Info Database"""

# pylint: disable=consider-using-f-string,invalid-name,too-many-lines

import datetime
import fnmatch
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
from contextlib import closing, nullcontext
import time
from pictureframe.diagnostics import ExceptionReporter
from pictureframe.log_paths import fallback_log_path

from pictureframe.configuration import ConfigurationError, DATABASE_REQUIRED, load_config
try:
    from libxmp.utils import file_to_dict
except (ImportError, OSError):
    file_to_dict = None
from unbuflogger import UnbufferedLogger

HOSTNAME = socket.gethostname()
IN_REVIEW = False
logger = None  # pylint: disable=invalid-name
PEOPLE = ()
THREAD_QUIT = False
IMPORT_DIR = None
_database_lock = threading.RLock()
_import_workers_lock = threading.Lock()
_import_workers = set()


def is_in_review():
    """Return the current database navigation mode."""
    return IN_REVIEW


def toggle_review():
    """Switch navigation mode without exposing state mutation to callers."""
    global IN_REVIEW
    IN_REVIEW = not IN_REVIEW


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


def log_exception(e, additional=None, push_over=True):
    """Log an exception and optionally send a notification."""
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

    def _schema_ready(self):
        """Check required tables and indexes without opening a write transaction."""
        return self.fetchone("""SELECT count(*) FROM sqlite_master WHERE
            (type = 'table' AND name IN ('pictures', 'grp_name', 'person', 'people', 'groups'))
            OR (type = 'index' AND tbl_name = 'pictures' AND name IN
                ('pictures_anniversary_idx', 'pictures_eligible_idx', 'pictures_history_idx',
                 'pictures_review_idx'))""")[0] == 9

    def _initialize_schema(self):
        """Create missing schema objects, including indexes on older databases."""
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
                           lastShownTS timestamp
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
                if statements is not None:
                    for statement, arguments in statements:
                        self.conn.execute(statement, arguments)
                elif many:
                    self.conn.executemany(query, params)
                elif query and params:
                    self.conn.execute(query, params)
                elif query:
                    self.conn.execute(query)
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
                code = getattr(e, "sqlite_errorcode", None)
                retryable = isinstance(e, sqlite3.OperationalError) and (
                    (code is not None and code & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED))
                    or (code is None and "locked" in str(e).lower()))
                if tries > 0 and retryable:
                    time.sleep(0.1)
                else:
                    if isinstance(e, Exception):
                        log_exception(e)
                    raise


def merge_db(conn_db, import_db_filename, remove=True):
    """Merge import database"""
    if os.path.isfile(import_db_filename):
        if logger:
            logger.info(f"merge_db({conn_db.path},{import_db_filename})")
        with _database_lock:
            with Connection(import_db_filename, import_db=False, copy=False) as imcon:
                rows = [tuple(row[key] for key in (
                    "path", "timestamp", "year", "month", "day", "rotation", "show",
                    "rotation", "show")) for row in imcon.fetchall("select * from pictures")]
                conn_db.commit(
                    """insert into pictures (path, timestamp, year, month, day, rotation, show)
                    values (?,?,?,?,?,?,?) on conflict (path)
                    do update set rotation=?, show=?""", rows, many=True)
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


def update_import_dbs(import_dir, file_tuple, row):
    """Update import databases"""
    if logger:
        logger.info(f"update_import_dbs({import_dir},{file_tuple})")

    def thread_func():
        for f in glob.glob(os.path.join(import_dir, f"*{file_tuple[0]}*")):
            if THREAD_QUIT:
                break
            if not re.match(f".*{HOSTNAME}.*", f):
                import_db = (
                    os.path.splitext(os.path.splitext(f)[0])[0]
                    + ".import"
                    + file_tuple[1]
                )
                if logger:
                    logger.info(f"update_import_dbs: {import_db}")
                try:
                    with _database_lock:
                        if THREAD_QUIT:
                            break
                        if not os.path.exists(import_db):
                            continue
                        with tempfile.TemporaryDirectory(prefix="picture-import-") as scratch:
                            tmp_cp_db = os.path.join(scratch, "import.db")
                            shutil.copyfile(import_db, tmp_cp_db)
                            with Connection(tmp_cp_db, import_db=False, copy=False) as conn:
                                conn.execute(
                                    (
                                        "insert or replace into pictures "
                                        "(path, timestamp, year, month, day, rotation, show) "
                                        "values (?, ?, ?, ?, ?, ?, ?)"
                                    ),
                                    (
                                        row["path"],
                                        row["timestamp"],
                                        row["year"],
                                        row["month"],
                                        row["day"],
                                        row["rotation"],
                                        row["show"],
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


def _fetch(path, query, params, method):
    """Run a read query under the database lock."""
    with _database_lock:
        try:
            with Connection(path) as condb:
                return getattr(condb, method)(query, params)
        except Exception as e:
            log_exception(e)
            raise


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


def _bind_people(query, params, people):
    """Build the shared people filter using bound SQL parameters."""
    clause = ""
    if people:
        placeholders = ",".join("?" for _ in people)
        clause = (
            # Only generated question-mark placeholders enter the SQL text.
            "and id in (select picture_id from people, person "  # nosec B608
            f"where person_id = person.id and name in ({placeholders}))"
        )
    return query.replace("{people}", clause), tuple(params) + people


def _people_query(fetch, path, query, params=()):
    """Bind a snapshot of the selected names to a filtered query."""
    return fetch(path, *_bind_people(query, params, PEOPLE))


def _select_eligible_pictures(path, params, *, anniversary=False):
    """Select visible pictures eligible for display, oldest shown first."""
    date_filter = "and month == ? and day == ?" if anniversary else ""
    return _people_query(fetchall,
        path,
        # The date filter is selected from two fixed SQL fragments.
        f"select * from pictures where show = 1 "  # nosec B608
        f"and ( lastShownTS < ? or lastShownTS is NULL ) {date_filter} "
        "{people} order by lastShownTS asc, timestamp DESC;",
        params,
    )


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
        clause, params = _bind_people(
            "where show = 1 and (lastShownTS < ? or lastShownTS is NULL) {people}",
            (older,), PEOPLE)
        # Clause consists of fixed SQL and generated placeholders; values are bound.
        count = conn.fetchone(f"select count(*) from pictures {clause}", params)[0]  # nosec B608
        if not count:
            return None, ""
        offset, name = choose_offset(count)
        # Same fixed clause and parameter snapshot as the count query.
        row = conn.fetchone(f"select * from pictures {clause} "  # nosec B608
                            "order by lastShownTS asc, timestamp DESC limit 1 offset ?",
                            params + (offset,))
        return row, name


def _update_picture(path, pict_id, query, value):
    """Update a picture and return its refreshed row under the same lock."""
    with _database_lock:
        try:
            with Connection(path) as condb:
                condb.execute(query, (value, pict_id))
                return condb.fetchone("select * from pictures where id = ?;", (pict_id,))
        except Exception as e:
            log_exception(e)
            raise


def update_last_shown_ts(path, pict_id, last_shown_ts):
    """Update last shown picture info."""
    return _update_picture(path, pict_id, "update pictures set lastShownTS = ? where id = ?;", last_shown_ts)


def update_rotation(path, pict_id, rotation):
    """Update rotation picture info."""
    return _update_picture(path, pict_id, "update pictures set rotation = ? where id = ?;", rotation)


def update_show(path, pict_id, show):
    """Update show picture info."""
    return _update_picture(path, pict_id, "update pictures set show = ? where id = ?;", show)


def remove_missing_picture(path, picture_path):
    """Remove picture records and their people associations atomically."""
    with _database_lock, Connection(path) as condb:
        condb.commit(statements=(
            ("delete from people where picture_id in (select id from pictures where path = ?)", (picture_path,)),
            ("delete from pictures where path = ?", (picture_path,)),
        ))


def get_shown_index(path, row, unavailable=()):
    """Get index of picture being shown"""
    if IN_REVIEW:
        condition, value = "show=0 and timestamp >= ?", row["timestamp"]
    else:
        condition, value = "lastShownTS >= ?", row["lastShownTS"]
    if unavailable:
        condition += " and path not in (" + ",".join("?" for _ in unavailable) + ")"
    index = _people_query(fetchone, path,
        # Condition is fixed SQL plus generated placeholders.
        f"select count(*) from pictures where {condition} {{people}}", (value, *unavailable)  # nosec B608
    )[0]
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
    if unavailable:
        clause = "path not in (" + ",".join("?" for _ in unavailable) + ")"
        if IN_REVIEW:
            # Exclusion clause contains only generated placeholders.
            query = "select count(*) from pictures where show=0 and " + clause + " {people}"  # nosec B608
        else:
            # Exclusion clause contains only generated placeholders.
            query = ("select count(*) from (select path from pictures where lastShownTS is not NULL "  # nosec B608
                     "{people} order by lastShownTS desc limit 99) where " + clause)
            # People parameters precede the outer exclusion parameters.
            sql, params = _bind_people(query, (), PEOPLE)
            return fetchone(path, sql, (*params, *unavailable))[0]
        return _people_query(fetchone, path, query, unavailable)[0]
    if IN_REVIEW:
        return _people_query(fetchone,
            path, """select count(*) from pictures where show = 0 {people}"""
        )[0]
    return _people_query(fetchone,
        path,
        (
            "select count(*) from (select 1 from pictures "
            "where lastShownTS is not NULL {people} limit 99)"
        ),
    )[0]


def prior(path, row):
    """Get previous picture info"""
    if IN_REVIEW:
        return _people_query(fetchone,
            path,
            (
                "SELECT * FROM pictures "
                "WHERE show = 0 and timestamp > ? {people} "
                "ORDER by timestamp ASC limit 1;"
            ),
            (row["timestamp"],),
        )

    new_row = _people_query(fetchone,
        path,
        (
            "SELECT * FROM pictures "
            "WHERE lastShownTS < ? {people} "
            "ORDER by lastShownTS DESC limit 1;"
        ),
        (row["lastShownTS"],),
    )
    if new_row is None:
        return None
    return new_row if get_shown_index(path, new_row) <= 99 else row


# pylint: disable=redefined-builtin
def next(path, row):
    """Get next picture info"""
    if IN_REVIEW:
        return _people_query(fetchone,
            path,
            (
                "SELECT * FROM pictures "
                "WHERE show = 0 and timestamp < ? {people} "
                "ORDER by timestamp DESC limit 1;"
            ),
            (row["timestamp"],),
        )

    return _people_query(fetchone,
        path,
        (
            "SELECT * FROM pictures "
            "WHERE lastShownTS > ? {people} "
            "ORDER by lastShownTS ASC limit 1;"
        ),
        (row["lastShownTS"],),
    )


def home(path, _row):
    """Get first picture info"""
    if IN_REVIEW:
        return _people_query(fetchone,
            path,
            (
                "select * from pictures "
                "where show = 0 {people} "
                "order by timestamp desc limit 1;"
            ),
        )

    return _people_query(fetchone,
        path,
        (
            "select * from pictures "
            "where lastShownTS is not null {people} "
            "order by lastShownTS desc limit 1;"
        ),
    )


def end(path, _row):
    """Get last picture info"""
    if IN_REVIEW:
        return _people_query(fetchone,
            path,
            """select * from pictures where show = 0 {people} order by timestamp asc limit 1;""",
        )

    rows = _people_query(fetchall,
        path,
        (
            "select * from pictures "
            "where lastShownTS is not null {people} "
            "order by lastShownTS desc limit 99;"
        ),
    )
    return rows[-1] if rows else None


def get_by_id(path, pict_id):
    """Get picture info by id"""
    return fetchone(path, """ select * from pictures where id = ?;""", (pict_id,))


# pylint: disable=global-statement,too-many-locals,too-many-statements,too-many-branches
def _raise_walk_error(error):
    raise error


def find_files(directory, pattern):
    if directory:
        for root, _dirs, files in os.walk(directory, followlinks=True, onerror=_raise_walk_error):
            for basename in files:
                if fnmatch.fnmatch(basename, pattern):
                    filename = os.path.join(root, basename)
                    yield filename

def dump(xmp):
    for key, entries in xmp.items():
        for index, entry in enumerate(entries):
            if index == 0:
                logger.debug(f" key={key}")
            logger.debug(f"  '{entry[0]}'='{entry[1]}'")


def get_time_info(xmp, filename):
    try:
        for namespace, field in (
            ("http://www.video/", "video:DateTimeOriginal"),
            ("http://ns.adobe.com/exif/1.0/", "exif:DateTimeOriginal"),
            ("http://ns.adobe.com/photoshop/1.0/", "photoshop:DateCreated"),
            ("http://ns.adobe.com/xap/1.0/", "xmp:CreateDate"),
        ):
            time_str = [kv[1] for kv in xmp.get(namespace, ())
                        if kv[0] == field]
            if time_str:
                break

        (year, month, day, ts) = (None, None, None, None)

        if not time_str:
            m = re.match(
                r"^.*(\d{4})\D(\d{2})\D(\d{2})\D(\d{2})\D(\d{2})\D(\d{2}).*$",
                filename,
            )
            if m:
                year = int(m.group(1))
                month = int(m.group(2))
                day = int(m.group(3))
                hour = int(m.group(4))
                mins = int(m.group(5))
                secs = int(m.group(6))
                ts = datetime.datetime.strptime(
                    "{0:04d}-{1:02d}-{2:02d}T{3:02d}:{4:02d}:{5:02d}".format(
                        year, month, day, hour, mins, secs
                    ),
                    "%Y-%m-%dT%H:%M:%S",
                )

        if time_str and len(time_str) == 1:
            time_str = re.sub(r"(\.\d+|-\d+:\d+)$", "", time_str[0])
            time_str = re.sub(r"--", "-0", time_str)
            time_str = re.sub(r"T[3-9]", "T0", time_str)
            if not re.match(r".*T[^:]+:[^:]+:[^:]+$", time_str):
                time_str += ":00"
            time_str = re.sub(
                r"^([0-9]{4})[^-]([0-9]{2})[^-]([0-9]{2})(T.*)$",
                r"\1-\2-\3\4",
                time_str,
            )
            time_str = re.sub(
                r"^.*([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}).*$",
                r"\1",
                time_str,
            )
            values = re.split(r"[-T:]+", time_str)
            (year, month, day) = [int(i) for i in values[0:3]]
            try:
                ts = datetime.datetime.strptime(time_str, "%Y-%m-%dT%H:%M:%S")
            # pylint: disable=broad-exception-caught
            except Exception as e:
                (year, month, day, ts) = (None, None, None, None)
                log_exception(e, f"time_str='{time_str}':filename='{filename}'")

        if (year, month, day, ts) == (None, None, None, None):
            # Fall back to the file modification time.
            fname = pathlib.Path(filename)
            ts = datetime.datetime.fromtimestamp(fname.stat().st_mtime)
            year = ts.year
            month = ts.month
            day = ts.day
    # pylint: disable=broad-exception-caught
    except Exception as e:
        (year, month, day, ts) = (None, None, None, None)
        log_exception(e)

    return (year, month, day, ts)

def _load_legacy_settings(db_load_old_json, frame_file, exclude_file):
    old_json = {"doNotShow": {}, "rotate": {}}
    if db_load_old_json:
        with open(frame_file, encoding="utf-8") as frame_handle:
            old_json = json.load(frame_handle)

        with open(exclude_file, encoding="utf-8") as f:
            for line in f:
                old_json["doNotShow"][line.rstrip()] = True

    return old_json


def _person_name_rules(settings):
    """Compile optional ordered regex substitutions before scanning."""
    try:
        rules = settings.get("PERSON_NAME_RULES", [[r"\s+&\s+", "&", False]])
        if not isinstance(rules, list):
            raise ValueError
        compiled = []
        for pattern, replacement, ignore_case in rules:
            if not isinstance(pattern, str) or not isinstance(replacement, str) or type(ignore_case) is not bool:
                raise ValueError
            regex = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
            regex.sub(replacement, "")  # Validate replacement syntax before scanning.
            compiled.append((regex, replacement))
        return compiled
    except (ValueError, TypeError, re.error, IndexError, SyntaxError):
        raise ConfigurationError("Invalid PERSON_NAME_RULES") from None


def _normalize_person_name(name, rules):
    for pattern, replacement in rules:
        name = pattern.sub(replacement, name)
    return name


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

        names = sorted(
            {
                _normalize_person_name(x[1], name_rules)
                for x in xmp.get("http://purl.org/dc/elements/1.1/", [])
                if (
                    re.match(r".*subject\[.*", x[0])
                    and x[1] != "Photo Stream"
                    and x[1] != "People"
                    and not re.search("ignore", x[1], re.IGNORECASE)
                )
            }
        )

        filename = re.sub("12:00:00:00", "12:00:00", filename)
        (year, month, day, timestamp) = get_time_info(xmp, filename)
        if (year, month, day, timestamp) == (None, None, None, None):
            dump(xmp)
            continue

        num_files_processed += 1
        if num_files_processed % 1000 == 0:
            logger.info(f"Processed #{num_files_processed} files")
        path = filename.replace(local_dir, "")
        old_path = re.sub(r"[0-9]{4}/[0-9]{4}-[0-9]{2}/", r"", path)
        with scan_connection() as condb:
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
        except FileNotFoundError:
            if not os.path.isdir(local_dir):
                raise OSError(f"Photo directory unavailable: {local_dir}")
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

    scan_regexp_str = ""
    for ext in scan_exts:
        if scan_regexp_str:
            scan_regexp_str += "|"
        scan_regexp_str += re.sub(r"\.", r"\\.", ext)
    scan_regexp_str = ".*(" + scan_regexp_str + ")$"
    scan_regexp = re.compile(scan_regexp_str, re.IGNORECASE)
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

    shared_db = None

    def scan_connection():
        nonlocal shared_db
        # Import-enabled connections check for pending external updates on open.
        if IMPORT_DIR:
            return Connection(frame_db)
        if shared_db is None:
            shared_db = Connection(frame_db)
        return nullcontext(shared_db)

    def quit_cleanly(signum=1, _frame=None):
        # pylint: disable=global-statement
        global THREAD_QUIT
        THREAD_QUIT = True
        sys.exit(signum)

    signal.signal(signal.SIGTERM, quit_cleanly)
    signal.signal(signal.SIGINT, quit_cleanly)
    signal.signal(signal.SIGQUIT, quit_cleanly)

    ret_val = 0
    try:

        old_json = _load_legacy_settings(db_load_old_json, frame_file, exclude_file)

        num_files_processed = _scan_files(local_dir, scan_regexp, old_json, scan_connection, name_rules)

        logger.info(f"Total Files Processed #{num_files_processed}")

        _finish_scan(local_dir, scan_connection)

    except OSError as exc:
        logger.error(f"Scan incomplete: {exc}")
        ret_val = 1
    except KeyboardInterrupt:
        ret_val = 1
    finally:
        if shared_db is not None:
            shared_db.close()

    logger.info(f"Done({ret_val})")

    return ret_val


if __name__ == "__main__":
    sys.exit(main())
