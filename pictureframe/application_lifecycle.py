"""Shared worker startup and cooperative display shutdown helpers."""
# Used only to handle child-process timeout errors.
from subprocess import TimeoutExpired  # nosec B404
import threading
import time


def start_worker(name, target):
    worker = threading.Thread(name=name, target=target, daemon=True)
    worker.start()
    return worker


def stop_workers(display, database):
    display.threadQuit = True
    database.THREAD_QUIT = True
    display.workerStopEvent.set()
    display.imageThreadEvent.set()


def terminate_server(process):
    if process is None:
        return
    try:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=0.25)
            except TimeoutExpired:
                process.kill()
                process.wait(timeout=0.25)
    finally:
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass


def cancel_poll(display):
    if display.job is not None:
        job = display.job
        display.job = None
        display.root.after_cancel(job)


def join_workers(display, timeout=0.25):
    """Allow tracked workers a shared, bounded shutdown grace period."""
    deadline = time.monotonic() + timeout
    stopped = True
    for name in ("imageThread", "exportThread", "webCheckThread"):
        worker = getattr(display, name, None)
        if isinstance(worker, threading.Thread) and worker is not threading.current_thread():
            worker.join(max(0, deadline - time.monotonic()))
            stopped = not worker.is_alive() and stopped
    return stopped
