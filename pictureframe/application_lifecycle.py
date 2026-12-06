"""Shared worker startup and cooperative display shutdown helpers."""
import math
import os
import subprocess  # nosec B404
from subprocess import TimeoutExpired  # nosec B404
import threading
import time
from tkinter import TclError


def log_startup_priorities(logger, hostname, web_process):
    """Log process IDs and retain the existing foreground/background priorities."""
    logger.info("%s[%s] = '%s' (%s)", hostname, "PID", os.getpid(), type(os.getpid()))
    logger.info("%s[%s] = '%s' (%s)", hostname, "NICE", os.nice(10), type(os.nice(0)))
    if web_process:
        logger.info("%s[%s] = '%s' (%s)", hostname, "WEBSERVERPID",
                    web_process.pid, type(web_process.pid))
        # Fixed executables and a PID from the child process; no shell.
        subprocess.run(("/usr/bin/sudo", "-n", "/usr/bin/renice", "-n", "-10",  # nosec B603
                        str(web_process.pid)), stdin=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False)


def initial_display_geometry(root):
    """Calculate initial dimensions from the already-created Tk root."""
    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()
    px = screen_width - 12
    py = screen_height - 12
    h = 2 * screen_height / 3
    w = math.ceil(float(h) * px / py)
    return w, h, px, py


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


def cleanup_startup_resource(report, action, *args):
    """Release an unclaimed startup resource without masking the startup error."""
    try:
        action(*args)
    except Exception as exc:
        try:
            report(exc, additional="Startup resource cleanup failed", pushOver=False)
        except Exception:
            # Logging itself may be the reason startup failed. Keep unwinding.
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


def run_power_command(command, report, *, authorize=False):
    """Run only the fixed power commands supplied by Display, without prompting."""
    args = ("/usr/bin/sudo", "-n", *(("-l",) if authorize else ()), *command)
    stage = "authorization check" if authorize else "execution"
    try:
        subprocess.run(args, check=True, stdin=subprocess.DEVNULL,  # nosec B603
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=10)
    except (OSError, subprocess.CalledProcessError, TimeoutExpired) as exc:
        # TimeoutExpired can also contain partial stderr. Never log command stdout.
        detail = (getattr(exc, "stderr", None) or b"").decode("utf-8", errors="replace").strip()
        report(exc, additional=f"Power command {stage} failed: {detail or str(exc)}")
        return False
    return True


def show_fullscreen(display, logger, report):
    """Map the constructed window and verify asynchronous fullscreen requests.

    Retry only during startup, without forcing focus or bypassing the window
    manager. The window manager remains responsible for monitor selection.
    """
    root = display.root
    root.attributes("-topmost", True)
    root.attributes("-fullscreen", True)
    root.deiconify()

    def verify(remaining):
        if display.threadQuit:
            return
        try:
            if root.winfo_ismapped() and root.attributes("-fullscreen"):
                return
            if remaining:
                logger.debug("Fullscreen not yet confirmed; retrying")
                root.attributes("-fullscreen", True)
                root.after(remaining[0], lambda: verify(remaining[1:]))
            else:
                logger.warning("Fullscreen not confirmed by window manager; geometry=%s",
                               root.geometry())
        except TclError as exc:
            report(exc, additional="Fullscreen startup verification failed")

    root.after(250, lambda: verify((750, 1500)))
