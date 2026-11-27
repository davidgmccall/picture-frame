"""Transport helpers for the optional Node picture-frame web server."""
import os
import logging
from subprocess import PIPE, Popen

import requests

from .application_lifecycle import terminate_server


def start_server(directory):
    process = Popen(['node', 'frameweb.js'], stdin=PIPE, stdout=PIPE,
                    stderr=PIPE, universal_newlines=True, bufsize=0, cwd=directory)
    try:
        for stream in (process.stdout, process.stderr):
            os.set_blocking(stream.fileno(), False)
    except BaseException:
        terminate_server(process)
        raise
    return process


def write_message(stream, message):
    if stream and message:
        try:
            stream.write(message)
            stream.flush()
            return True
        except BrokenPipeError:
            return False
        except ValueError:
            # Shutdown may close the pipe during write or flush.
            if not stream.closed:
                raise
    return False


MAX_MESSAGE_BYTES = 65536


def read_message(stream):
    if stream is None:
        return None
    # Read bytes directly: nonblocking TextIOWrapper.readline can return
    # incomplete lines or lose a split UTF-8 character.
    pending = getattr(stream, '_frame_pending', b'')
    discarding = getattr(stream, '_frame_discarding', False) is True
    if b'\n' not in pending:
        try:
            chunk = os.read(stream.fileno(), 65536)
        except BlockingIOError:
            return None
        if not chunk:
            # EOF: an unterminated command cannot be completed.
            stream._frame_pending = b''
            stream._frame_discarding = False
            return None
        if discarding:
            _, separator, chunk = chunk.partition(b'\n')
            if not separator:
                return None
            stream._frame_discarding = False
        pending += chunk
    line, separator, rest = pending.partition(b'\n')
    if len(line) > MAX_MESSAGE_BYTES:
        logging.getLogger(__name__).warning('Discarding oversized webserver message')
        stream._frame_pending = rest
        stream._frame_discarding = not separator
        return None
    stream._frame_pending = rest if separator else pending
    return line.decode('utf-8', errors='replace') if separator else None


def server_healthy():
    with requests.get('http://localhost:8000/', verify=False, timeout=5) as response:
        return response.status_code == 200
