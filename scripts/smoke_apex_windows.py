"""Exercise the distributed executable with no Python on PATH and disposable data."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import urllib.request
from urllib.error import HTTPError
import uuid
import zipfile

import psutil

ROOT = Path(__file__).resolve().parents[1]
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(url):
    with HTTP.open(url, timeout=3) as response:
        return response.read()


def post(url, path, payload):
    state = json.loads(get(url + '/api/state'))
    request = urllib.request.Request(url + path, json.dumps(payload).encode(),
        headers={'Origin': url, 'X-Companion-Token': state['csrf_token'], 'Content-Type': 'application/json'})
    with HTTP.open(request, timeout=5) as response:
        return json.loads(response.read())


def state(url):
    return json.loads(get(url + '/api/state'))


def wait_for(check, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(.1)
    raise AssertionError('Timed out waiting for packaged beta state')


def expect_error(code, call, message):
    try:
        call()
    except HTTPError as error:
        assert error.code == code, error.code
        assert message in json.loads(error.read())['error']
    else:
        raise AssertionError(f'Expected HTTP {code}: {message}')


def send_telemetry(port):
    packet = bytearray(323)
    struct.pack_into('<iIfff', packet, 0, 1, 1, 7500, 900, 3800)
    struct.pack_into('<5i', packet, 212, 1368, 1, 470, 1, 6)
    struct.pack_into('<f', packet, 256, 21)
    packet[319] = 3
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.sendto(packet, ('127.0.0.1', port))


class ForeignApp(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'Other app stays running')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('zip', type=Path)
    parser.add_argument('--browser', type=Path, help='Headless Chromium executable for UI smoke')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args(argv)
    workspace = Path(tempfile.mkdtemp(prefix='APEX beta test \u00fc '))
    report = {'ok': False, 'archive': str(args.zip.resolve()),
              'sha256': hashlib.sha256(args.zip.read_bytes()).hexdigest(), 'checks': {}}
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(('PYTHON', 'PYINSTALLER', '_PYI'))}
    system = Path(os.environ.get('SystemRoot', 'C:/Windows'))
    env['PATH'] = str(system / 'System32') + os.pathsep + str(system)
    env['LOCALAPPDATA'] = str(workspace / 'User data')
    env['PYTHONNOUSERSITE'] = '1'
    assert shutil.which('python', path=env['PATH']) is None
    env['APEX_INVITE_BETA'] = '0'
    data = Path(env['LOCALAPPDATA']) / 'APEX Invite Beta'
    endpoint_file = data / 'launcher/endpoint.json'
    exe = workspace / 'Extracted download/APEX/Apex.exe'
    current = None
    foreign = ThreadingHTTPServer(('127.0.0.1', 0), ForeignApp)
    threading.Thread(target=foreign.serve_forever, daemon=True).start()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind(('127.0.0.1', 0))
        udp_port = udp.getsockname()[1]

    def run(*extra, timeout=40, expected=0):
        result = subprocess.run([str(exe), *map(str, extra)], cwd=workspace, env=env,
                                timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
        assert result.returncode == expected, f'Executable failed ({result.returncode}): {extra}'

    def start(port=None):
        overrides = ('--udp-port', port) if port is not None else ()
        run('--helper-only', '--port', foreign.server_port, *overrides)
        endpoint = json.loads(endpoint_file.read_text())
        url = f"http://127.0.0.1:{endpoint['port']}"
        health = json.loads(get(url + '/api/health'))
        assert health['instance_id'] == endpoint['instance_id']
        assert health['invite_beta'] is True
        assert health['udp_port'] == (5301 if port is None else port)
        assert endpoint['port'] != foreign.server_port
        return url, endpoint

    def stop():
        nonlocal current
        if current is None:
            return
        # Only this test's executable and nonce-verified helper are eligible.
        assert json.loads(get(current[0] + '/api/health'))['instance_id'] == current[1]['instance_id']
        processes = []
        for process in psutil.process_iter(['exe']):
            if process.info['exe'] and Path(process.info['exe']).resolve() == exe.resolve():
                processes.append(process)
        post(current[0], '/api/quit', {})
        _, alive = psutil.wait_procs(processes, timeout=10)
        assert not alive, 'Disposable test helper did not finish exiting'
        current = None

    try:
        with zipfile.ZipFile(args.zip) as archive:
            assert archive.testzip() is None
            names = archive.namelist()
            for notice in ('LICENSE', 'LICENSE.forza-painter', 'LICENSE.custom-importer',
                           'car-data-MIT.txt', 'VT323-OFL.txt'):
                assert f'APEX/licenses/{notice}' in names, notice
            assert 'APEX/TESTER-GUIDE.md' in names
            forbidden = ('/runtime/', '/.venv/', '/pwa.json', '/profiles.json', '.woff2', 'startup.lock',
                         'windows_ocr.ps1', 'fh6_runner', '/fixtures/', 'apex_studio_worker', '/tests/')
            assert not [name for name in names if any(part in name for part in forbidden)]
            assert all(not Path(name).is_absolute() and '..' not in Path(name).parts for name in names)
            archive.extractall(exe.parents[1])
        metadata = json.loads((exe.parent / 'build-info.json').read_text())
        for name, digest in metadata['files'].items():
            assert hashlib.sha256((exe.parent / name).read_bytes()).hexdigest() == digest, name
        report['checks']['archive_and_file_hashes'] = True
        probe = workspace / 'diagnostics.json'
        run('--diagnose-package', probe)
        diagnostic = json.loads(probe.read_text())
        assert diagnostic['ok'] and diagnostic['invite_beta']
        assert Path(diagnostic['data_dir']) == data
        report['diagnostics'] = diagnostic
        report['checks']['no_python_on_path'] = True
        current = start()
        assert state(current[0])['udp_port'] == 5301
        stop()
        # Bind a disposable listener so the helper sees a deterministic UDP conflict.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as occupied:
            occupied.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            occupied.bind(('127.0.0.1', 0))
            current = start(occupied.getsockname()[1])
            bound = wait_for(lambda: state(current[0]) if state(current[0])['status'] == 'error' else None)
            assert 'restart APEX with --udp-port' in bound['error'], bound['error']
            stop()
        report['checks']['udp_default_override_and_bind_guidance'] = True
        current = start(udp_port)
        url, initial = current
        assert state(url)['profiles'] == {} and state(url)['status'] == 'waiting'
        assert get(f'http://127.0.0.1:{foreign.server_port}/') == b'Other app stays running'
        report['checks']['fresh_data_and_busy_port'] = True
        for path in ('/', '/studio', '/api/game-reference', '/api/config', '/api/studio/projects',
                     '/guidance/tested-drift', '/fonts/VT323-Regular.ttf', '/icons/apex-mondwest-192.png'):
            assert get(url + path), path
        assert get(url + '/advanced') == get(url + '/')
        sw = get(url + '/sw.js').decode()
        for path in re.findall(r"'(/[^']+)'", re.search(r'const ASSETS = \[(.*?)\];', sw, re.S).group(1)):
            assert get(url + path), path
        report['checks']['ui_studio_and_offline_assets'] = True
        config = json.loads(get(url + '/api/config'))
        assert config['invite_beta'] is True and config['default_udp_port'] == 5301
        for path in ('/api/macro', '/api/recording', '/api/garage', '/api/errors', '/scans/sample.png',
                     '/api/studio/launch'):
            expect_error(403, lambda: get(url + path), 'unavailable')
        for path in ('/api/macro/enable', '/api/macro/stage', '/api/macro/scan', '/api/macro/apply',
                     '/api/macro/test', '/api/recording/restore', '/api/garage/save', '/api/drive-tune',
                     '/api/improve', '/api/studio/launch', '/api/studio/launch/cancel'):
            expect_error(403, lambda: post(url, path, {'enabled': True}), 'unavailable')
        job = workspace / 'Rejected Studio job'
        job.mkdir()
        run('--apex-studio-worker', job, expected=2)
        assert not list(job.iterdir())
        report['checks']['automation_denied_with_valid_token_and_direct_startup'] = True
        profile = dict(config['defaults'], name='Portable package test car', build_name='Saved package test',
                       suspension='race', front_arb=True, differential=True)
        manual = {'signature': 'manual', 'confirmed': True, 'profile': profile}
        expect_error(400, lambda: post(url, '/api/tune', {**manual, 'confirmed': False}), 'confirm')
        expect_error(403, lambda: post(url, '/api/tune', {**manual, 'signature': '1368:470:RWD:6'}), 'manual')
        sheet = post(url, '/api/tune', manual)
        assert sheet['style'] == 'road' and sheet['can_apply'] is False and 'tune_id' not in sheet
        assert [page['title'] for page in sheet['sections']] == [
            'Tires', 'Alignment', 'Anti-roll Bars', 'Springs', 'Damping', 'Differential']
        assert 'psi' in sheet['text'] and 'LOCKED OR UNCONFIRMED' in sheet['text']
        export = post(url, '/api/export', {'name': profile['name'], 'text': sheet['text']})
        assert get(url + export['url']).decode('utf-8') == sheet['text']
        saved = post(url, '/api/profiles', manual)['id']
        report['checks']['confirmed_manual_road_sheet_save_and_text_export'] = True
        project = post(url, '/api/studio/save', {'project': {
            'schema': 1, 'name': 'Portable package project', 'car': '', 'width': 256, 'height': 256, 'layers': []}})['id']
        assert start(udp_port)[1] == initial
        assert json.loads(get(url + '/api/studio/projects/' + project))['project']['name'] == 'Portable package project'
        report['checks']['warm_launch_reuses_helper'] = True
        if args.browser:
            subprocess.run(['node', str(ROOT / 'tests/smoke_apex_beta_browser.cjs'), str(args.browser),
                            url, str(udp_port), str(workspace)], check=True, timeout=65,
                           creationflags=subprocess.CREATE_NO_WINDOW)
            report['checks']['headless_drive_manual_studio_waiting_live_stale_demo'] = True
        else:
            send_telemetry(udp_port)
            wait_for(lambda: state(url)['status'] == 'live')
            assert state(url)['car']['car_id'] == 1368
            wait_for(lambda: state(url)['status'] == 'disconnected')
        report['checks']['waiting_live_stale_through_real_udp_receiver'] = True
        stop()
        # Moving the complete app simulates extracting an update into a different folder.
        moved = workspace / 'Moved app folder'
        exe.parent.rename(moved)
        exe = moved / 'Apex.exe'
        current = start(udp_port)
        assert current[1]['instance_id'] != initial['instance_id']
        assert saved in json.loads(get(current[0] + '/api/state'))['profiles']
        assert get(current[0] + export['url']).decode('utf-8') == sheet['text']
        assert json.loads(get(current[0] + '/api/studio/projects/' + project))['project']['name'] == 'Portable package project'
        report['checks']['data_survives_app_move_and_restart'] = True
        report['ok'] = True
    finally:
        stop()
        foreign.shutdown()
        foreign.server_close()
        destination = args.report or workspace / 'apex-package-validation.json'
        destination.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps({'ok': report['ok'], 'report': str(destination), 'test_folder': str(workspace),
                          'checks': report['checks']}, indent=2))


if __name__ == '__main__':
    main()
