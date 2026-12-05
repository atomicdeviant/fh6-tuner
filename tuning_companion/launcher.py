"""One-click local startup, including when another app owns the preferred port."""
import ctypes
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
import uuid
import webbrowser

# Installed shortcuts invoke this file directly; batch launchers use -m.
if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tuning_companion.local_runtime import (DEFAULT_PORT, DEFAULT_UDP_PORT, Endpoint, endpoint_health,
                                           endpoint_ready, launch_lock, read_endpoint)
from tuning_companion.app_runtime import child_command, child_environment, default_data_dir, external_program, invite_beta

ROOT = Path(__file__).resolve().parent.parent
URL = Endpoint(DEFAULT_PORT).url
CREATE_NO_WINDOW = 0x08000000 if os.name == 'nt' else 0


def helper_ready(port=DEFAULT_PORT, instance_id='', *, legacy_only=False):
    return endpoint_ready(Endpoint(port, instance_id), legacy_only=legacy_only)


def browser_command(root, url=URL, browser_tab=False):
    config = default_data_dir(root) / 'launcher/pwa.json'
    try:
        pwa = json.loads(config.read_text(encoding='utf-8'))
        executable = Path(pwa['executable'])
        profile = pwa['profile']
        valid_profile = isinstance(profile, str) and profile and not any(c in profile for c in ('/', '\\', '\0', '"'))
        if (executable.name.lower() in ('chrome_proxy.exe', 'chrome.exe') and executable.is_file()
                and valid_profile and isinstance(pwa['app_id'], str) and re.fullmatch('[a-p]{32}', pwa['app_id'])):
            if url == URL and not browser_tab:
                return [str(executable), '--profile-directory=' + profile, '--app-id=' + pwa['app_id']]
            chrome = executable.with_name('chrome.exe')
            if chrome.is_file():
                return [str(chrome), '--profile-directory=' + profile, url if browser_tab else '--app=' + url]
    except (OSError, ValueError, KeyError, TypeError, UnicodeError):
        pass  # An installed PWA is optional, including on a fresh download.
    executable = find_browser()
    if executable:
        return [str(executable), url if browser_tab else '--app=' + url]
    return None  # The system browser is the final fallback.


def find_browser():
    for vendor in ('Google/Chrome/Application/chrome.exe', 'Microsoft/Edge/Application/msedge.exe'):
        for variable in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA'):
            folder = os.environ.get(variable)
            if folder:
                candidate = Path(folder) / vendor
                if candidate.is_file():
                    return candidate
    return None


def ensure_helper(root, timeout=25, *, port=None, udp_port=None, data_dir=None):
    data_dir = Path(data_dir or default_data_dir(root)).resolve()
    folder = data_dir / 'launcher'
    with launch_lock(folder, timeout=timeout + 5):
        return _ensure_helper(root, folder, data_dir, timeout, port, udp_port)


def _ensure_helper(root, folder, data_dir, timeout, port, udp_port):
    ready_file = folder / 'endpoint.json'
    saved = read_endpoint(ready_file)
    if saved and endpoint_ready(saved, beta=invite_beta()):
        if udp_port is not None:
            health = endpoint_health(saved, beta=invite_beta()) or {}
            if health.get('udp_port') != udp_port:
                raise ValueError('Quit the running APEX helper before changing its UDP port.')
        return saved
    # Upgrade an already-running legacy helper without interrupting a capture.
    # Only this original install can reuse its legacy fixed-port instance.
    if (not invite_beta() and udp_port in (None, 5300) and saved is None and root.resolve() == ROOT.resolve()
            and data_dir == (ROOT / 'runtime/tuning-companion').resolve()
            and (folder / 'pwa.json').is_file() and helper_ready(legacy_only=True)):
        return Endpoint(DEFAULT_PORT)
    preferred = port if port is not None else saved.port if saved else DEFAULT_PORT
    instance_id = uuid.uuid4().hex
    log = folder / 'helper.log'
    if log.exists() and log.stat().st_size > 256 * 1024:
        try:
            log.replace(folder / 'helper.previous.log')
        except PermissionError:
            pass  # Another simultaneous launch may already hold the log.
    env = child_environment()
    with log.open('ab') as output:
        process = subprocess.Popen(
            child_command('server', root) + ['--no-browser', '--auto-port',
             '--port', str(preferred), '--udp-port', str(udp_port or DEFAULT_UDP_PORT), '--data-dir', str(data_dir),
             '--ready-file', str(ready_file), '--instance-id', instance_id],
            cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=output,
            stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW, close_fds=True)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        endpoint = read_endpoint(ready_file)
        if endpoint and endpoint.instance_id == instance_id and endpoint_ready(endpoint, beta=invite_beta()):
            return endpoint
        if process.poll() is not None:
            raise RuntimeError(f'APEX could not start. Details are in:\n{log}')
        time.sleep(.2)
    raise RuntimeError(f'APEX did not become ready within {timeout} seconds. Details are in:\n{log}')


