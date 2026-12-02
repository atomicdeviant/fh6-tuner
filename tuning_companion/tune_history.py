"""Append-only local tune snapshots. Only verified readings become current."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import time

from .screen_reader import PAGE_NAMES, clean
from .car_identity import same_car_name, car_name_key, recorded_car_matches


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()[:32]


def validate_snapshot(bundle):
    if not bundle.get('complete') or len(bundle.get('pages', [])) != 9 or {p['page'] for p in bundle['pages']} != set(PAGE_NAMES):
        raise ValueError('A complete nine-tab recording is required for tune history.')
    if not isinstance(bundle.get('car_name'), str) or not bundle['car_name'].strip() or not isinstance(bundle.get('pi'), int):
        raise ValueError('The recorded car is missing.')
    seen = set()
    for page in bundle['pages']:
        if not same_car_name(page['car_name'], bundle['car_name']) or page['pi'] != bundle['pi']:
            raise ValueError('The recorded pages belong to different cars.')
        for field in page['fields']:
            if field['id'] in seen or not field['id'].startswith(page['page'] + '.'):
                raise ValueError('Duplicate or misplaced tuning control.')
            seen.add(field['id'])
            value = field['value']
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                raise ValueError('Invalid recorded value.')
            if not isinstance(field['unit'], str) or not isinstance(field['decimals'], int) or not 0 <= field['decimals'] <= 6:
                raise ValueError('Invalid tuning units or precision.')
    if not any(f['value'] is not None for p in bundle['pages'] for f in p['fields']):
        raise ValueError('No numeric settings were recorded.')


def layout(bundle):
    return sorted((f['id'], f['unit'], f['decimals'], f['value'] is not None)
                  for p in bundle['pages'] for f in p['fields'])


def parts(bundle):
    build = bundle.get('installed_build')
    if build and build.get('complete'):
        return sorted((p['category'], p['name']) for p in build['parts'])
    return None


def build_key(bundle):
    signature = (bundle.get('identity') or [None])[0]
    return digest([clean(bundle['car_name']), bundle['pi'], signature, layout(bundle), parts(bundle)])


def mod_versions(entries):
    """Five most recently used distinct verified maps; base evidence stays saved."""
    versions, current, bases, last_order = {}, None, [], {}
    for index, (entry, snapshot) in enumerate(reversed(entries)):
        if entry['kind'] == 'interrupted':
            continue
        signature = (snapshot.get('identity') or [None])[0]
        readings = sorted((f['id'], f['value'], f['unit'], f['decimals'])
                          for p in snapshot['pages'] for f in p['fields'])
        key = digest([entry['pi'], signature, readings, parts(snapshot)])
        if key not in versions:
            versions[key] = {**entry, 'version':len(versions) + 1, 'signature':signature}
        current = versions[key]
        current['last_used'] = entry['created']
        last_order[current['id']] = index
        if entry['kind'] == 'base':
            bases.append(current)
    recent = sorted(versions.values(), key=lambda entry: (entry['last_used'], last_order[entry['id']]), reverse=True)[:5]
    base = next((entry for entry in reversed(bases) if current and entry['build_key'] == current['build_key']), None)
    return {'mod_versions':recent, 'current_mod':current, 'base_mod':base}


def restore_tune(entry, current, drivetrain):
    saved = entry['snapshot']
    validate_snapshot(current)
    validate_snapshot(saved)
    if entry['kind'] == 'interrupted':
        raise ValueError('An interrupted operation cannot be restored.')
    if not same_car_name(saved['car_name'], current['car_name']) or saved['pi'] != current['pi']:
        raise ValueError('Record this car and build before restoring its tune.')
    old_identity, new_identity = saved.get('identity'), current.get('identity')
    if old_identity and new_identity and old_identity[0] != new_identity[0]:
        raise ValueError('This saved tune belongs to another car or drivetrain.')
    if layout(saved) != layout(current):
        raise ValueError('The available controls or units changed. Restore needs the same build and units.')
    if parts(saved) is not None and parts(saved) != parts(current):
        raise ValueError('Record the installed parts for this build before restoring this tune.')
    current_fields = {f['id']: f for p in current['pages'] for f in p['fields']}
    settings = [{**{k: f[k] for k in ('id', 'label', 'value', 'unit', 'decimals')},
                 'page': p['title'], 'recorded': current_fields[f['id']]['value']}
                for p in saved['pages'] for f in p['fields'] if f['value'] is not None]
    metadata = entry['context']
    return {'source': 'recording', 'recording_id': current['id'], 'history_entry_id': entry['id'],
            'label': 'Restore ' + entry['label'], 'style': metadata.get('mode'), 'style_name': 'Restore',
            'profile': {'name': current['car_name'], 'build_name': entry['label'], 'drivetrain': drivetrain},
            'settings': settings, 'numeric_targets': {f['id']: {'value': f['value'], 'unit': f['unit']} for f in settings},
            'sections': [], 'slider_status': {}, 'warnings': [], 'diagnosis': None,
            'dials': metadata.get('dials', {}), 'restore_context': metadata,
            'can_apply': True, 'signature': current['identity'][0]}


class TuneHistory:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS entries (
                id TEXT PRIMARY KEY, event_key TEXT UNIQUE NOT NULL, car_key TEXT NOT NULL,
                build_key TEXT NOT NULL, car_name TEXT NOT NULL, pi INTEGER NOT NULL,
                created REAL NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL,
                settings_count INTEGER NOT NULL, context TEXT NOT NULL, snapshot TEXT NOT NULL)''')
            db.execute('CREATE INDEX IF NOT EXISTS entries_car ON entries(car_key, created)')
            db.execute('CREATE TABLE IF NOT EXISTS inventories (signature TEXT PRIMARY KEY, recorded REAL NOT NULL, snapshot TEXT NOT NULL)')

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, bundle, event_key, kind='recorded', context=None, created=None):
        validate_snapshot(bundle)
        if kind not in ('recorded', 'applied', 'interrupted'):
            raise ValueError('Unknown history event.')
        metadata = deepcopy(context or {})
        key = build_key(bundle)
        ident = digest(event_key)
        stamp = created if created is not None else bundle.get('scanned_at', time.time())
        if not isinstance(stamp, (int, float)) or not math.isfinite(stamp):
            raise ValueError('Invalid history timestamp.')
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM entries WHERE event_key=?', (event_key,)).fetchone():
                return ident
            if kind == 'recorded' and not db.execute('SELECT 1 FROM entries WHERE build_key=? AND kind != ?', (key, 'interrupted')).fetchone():
                kind = 'base'
            label = {'base': 'Base map', 'recorded': 'Recorded settings', 'applied': metadata.get('style_name') or 'Verified tune',
                     'interrupted': 'Interrupted launch'}[kind]
            if kind == 'applied' and metadata.get('restore_of'):
                label = 'Restored ' + metadata.get('restore_label', 'saved tune')
            count = sum(f['value'] is not None for p in bundle['pages'] for f in p['fields'])
            db.execute('INSERT INTO entries VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                       (ident, event_key, digest(clean(bundle['car_name'])), key, bundle['car_name'], bundle['pi'],
                        stamp, kind, label, count, json.dumps(metadata, allow_nan=False), json.dumps(bundle, allow_nan=False)))
        return ident

    def get(self, ident):
        with self.connection() as db:
            row = db.execute('SELECT * FROM entries WHERE id=?', (ident,)).fetchone()
        if row is None:
            raise ValueError('Saved tune not found.')
        result = dict(row)
        result['context'] = json.loads(result['context'])
        result['snapshot'] = json.loads(result['snapshot'])
        return result

    def latest_for_car(self, car):
        """Find saved context without turning an unbound capture into verification."""
        with self.connection() as db:
            rows = db.execute("SELECT id,snapshot FROM entries WHERE pi=? AND kind!='interrupted' ORDER BY created DESC,rowid DESC", (car['pi'],)).fetchall()
        for row in rows:
            snapshot = json.loads(row['snapshot'])
            if recorded_car_matches(snapshot, car):
                validate_snapshot(snapshot)
                if not snapshot.get('identity'):
                    snapshot['context_signature'] = car['signature']
                return snapshot
        return None

    def save_parts(self, build):
        identity = (build or {}).get('identity')
        if not identity or len(identity) != 3 or identity[2] != build.get('pi'):
            return
        with self.connection() as db:
            db.execute('INSERT INTO inventories VALUES (?,?,?) ON CONFLICT(signature) DO UPDATE SET recorded=excluded.recorded,snapshot=excluded.snapshot WHERE excluded.recorded>=inventories.recorded',
                       (identity[0], build['scanned_at'], json.dumps(build, allow_nan=False)))
            db.execute('DELETE FROM inventories WHERE signature NOT IN (SELECT signature FROM inventories ORDER BY recorded DESC LIMIT 500)')

    def parts_for_car(self, car):
        # Display context only. This never attaches old parts to a fresh tune.
        candidates = []
        with self.connection() as db:
            row = db.execute('SELECT snapshot FROM inventories WHERE signature=?', (car['signature'],)).fetchone()
            if row:
                candidates.append(json.loads(row['snapshot']))
            rows = db.execute("SELECT snapshot FROM entries WHERE pi=? AND kind!='interrupted' ORDER BY created DESC,rowid DESC", (car['pi'],)).fetchall()
        for row in rows:
            candidate = json.loads(row['snapshot']).get('installed_build')
            if candidate:
                candidates.append(candidate)
        matching = [b for b in candidates if recorded_car_matches(b, car)]
        if matching:
            return {**max(matching, key=lambda b: b.get('scanned_at', 0)),
                    'restored': True, 'context_signature': car['signature']}
        return None

    def feel_context(self, recording, current=None):
        """Recognize saved requests; never infer feel scores from car telemetry."""
        key = build_key(recording)
        def readings(bundle):
            return sorted((f['id'], f['value'], f['unit']) for page in bundle['pages'] for f in page['fields'])
        verified = bool(current and current.get('complete') and current['id'] == recording['id']
                        and build_key(current) == key)
        result = {'key': key, 'baseline_id': recording['id'], 'saved': None,
                  'at_baseline': verified and readings(current) == readings(recording),
                  'current_mode': None, 'current_dials': None}
        with self.connection() as db:
            rows = db.execute("SELECT context,snapshot FROM entries WHERE build_key=? AND kind='applied' ORDER BY created DESC,rowid DESC", (key,)).fetchall()
        for row in rows:
            context, snapshot = json.loads(row['context']), json.loads(row['snapshot'])
            if snapshot['id'] != recording['id'] or context.get('restore_of') or not context.get('dials'):
                continue
            result['saved'] = {'mode': context.get('mode'), 'dials': context['dials']}
            # Older rules included hidden mode offsets. Their saved requests
            # can be restored, but cannot stand in for today's current marker.
            if verified and context.get('rules_version') == 2 and context.get('feel_positions_valid') is True and readings(current) == readings(snapshot):
                result.update(current_mode=context.get('mode'), current_dials=context['dials'])
            break
        return result

    def summary(self):
        with self.connection() as db:
            rows = db.execute('SELECT id,car_key,build_key,car_name,pi,created,kind,label,settings_count,context,snapshot FROM entries ORDER BY created DESC,rowid DESC').fetchall()
        cars, snapshots = {}, {}
        for row in rows:
            item = dict(row)
            snapshot = json.loads(item.pop('snapshot'))
            item['context'] = json.loads(item['context'])
            item['car_key'] = digest(car_name_key(item['car_name']))
            car = cars.setdefault(item['car_key'], {'id': item['car_key'], 'name': item['car_name'], 'current_id': None,
                                                   'needs_scan': False, 'entries': []})
            if car['current_id'] is None:
                if item['kind'] != 'interrupted': car['current_id'] = item['id']
                elif item['context'].get('uncertain'): car['needs_scan'] = True
            car['entries'].append(item)
            snapshots.setdefault(item['car_key'], []).append((item, snapshot))
        for key, car in cars.items():
            car.update(mod_versions(snapshots[key]))
        return {'cars': list(cars.values()), 'revision': digest([(r['id'], r['created']) for r in rows])}

    def import_reports(self, folder):
        """Recover existing readings once by stable event IDs, oldest first."""
        events = []
        for path in Path(folder).glob('*-compiled.json'):
            try:
                if path.stat().st_size > 2_000_000: continue
                report = json.loads(path.read_text(encoding='utf-8'))
                status = report.get('status')
                before, after = report.get('before'), report.get('after')
                if before and status in ('verified', 'partial', 'error', 'stopped'):
                    events.append((before.get('scanned_at', 0), before, 'scan:' + before['id'], 'recorded', {}))
                if status in ('scanned', 'verified') and after:
                    event = ('scan:' + after['id']) if status == 'scanned' else ('apply:' + path.name.split('-')[0])
                    events.append((after.get('scanned_at', 0), after, event, 'recorded' if status == 'scanned' else 'applied', report.get('tune_context') or {}))
                elif before and status in ('partial', 'error', 'stopped'):
                    events.append((path.stat().st_mtime, before, 'failed:' + path.name.split('-')[0], 'interrupted',
                                   {'error': report.get('error', ''), 'uncertain': status == 'partial'}))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
        for stamp, bundle, event, kind, metadata in sorted(events, key=lambda x: x[0]):
            try: self.save(bundle, event, kind, metadata, stamp)
            except (ValueError, KeyError, TypeError, AttributeError): continue
