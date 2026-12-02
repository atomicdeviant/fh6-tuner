"""Launch jobs run in a separate painter process, never in the tuning helper."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import uuid
from .app_runtime import child_command, child_environment


def validate_launch(body):
    count = body.get('template_count')
    payload = body.get('geometry')
    preparing = body.get('prepare_template') is True
    if preparing:
        from .studio_prepare import capacity
        if not isinstance(payload, dict) or not isinstance(payload.get('shapes'), list):
            raise ValueError('Supply the current artwork for template preparation.')
        count = capacity(len(payload['shapes']))
    if type(count) is not int or not 5 <= count <= 3000:
        raise ValueError('Enter the exact template count, from 5 to 3,000 layers.')
    if not preparing and body.get('template_ready') is not True:
        raise ValueError('Prepare and open an ungrouped plain-circle template first.')
    if not isinstance(payload, dict) or payload.get('format') != 'fh6_text_typecode_v1':
        raise ValueError('Unsupported Studio export format.')
    shapes = payload.get('shapes')
    if not isinstance(shapes, list) or not 1 <= len(shapes) <= count:
        raise ValueError('The template must fit every artwork shape.')
    for i, shape in enumerate(shapes):
        if not isinstance(shape, dict) or shape.get('type') != 1048677:
            raise ValueError('Studio launch currently supports exported rectangle geometry.')
        data, color = shape.get('data'), shape.get('color')
        if (not isinstance(data, list) or len(data) != 7
            or any(type(n) not in (int, float) or not math.isfinite(n) or abs(n) > 30000 for n in data)
            or data[2] <= 0 or data[3] <= 0 or data[5] != 0
            or data[6] != 0 or shape.get("mask", False) is not False
            or not isinstance(color, list) or len(color) != 4
            or any(type(n) is not int or not 0 <= n <= 255 for n in color)):
            raise ValueError('Invalid exported shape. Refresh Studio and export without boundary masks.')
    # Whitelist the source format; do not let arbitrary metadata change interpretation.
    clean=[{'type':1048677,'data':s['data'],'color':s['color'],'mask':False} for i,s in enumerate(shapes)]
    return count, {'format':'fh6_text_typecode_v1', 'coordinate_model':'forza_painter_text_trace_v1', 'shapes':clean}


class StudioLaunch:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.lock = threading.Lock()
        self.process = None
        self.job = None
        self.log = None
        self.layer_cost = {}
        if self.folder.exists():
            previous=sorted(self.folder.glob('*/request.json'),key=lambda p:p.stat().st_mtime,reverse=True)
            if previous:
                self.job=previous[0].parent
                self.layer_cost=self.read_layer_cost(self.job)

    @staticmethod
    def read_layer_cost(job):
        try:
            request=json.loads((job/'request.json').read_text(encoding='utf-8'))
            artwork=request.get('artwork_count')
            if artwork is None:
                artwork=len(json.loads((job/'geometry.json').read_text(encoding='utf-8'))['shapes'])
            total=request['template_count']
            if type(artwork) is not int or type(total) is not int or not 1 <= artwork <= total <= 3000:
                return {}
            return {'artwork_count':artwork, 'vinyl_layer_count':total, 'unused_layer_count':total-artwork}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def snapshot(self):
        with self.lock:
            if self.job is None:
                return {'phase':'idle', 'message':'Ready to launch a prepared vinyl group.', 'active':False}
            path = self.job / 'status.json'
            try:
                status = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                status = {'phase':'starting', 'message':'Starting painter worker…'}
            active = self.process is not None and self.process.poll() is None
            if self.process is None and status.get('phase') not in ('done','failed','cancelled'):
                active=True
                status['message']='A previous launch may still be running. '+status.get('message','')
            elif not active and status.get('phase') not in ('done','failed','cancelled'):
                status = {'phase':'failed', 'message':'Painter worker stopped unexpectedly. Keep the editor unchanged and inspect the job backup/log before retrying.'}
            if not active and self.log:
                self.log.close(); self.log = None
            return {**status, **self.layer_cost, 'active':active, 'job_id':self.job.name, 'diagnostics':str(self.job)}

    def start(self, body):
        count, payload = validate_launch(body)
        if self.snapshot().get('active'):
            raise ValueError('A Studio launch is already running or awaiting recovery. Check its diagnostics before retrying.')
        with self.lock:
            if self.process is not None and self.process.poll() is None:
                raise ValueError('A Studio launch is already running.')
            if self.log:
                self.log.close()
            job = self.folder / uuid.uuid4().hex
            job.mkdir(parents=True)
            (job / 'geometry.json').write_text(json.dumps(payload, allow_nan=False), encoding='utf-8')
            (job / 'request.json').write_text(json.dumps({'template_count':count, 'artwork_count':len(payload['shapes']),
                'prepare_template':body.get('prepare_template') is True,
                'prepare_only':body.get('prepare_template') is True and body.get('prepare_only') is True}), encoding='utf-8')
            root = Path(__file__).resolve().parents[1]
            self.log = (job / 'worker.log').open('w', encoding='utf-8')
            try:
                self.process = subprocess.Popen(child_command('studio-worker', root) + [str(job.resolve())],
                    cwd=root, env=child_environment(), stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                self.job = job
                self.layer_cost=self.read_layer_cost(job)
            except Exception:
                self.log.close(); self.log=None
                raise
        return self.snapshot()

    def cancel(self):
        with self.lock:
            if self.job and (self.process is None or self.process.poll() is None):
                (self.job / 'cancel.request').touch()
        return {'message':'Cancellation requested. If writing has started, it will finish verification or recovery first.'}

    def close(self):
        # Never terminate a worker while it may be writing game memory.
        self.cancel()
        if self.log:
            self.log.close(); self.log=None
