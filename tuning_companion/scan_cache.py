"""Bounded disposable scan evidence; numeric reports are archived before removal."""
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import time


MAX_BYTES = 256 * 1024 * 1024
MAX_SESSIONS = 3
MAX_AGE = 7 * 24 * 60 * 60
PAGE = r'(?:tires|gearing|alignment|arb|springs|damping|aero|brakes|differential)'
OWNED = re.compile(r'[a-f0-9]{32}-(?:(?:initial|working|verified|failed|part-\d{3}|' + PAGE +
                   r'(?:-(?:scan|updated|done))?)\.png|(?:compiled|report|build|failed-ocr|upgrade-ocr|' + PAGE + r')\.json)')


def scan_references(value):
    """Only explicit scan URLs may pin evidence, never arbitrary filesystem paths."""
    result = set()
    if isinstance(value, dict):
        for item in value.values(): result.update(scan_references(item))
    elif isinstance(value, (list, tuple)):
        for item in value: result.update(scan_references(item))
    elif isinstance(value, str) and value.startswith('/scans/'):
        name = value[len('/scans/'):]
        if OWNED.fullmatch(name): result.add(name)
    return result


class ScanCache:
    def __init__(self, folder, database, *, max_bytes=MAX_BYTES, max_sessions=MAX_SESSIONS, max_age=MAX_AGE):
        self.folder, self.database = Path(folder).absolute(), Path(database).absolute()
        self.max_bytes, self.max_sessions, self.max_age = max_bytes, max_sessions, max_age

    def _safe(self, path):
        return (path.parent == self.folder and path.resolve().parent == self.folder
                and not path.is_symlink() and path.is_file())

    def prune(self, protected=(), *, now=None):
        """Call only at startup or under the controller lock after an operation.

        Current screenshots take priority over the budget. Unknown files and
        links are never removed. No traversal or recursive deletion is used.
        """
        now = time.time() if now is None else now
        if self.folder.resolve() != self.folder or self.folder.is_symlink():
            raise OSError('Scan cleanup refuses a redirected folder.')
        files = []
        for path in self.folder.glob('*'):
            if OWNED.fullmatch(path.name) and self._safe(path):
                stat = path.stat()
                files.append((path, stat.st_size, stat.st_mtime))
        total = sum(size for _, size, _ in files)
        protected = set(protected)
        sessions = {}
        for path, _, stamp in files:
            ident = path.name[:32]
            sessions[ident] = max(stamp, sessions.get(ident, 0))
        recent = {ident for ident, stamp in sorted(sessions.items(), key=lambda p: p[1], reverse=True)[:self.max_sessions]
                  if now - stamp <= self.max_age}
        remove = {p.name for p, _, _ in files if p.name[:32] not in recent and p.name not in protected}
        remaining = total - sum(size for p, size, _ in files if p.name in remove)
        # Evict entire old sessions first, keeping references still used by the UI.
        for ident, _ in sorted(sessions.items(), key=lambda p: p[1]):
            if remaining <= self.max_bytes: break
            for path, size, _ in files:
                if path.name[:32] == ident and path.name not in protected and path.name not in remove:
                    remove.add(path.name)
                    remaining -= size
        if not remove:
            return self._result(total, total, len(files), 0, 0, [])

        # Commit small numeric/OCR records before deleting their cache copies.
        # This table contains JSON only, never images. Existing tune tables and
        # immutable base maps are not modified.
        archived, errors = 0, []
        reports = [p for p, _, _ in files if p.name in remove and p.suffix == '.json']
        if reports:
            if self.database.resolve() != self.database or self.database.is_symlink():
                raise OSError('Scan cleanup refuses a redirected history database.')
            with closing(sqlite3.connect(self.database, timeout=5)) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS capture_reports (name TEXT PRIMARY KEY, payload TEXT NOT NULL)')
                for path in reports:
                    try:
                        if not self._safe(path) or path.stat().st_size > 4 * 1024 * 1024:
                            raise ValueError('Report is not a small local JSON file')
                        payload = json.dumps(json.loads(path.read_text(encoding='utf-8')), separators=(',', ':'), allow_nan=False)
                        db.execute('INSERT INTO capture_reports VALUES (?,?) ON CONFLICT(name) DO UPDATE SET payload=excluded.payload',
                                   (path.name, payload))
                        archived += 1
                    except (OSError, ValueError) as exc:
                        # Keep all evidence for an unreadable report for investigation.
                        remove = {name for name in remove if name[:32] != path.name[:32]}
                        errors.append(f'{path.name}: {exc}')
        deleted, freed = 0, 0
        for path, size, _ in files:
            if path.name not in remove: continue
            try:
                if not self._safe(path): continue
                path.unlink()
                deleted += 1
                freed += size
            except OSError as exc:
                errors.append(f'{path.name}: {exc}')
        return self._result(total, total - freed, len(files) - deleted, deleted, archived, errors)

    def _result(self, before, remaining, count, deleted, archived, errors):
        return {'before_bytes': before, 'bytes': remaining, 'files': count, 'removed_files': deleted,
                'freed_bytes': before - remaining, 'archived_reports': archived, 'limit_bytes': self.max_bytes,
                'over_budget': remaining > self.max_bytes, 'errors': errors,
                'policy': '3 recent sessions, up to 7 days and 256 MiB; current evidence is protected.'}
