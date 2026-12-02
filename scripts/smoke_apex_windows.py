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
import subprocess
import threading
import time
import urllib.request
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
    args = parser.parse_args(argv)
    workspace = ROOT / 'runtime' / ('APEX portable test ' + uuid.uuid4().hex[:8] + ' \u00fc')
    workspace.mkdir(parents=True)
    report = {'ok': False, 'archive': str(args.zip.resolve()),
              'sha256': hashlib.sha256(args.zip.read_bytes()).hexdigest(), 'checks': {}}
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(('PYTHON', 'PYINSTALLER', '_PYI'))}
    system = Path(os.environ.get('SystemRoot', 'C:/Windows'))
    env['PATH'] = str(system / 'System32') + os.pathsep + str(system)
    env['LOCALAPPDATA'] = str(workspace / 'User data')
    env['PYTHONNOUSERSITE'] = '1'
    assert shutil.which('python', path=env['PATH']) is None
    data = Path(env['LOCALAPPDATA']) / 'APEX'
    endpoint_file = data / 'launcher/endpoint.json'
    exe = workspace / 'Extracted download/APEX/Apex.exe'
    current = None
    foreign = ThreadingHTTPServer(('127.0.0.1', 0), ForeignApp)
    threading.Thread(target=foreign.serve_forever, daemon=True).start()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.bind(('127.0.0.1', 0))
        udp_port = udp.getsockname()[1]

    def run(*extra, timeout=40):
        result = subprocess.run([str(exe), *map(str, extra)], cwd=workspace, env=env,
                                timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
        assert result.returncode == 0, f'Executable failed ({result.returncode}): {extra}'

    def start():
        run('--helper-only', '--port', foreign.server_port, '--udp-port', udp_port)
        endpoint = json.loads(endpoint_file.read_text())
        url = f"http://127.0.0.1:{endpoint['port']}"
        health = json.loads(get(url + '/api/health'))
        assert health['instance_id'] == endpoint['instance_id']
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
            forbidden = ('/runtime/', '/.venv/', '/pwa.json', '/profiles.json', '.woff2', 'startup.lock')
            assert not [name for name in names if any(part in name for part in forbidden)]
            assert all(not Path(name).is_absolute() and '..' not in Path(name).parts for name in names)
            archive.extractall(exe.parents[1])
        metadata = json.loads((exe.parent / 'build-info.json').read_text())
        for name, digest in metadata['files'].items():
            assert hashlib.sha256((exe.parent / name).read_bytes()).hexdigest() == digest, name
        report['checks']['archive_and_file_hashes'] = True
        probe = workspace / 'diagnostics.json'
        run('--diagnose-package', probe, '--ocr', timeout=60)
        diagnostic = json.loads(probe.read_text())
        assert diagnostic['ok'] and diagnostic['frozen']
        assert Path(diagnostic['data_dir']) == data
        report['diagnostics'] = diagnostic
        report['checks']['no_python_on_path'] = True
        current = start()
        url, initial = current
        assert json.loads(get(url + '/api/state'))['profiles'] == {}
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
        saved = post(url, '/api/profiles', {'signature': 'manual', 'profile': {
            'name': 'Portable package test car', 'build_name': 'Saved package test'}})['id']
        project = post(url, '/api/studio/save', {'project': {
            'schema': 1, 'name': 'Portable package project', 'car': '', 'width': 256, 'height': 256, 'layers': []}})['id']
        assert start()[1] == initial
        report['checks']['warm_launch_reuses_helper'] = True
        # Run the actual isolated worker, cancelled before discovery or any game access.
        job = workspace / 'Cancelled Studio job'
        job.mkdir()
        (job / 'request.json').write_text(json.dumps({'template_count': 5}))
        (job / 'cancel.request').touch()
        run('--apex-studio-worker', job)
        assert json.loads((job / 'status.json').read_text())['phase'] == 'cancelled'
        report['checks']['studio_worker_dispatch_and_safe_cancel'] = True
        stop()
        # Moving the complete app simulates extracting an update into a different folder.
        moved = workspace / 'Moved app folder'
        exe.parent.rename(moved)
        exe = moved / 'Apex.exe'
        current = start()
        assert current[1]['instance_id'] != initial['instance_id']
        assert saved in json.loads(get(current[0] + '/api/state'))['profiles']
        assert json.loads(get(current[0] + '/api/studio/projects/' + project))['project']['name'] == 'Portable package project'
        report['checks']['data_survives_app_move_and_restart'] = True
        report['ok'] = True
    finally:
        stop()
        foreign.shutdown()
        foreign.server_close()
        destination = ROOT / 'runtime/apex-package-validation.json'
        destination.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps({'ok': report['ok'], 'report': str(destination), 'test_folder': str(workspace),
                          'checks': report['checks']}, indent=2))


if __name__ == '__main__':
    main()
