"""Local-only endpoint discovery and coordination for the desktop launcher."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

DEFAULT_PORT = 8765
DEFAULT_UDP_PORT = 5301
APP_ID = 'fh6-tuning-companion'


@dataclass(frozen=True)
class Endpoint:
    port: int
    instance_id: str = ''

    @property
    def url(self):
        return f'http://127.0.0.1:{self.port}'


def read_endpoint(path):
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        if (not isinstance(data, dict) or data.get('version') != 1
                or type(data.get('port')) is not int or not 1 <= data['port'] <= 65535
                or not isinstance(data.get('instance_id'), str)
                or not re.fullmatch(r'[a-f0-9]{32}', data['instance_id'])):
            return None
        return Endpoint(data['port'], data['instance_id'])
    except (OSError, ValueError, UnicodeError):
        return None


def write_endpoint(path, endpoint):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='endpoint-', suffix='.tmp', delete=False) as output:
            temporary = Path(output.name)
            json.dump({'version': 1, **asdict(endpoint)}, output)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def endpoint_health(endpoint, *, legacy_only=False, beta=None):
    """Never follow a conflicting app's redirect or trust arbitrary saved URLs."""
    if type(endpoint.port) is not int or not 1 <= endpoint.port <= 65535:
        return None
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(
                endpoint.url + '/api/health', timeout=1) as response:
            data = json.loads(response.read(4096))
        if (isinstance(data, dict) and data.get('app') == APP_ID
                and (not legacy_only or data.get('version') == 42)
                and (not endpoint.instance_id or data.get('instance_id') == endpoint.instance_id)
                and (beta is None or data.get('invite_beta', False) is beta)):
            return data
    except HTTPError as exc:
        exc.close()
        return None
    except (URLError, HTTPException, OSError, ValueError, UnicodeError):
        return None


def endpoint_ready(endpoint, *, legacy_only=False, beta=None):
    return endpoint_health(endpoint, legacy_only=legacy_only, beta=beta) is not None


@contextmanager
def launch_lock(folder, timeout=30):
    """Serialize simultaneous shortcuts; a process exit releases the OS lock."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / 'startup.lock').open('a+b') as handle:
        if handle.seek(0, os.SEEK_END) == 0:
            handle.write(b'\0')
            handle.flush()
        deadline = time.monotonic() + timeout
        while True:
            try:
                handle.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RuntimeError('Another APEX launch is still starting. Try opening APEX again in a moment.')
                time.sleep(.1)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
