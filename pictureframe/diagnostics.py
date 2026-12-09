"""Shared exception reporting without GUI or configuration dependencies."""
from collections import OrderedDict
import traceback
import time
import psutil
from pictureframe import push_notifications


class ExceptionReporter:
    NOTIFICATION_LIMIT = 10

    def __init__(self, *, deduplicate=False, repeat_interval=0):
        self.deduplicate = deduplicate
        self.last_exception = None
        self.repeat_interval = repeat_interval
        self.notifications = OrderedDict()

    def report(self, error, *, logger, hostname, filename, additional=None,
               notify=True, notification_key=None, **notification_options):
        if logger:
            if additional is not None:
                logger.error(additional)
            logger.exception(error, exc_info=(type(error), error, error.__traceback__))
        if not notify or (self.deduplicate and self.last_exception is error):
            return
        detail = '' if additional is None else f':{additional}'
        message = f'{hostname}:{filename}{detail}:' + ''.join(traceback.format_exception(error))
        now = time.monotonic()
        key = message if notification_key is None else notification_key
        if not self._notification_allowed(key, now):
            return
        self._send_notification(message, now, error, logger, notification_options, key)

    def _notification_allowed(self, message, now):
        if not self.repeat_interval:
            return True
        while self.notifications and now - next(iter(self.notifications.values())) >= self.repeat_interval:
            self.notifications.popitem(last=False)
        return message not in self.notifications and len(self.notifications) < self.NOTIFICATION_LIMIT

    def _send_notification(self, message, now, error, logger, notification_options, key):
        try:
            push_notifications.push_message(message, **notification_options)
        except Exception:
            if logger:
                logger.exception('Unable to send exception notification')
        else:
            if self.repeat_interval:
                self.notifications[key] = now
            if self.deduplicate:
                self.last_exception = error


def log_config_value(logger, hostname, key, value):
    """Log configuration diagnostics without exposing known credential fields."""
    key = key.upper()
    sensitive = (
        'PASSWORD', 'SECRET', 'TOKEN', 'API_KEY', 'APIKEY',
        'TEXT_NUMBER', 'TEXT_RECIPIENTS', 'TEXT_DEFAULT_RECIPIENT', 'PHONE', 'USERNAME', 'CLIENT_ID',
        'ACCOUNT_SID', 'MSG_SVC_ID',
    )
    shown = '<redacted>' if any(part in key for part in sensitive) else value
    logger.info("%s[%s] = '%s' (%s)", hostname, key, shown, type(value))


def publish_startup_settings(settings, environ, logger, hostname):
    """Log redacted diagnostics and publish each setting in sorted order."""
    for key in sorted(settings):
        value = settings[key]
        log_config_value(logger, hostname, key, value)
        environ[key.upper()] = str(value)


class RuntimeHealthMonitor:
    """Rate-limited process diagnostics; sampling failures are nonfatal."""
    def __init__(self, interval=900):
        self.interval = interval
        self.next_sample = 0

    def sample(self, logger):
        now = time.monotonic()
        if now < self.next_sample:
            return
        self.next_sample = now + self.interval
        try:
            process = psutil.Process()
            logger.info("Runtime health: RSS=%.2f MiB, FDs=%d, threads=%d",
                        process.memory_info().rss / 1024**2,
                        process.num_fds(), process.num_threads())
        except Exception:
            logger.exception("Runtime health sampling failed")


class WorkerHealthMonitor:
    """Report unexpected termination of the persistent image worker once."""
    def __init__(self, stall_interval=120):
        self.reported_worker = None
        self.stall_interval = stall_interval
        self.progress = time.monotonic()
        self.stall_reported = False

    def heartbeat(self):
        self.progress = time.monotonic()

    def sample_progress(self, pending, logger):
        if not pending:
            self.heartbeat()
        if time.monotonic() - self.progress < self.stall_interval:
            self.stall_reported = False
        elif not self.stall_reported:
            logger.warning("Image selection worker has made no progress for %s seconds", self.stall_interval)
            self.stall_reported = True

    def sample(self, worker, logger):
        if worker is None or worker.is_alive():
            self.reported_worker = None
        elif worker is not self.reported_worker:
            logger.error("Background worker terminated unexpectedly: %s", worker.name)
            self.reported_worker = worker
