"""Transport helpers for the optional Node picture-frame web server."""
import os
import ipaddress
import logging
import shutil
# Required for the optional local Node child process.
from subprocess import PIPE, Popen, CalledProcessError, run  # nosec B404

import requests

from .application_lifecycle import terminate_server


def prepare_deployment(directory, arguments):
    """Validate and update the managed external deployment before Node starts."""
    if '--no-deploy' in arguments or not isinstance(directory, str) or not directory:
        return
    repository = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    destination = os.path.realpath(directory)
    if os.path.commonpath((repository, destination)) == repository:
        return
    helper = os.path.join(repository, 'deploy-webserver.bash')
    try:
        # Fixed local helper and argument vector; no shell interpolation.
        run(['/bin/bash', helper, '--dest', destination, '--apply'],  # nosec B603
            check=True)
    except (OSError, CalledProcessError) as exc:
        raise SystemExit(f'Webserver deployment failed; picture-frame was not started: {exc}') from None


ACCESS_OPTIONS = ('WEB_AUTH_ENABLED', 'WEB_AUTH_USERNAME', 'WEB_AUTH_PASSWORD_FILE',
                  'WEB_BIND_ADDRESS', 'WEB_ALLOWED_HOSTS', 'WEB_PUBLIC_ORIGIN')


def configure_access(settings):
    """Apply host-specific security settings before deployment and child launch."""
    for key in ACCESS_OPTIONS:
        if key in settings:
            os.environ[key] = str(settings[key])


def start_server(directory):
    node = shutil.which('node')
    if node is None:
        raise FileNotFoundError('Node executable not found on PATH')
    # Resolve the executable to an absolute path; PATH must be trusted.
    # The script name is fixed and no shell is used.
    environment = {**os.environ, "WEB_DIR": os.path.abspath(directory)}
    if any(environment.get(key) for key in ACCESS_OPTIONS):
        try:
            run([os.path.abspath(node), '-e',  # nosec B603
                 "const config = require('./server-config'); "
                 "if (typeof config.accessGuard !== 'function') throw Error('Upgrade deployed webserver'); "
                 "config.readConfig()"],
                cwd=directory, env=environment, check=True)
        except (OSError, CalledProcessError):
            raise SystemExit('Invalid webserver access configuration; picture-frame was not started') from None
    process = Popen([os.path.abspath(node), 'frameweb.js'],  # nosec B603
                    stdin=PIPE, stdout=PIPE, stderr=PIPE, universal_newlines=True, bufsize=0, cwd=directory,
                    env=environment)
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
    address = ipaddress.ip_address(os.environ.get('WEB_BIND_ADDRESS') or '127.0.0.1')
    if address.is_unspecified:
        address = ipaddress.ip_address('::1' if address.version == 6 else '127.0.0.1')
    host = f'[{address}]' if address.version == 6 else str(address)
    # Never send health probes through environment-configured HTTP proxies.
    with requests.Session() as session:
        session.trust_env = False
        with session.get(f'http://{host}:8000/health', timeout=5, allow_redirects=False) as response:
            return response.status_code == 200 and response.text == 'picture-frame healthy'
