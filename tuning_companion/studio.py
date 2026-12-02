"""Isolated, versioned storage for editable APEX Studio projects."""
from datetime import datetime, timezone
from contextlib import contextmanager
import json
import math
from pathlib import Path
import re
import sqlite3
import uuid

MAX_LAYERS = 3000
HISTORY_LIMIT = 10


def validate_project(value):
    if not isinstance(value, dict) or value.get('schema') != 1:
        raise ValueError('Unsupported Studio project format.')
    result = {'schema': 1}
    for key, limit in [('name', 100), ('car', 160)]:
        text = value.get(key, '')
        if not isinstance(text, str) or len(text) > limit:
            raise ValueError(f'Invalid project {key}.')
        result[key] = text.strip()
    if not result['name']:
        raise ValueError('Give your project a name.')
    for key in ('width', 'height'):
        n = value.get(key)
        if type(n) is not int or not 16 <= n <= 2048:
            raise ValueError('Canvas dimensions must be 16 to 2048 pixels.')
        result[key] = n
    layers = value.get('layers')
    if not isinstance(layers, list) or len(layers) > MAX_LAYERS:
        raise ValueError(f'Projects support up to {MAX_LAYERS} drawable layers.')
    seen = set()
    result['layers'] = []
    for layer in layers:
        if not isinstance(layer, dict) or layer.get('kind') not in ('rectangle', 'text', 'artwork', 'primitive'):
            raise ValueError('Unsupported Studio layer kind.')
        ident = layer.get('id')
        if not isinstance(ident, str) or not re.fullmatch(r'[a-zA-Z0-9-]{1,64}', ident) or ident in seen:
            raise ValueError('Invalid or duplicate layer ID.')
        seen.add(ident)
        clean = {'id': ident, 'kind': layer['kind']}
        name = layer.get('name', 'Rectangle')
        if not isinstance(name, str) or len(name) > 100:
            raise ValueError('Invalid layer name.')
        clean['name'] = name
        for key in ('x', 'y', 'width', 'height', 'rotation', 'opacity'):
            n = layer.get(key)
            if type(n) not in (int, float) or not math.isfinite(n) or abs(n) > 10000:
                raise ValueError(f'Invalid layer {key}.')
            clean[key] = n
        if clean['width'] < 1 or clean['height'] < 1 or not 0 <= clean['opacity'] <= 1:
            raise ValueError('Invalid layer size or opacity.')
        if not isinstance(layer.get('color'), str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', layer['color']):
            raise ValueError('Invalid layer color.')
        clean['color'] = layer['color']
        if 'italic' in layer:
            if layer['kind'] != 'text' or type(layer['italic']) is not bool:
                raise ValueError('Invalid italic style.')
            clean['italic'] = layer['italic']
        for key in ('flipX', 'flipY'):
            if key in layer:
                if type(layer[key]) is not bool:
                    raise ValueError('Invalid mirror state.')
                clean[key] = layer[key]
        if layer['kind']=='primitive':
            if layer.get('primitive') not in ('circle','triangle','diamond'):
                raise ValueError('Invalid primitive.')
            clean['primitive']=layer['primitive']
        if layer['kind'] != 'rectangle':
            source = layer.get('source')
            tiles = layer.get('tiles')
            if not isinstance(source, str) or len(source) > 1500000 or not re.fullmatch(r'data:image/png;base64,[A-Za-z0-9+/=]+', source):
                raise ValueError('Invalid artwork preview.')
            if type(layer.get('detail')) is not int or layer['detail'] not in (48, 96, 192):
                raise ValueError('Invalid artwork detail.')
            if not isinstance(tiles, list) or len(tiles) > 20000:
                raise ValueError('Invalid converted artwork.')
            for tile in tiles:
                if (not isinstance(tile, list) or len(tile) != 6
                    or any(type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= 1 for n in tile[:4])
                    or tile[2] <= 0 or tile[3] <= 0 or tile[0] + tile[2] > 1.000001 or tile[1] + tile[3] > 1.000001
                    or not isinstance(tile[4], str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', tile[4])
                    or type(tile[5]) not in (int, float) or not math.isfinite(tile[5]) or not 0 < tile[5] <= 1):
                    raise ValueError('Invalid artwork tile.')
            clean.update(source=source, tiles=tiles, detail=layer['detail'])
            if layer['kind'] == 'text':
                if not isinstance(layer.get('text'), str) or not layer['text'].strip() or len(layer['text']) > 80 or layer.get('font') not in ('Arial', 'monospace', 'PP Mondwest', 'Impact', 'Georgia', 'Courier New', 'VT323'):
                    raise ValueError('Text must contain 1 to 80 characters.')
                clean.update(text=layer['text'], font=layer['font'])
        result['layers'].append(clean)
    if sum(len(layer.get('tiles', [])) for layer in result['layers']) > 20000:
        raise ValueError('Project conversion exceeds 20,000 rectangles. Lower artwork detail.')
    return result


class StudioStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, updated TEXT NOT NULL, document TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS versions (id TEXT NOT NULL, revision INTEGER NOT NULL, updated TEXT NOT NULL, document TEXT NOT NULL, PRIMARY KEY(id,revision))')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def list(self):
        with self.connect() as db:
            rows = db.execute('SELECT id,revision,updated,document FROM projects ORDER BY updated DESC').fetchall()
        return [{'id': i, 'revision': r, 'updated': t, 'project': json.loads(d)} for i, r, t, d in rows]

    def get(self, ident):
        with self.connect() as db:
            row = db.execute('SELECT revision,updated,document FROM projects WHERE id=?', (ident,)).fetchone()
            if row is None:
                raise ValueError('Project not found.')
            versions = db.execute('SELECT revision,updated,document FROM versions WHERE id=? ORDER BY revision DESC', (ident,)).fetchall()
        return {'id': ident, 'revision': row[0], 'updated': row[1], 'project': json.loads(row[2]),
                'versions': [{'revision': r, 'updated': t, 'project': json.loads(d)} for r, t, d in versions]}

    def save(self, body):
        project = validate_project(body.get('project'))
        ident = body.get('id')
        expected = body.get('revision', 0)
        if type(expected) is not int or expected < 0:
            raise ValueError('Invalid project revision.')
        if ident is not None and (not isinstance(ident, str) or not re.fullmatch(r'[a-f0-9]{32}', ident)):
            raise ValueError('Invalid project ID.')
        document = json.dumps(project, allow_nan=False, separators=(',', ':'))
        if len(document.encode('utf-8')) > 4 * 1024 * 1024:
            raise ValueError('Project exceeds 4 MB. Use smaller artwork or separate projects.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if ident:
                old = db.execute('SELECT revision FROM projects WHERE id=?', (ident,)).fetchone()
                if old is None or old[0] != expected:
                    raise ValueError('This project changed in another window. Save a copy to preserve your edits.')
            else:
                if db.execute('SELECT COUNT(*) FROM projects').fetchone()[0] >= 100:
                    raise ValueError('Studio has reached its 100-project limit.')
                ident, expected = uuid.uuid4().hex, 0
            revision = expected + 1
            now = datetime.now(timezone.utc).isoformat()
            db.execute('INSERT OR REPLACE INTO projects VALUES(?,?,?,?)', (ident, revision, now, document))
            db.execute('INSERT INTO versions VALUES(?,?,?,?)', (ident, revision, now, document))
            db.execute('DELETE FROM versions WHERE id=? AND revision<=?', (ident, revision - HISTORY_LIMIT))
        return {'id': ident, 'revision': revision, 'updated': now, 'project': project}