def launch(root=ROOT, helper_only=False, *, browser_tab=False, port=None, udp_port=None, data_dir=None):
    endpoint = ensure_helper(root, port=port, udp_port=udp_port, data_dir=data_dir)
    command = None if helper_only else browser_command(root, endpoint.url, browser_tab)
    # This is the visible app the user requested. Only the helper is hidden.
    with external_program():
        if command:
            subprocess.Popen(command, cwd=Path(command[0]).parent, close_fds=True)
        elif not helper_only and not webbrowser.open(endpoint.url):
            raise RuntimeError(f'APEX is running. Open {endpoint.url}/ in your browser.')
    return endpoint


def launch_log(root, message, data_dir=None):
    """Bounded startup evidence, including failures before the helper starts."""
    try:
        folder = Path(data_dir or default_data_dir(root)) / 'launcher'
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / 'launch.log'
        if path.exists() and path.stat().st_size > 128 * 1024:
            path.replace(folder / 'launch.previous.log')
        with path.open('a', encoding='utf-8') as output:
            output.write(f'{datetime.now(timezone.utc).isoformat()} pid={os.getpid()} {message}\n')
    except OSError:
        pass  # Logging failure must not prevent startup.


def main(argv=None):
    data_dir = None
    try:
        parser = argparse.ArgumentParser(description='Open APEX and its local helper')
        parser.add_argument('--helper-only', '--no-browser', action='store_true')
        parser.add_argument('--chrome', action='store_true', help='Open a browser tab for optional PWA installation')
        parser.add_argument('--port', type=int, help='Preferred local port; a free alternative is chosen if needed')
        parser.add_argument('--udp-port', type=int, help=f'FH6 Data Out port (default {DEFAULT_UDP_PORT})')
        parser.add_argument('--data-dir', type=Path)
        parser.add_argument('--uri')
        args = parser.parse_args(argv)
        data_dir = args.data_dir
        for port in (args.port, args.udp_port):
            if port is not None and not 1 <= port <= 65535:
                parser.error('Ports must be between 1 and 65535')
        # The registered URL handler can only start the local helper.
        # It never accepts paths, tune commands, settings, or shell arguments.
        if args.uri is not None and (not args.helper_only or args.uri not in (
                'apex-companion://start', 'apex-companion://start/')):
            raise ValueError('This APEX startup link is not supported.')
        launch_log(ROOT, 'start helper-only' if args.helper_only else 'start desktop', data_dir)
        # A recovery link must open the current address, which may have moved.
        endpoint = launch(helper_only=args.helper_only and args.uri is None,
                          browser_tab=args.chrome, port=args.port, udp_port=args.udp_port, data_dir=args.data_dir)
        launch_log(ROOT, f'ready {endpoint.url}', data_dir)
    except Exception as exc:
        launch_log(ROOT, 'failed\n' + traceback.format_exc(), data_dir)
        message = str(exc)
        if os.name == 'nt' and not ('args' in locals() and args.helper_only):
            ctypes.windll.user32.MessageBoxW(None, message, 'APEX could not open', 0x10)
        else:
            print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
