"""Local, durable review reports. Exports contain evidence, never API tokens."""
from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
import zipfile


class ErrorLog:
    def __init__(self, folder, *, max_evidence_bytes=256 * 1024 * 1024, max_evidence_reports=50):
        self.folder = Path(folder)
        self.lock = threading.RLock()
        self.max_evidence_bytes = max_evidence_bytes
        self.max_evidence_reports = max_evidence_reports

    def directory(self, ident):
        if not re.fullmatch(r'[a-f0-9]{32}', ident):
            raise ValueError('Invalid error report ID.')
        return self.folder / ident

    def save(self, ident, report, attachments=()):
        with self.lock:
            folder = self.directory(ident)
            if (folder / 'report.json').exists(): return ident
            folder.mkdir(parents=True, exist_ok=True)
            saved = deepcopy(report)
            saved.update(id=ident, schema_version=1, created=report.get('created', time.time()))
            saved['attachments'] = []
            for name, source, role in attachments:
                if not re.fullmatch(r'[a-z0-9-]+\.(png|jpg|json)', name):
                    raise ValueError('Invalid evidence filename.')
                source = Path(source)
                if source.is_file():
                    shutil.copyfile(source, folder / name)
                    saved['attachments'].append({'name': name, 'role': role,
                                                  'url': f'/api/errors/{ident}/{name}'})
            # Publish only after all evidence has been copied out of working files.
            temporary = folder / 'report.tmp'
            temporary.write_text(json.dumps(saved, indent=2, allow_nan=False), encoding='utf-8')
            temporary.replace(folder / 'report.json')
            self.prune_evidence()
            return ident

    def prune_evidence(self):
        """Keep compact logs, but limit the screenshots attached to older errors."""
        with self.lock:
            root = self.folder.absolute()
            if root.resolve() != root or root.is_symlink():
                raise OSError('Error cleanup refuses a redirected folder.')
            used, kept = 0, 0
            for item in self.summary()['reports']:
                folder = self.directory(item['id']).absolute()
                report_path = folder / 'report.json'
                if folder.resolve() != folder or report_path.is_symlink(): continue
                report = self.get(item['id'])
                attachments = report['attachments']
                def local_file(attachment):
                    name = attachment['name']
                    if not re.fullmatch(r'[a-z0-9-]+\.(png|jpg|json)', name): return None
                    path = folder / name
                    return path if not path.is_symlink() and path.resolve().parent == folder and path.is_file() else None
                paths = [path for a in attachments if (path := local_file(a)) is not None]
                size = sum(path.stat().st_size for path in paths)
                if paths:
                    # Preserve the latest error even if one unusually large capture exceeds the limit.
                    if kept == 0 or kept < self.max_evidence_reports and used + size <= self.max_evidence_bytes:
                        kept += 1
                        used += size
                        continue
                    report.update(attachments=[], evidence_expired=True, expired_attachments=attachments)
                    temporary = folder / 'report.tmp'
                    temporary.write_text(json.dumps(report, indent=2, allow_nan=False), encoding='utf-8')
                    temporary.replace(report_path)
                # Retired file names remain in the report so a failed unlink is retried later.
                for attachment in report.get('expired_attachments', []):
                    path = local_file(attachment)
                    if path is not None: path.unlink(missing_ok=True)

    def get(self, ident):
        with self.lock:
            return json.loads((self.directory(ident) / 'report.json').read_text(encoding='utf-8'))

    def summary(self):
        with self.lock:
            reports = []
            for file in self.folder.glob('*/report.json'):
                try:
                    item = self.get(file.parent.name)
                    reports.append({key: item.get(key) for key in (
                        'id','created','error_name','message','action','record_mode','phase','page',
                        'car_name','pi','changed','attachments','legacy','evidence_expired')})
                except (OSError, ValueError, KeyError): continue
            reports.sort(key=lambda r: r['created'], reverse=True)
            return {'reports': reports, 'revision': len(reports)}

    def attachment(self, ident, name):
        report = self.get(ident)
        if name not in {a['name'] for a in report['attachments']}:
            raise ValueError('Evidence not found.')
        return self.directory(ident) / name

    def export(self, ident=None):
        """Use a bounded memory spool for large collections of screenshots."""
        archive = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)
        try:
            with self.lock, zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
                ids = [ident] if ident else [r['id'] for r in self.summary()['reports']]
                for report_id in ids:
                    report = self.get(report_id)
                    folder = self.directory(report_id)
                    output.write(folder / 'report.json', f'{report_id}/report.json')
                    for attachment in report['attachments']:
                        output.write(self.attachment(report_id, attachment['name']), f"{report_id}/{attachment['name']}")
                output.writestr('README.txt', 'APEX review reports\nEach folder contains report.json and retained screenshots.\nScreenshots are limited to the latest 50 errors and 256 MiB; the newest error is always retained. Older logs remain with evidence_expired marked.\nAutomatic captures use the game window only. Last verified and user-supplied images are labeled separately.\nNo credentials, API tokens or executable files are included.\n')
            archive.seek(0)
            return archive
        except Exception:
            archive.close()
            raise

    def import_reports(self, scans):
        """Older reports did not always retain the failed frame. Label this honestly."""
        scans = Path(scans)
        for file in scans.glob('*-compiled.json'):
            ident = file.name.split('-')[0]
            if not re.fullmatch(r'[a-f0-9]{32}', ident) or (self.directory(ident) / 'report.json').exists(): continue
            try:
                old = json.loads(file.read_text(encoding='utf-8'))
                if old.get('status') not in ('error','stopped','partial'): continue
                car = old.get('after') or old.get('before') or {}
                failed = scans / f'{ident}-failed.png'
                images = [('failed.png', failed, 'failed frame')] if failed.exists() else []
                images += [('last-verified.png', scans / f'{ident}-verified.png', 'last verified frame, may precede the error')]
                self.save(ident, {'created': file.stat().st_mtime, 'error_name': 'PreviousOperationError',
                    'message': old.get('error','Operation stopped.'), 'action': 'apply' if old.get('before') else 'scan',
                    'record_mode': None, 'phase': old['status'], 'page': None, 'car_name': car.get('car_name'),
                    'pi': car.get('pi'), 'changed': old['status']=='partial', 'legacy': True, 'operation': old,
                    'evidence_note': 'Imported older report. The failed screenshot may not have been retained.'}, images)
            except (OSError, ValueError, KeyError): continue
