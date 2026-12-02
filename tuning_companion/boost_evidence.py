"""Bounded display evidence, separate from installed-parts and Launch verification."""
import json
import math
from pathlib import Path
import re
import threading
import time


class BoostEvidence:
    LIMIT = 500

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.lock = threading.RLock()
        self.entries = {}
        self.pending = None
        self.error = ''
        if self.path:
            try:
                if self.path.stat().st_size > 256_000:
                    raise ValueError('Boost evidence exceeds size limit')
                saved = json.loads(self.path.read_text(encoding='utf-8'))
                for key, value in list(saved.items())[-self.LIMIT:]:
                    if (re.fullmatch(r'\d+:\d{1,3}:(?:AWD|FWD|RWD):\d+', key)
                            and value.get('source') in ('measured-boost', 'user-confirmed-turbo')
                            and isinstance(value.get('recorded_at'), (int, float))
                            and math.isfinite(value['recorded_at'])):
                        self.entries[key] = value
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, AttributeError) as exc:
                self.error = str(exc)

    def observe(self, frame, now):
        with self.lock:
            if frame.signature in self.entries:
                self.pending = None
                return
            eligible = (frame.active and frame.throttle >= .25 and frame.rpm >= 1500
                        and frame.boost_psi is not None and .5 < frame.boost_psi < 200)
            if not eligible:
                self.pending = None
                return
            previous = self.pending
            if (previous is None or previous['signature'] != frame.signature
                    or frame.timestamp < previous['timestamp'] or now - previous['last'] > .5):
                previous = {'signature': frame.signature, 'start': now, 'last': now,
                            'timestamp': frame.timestamp, 'count': 0}
            if frame.timestamp != previous['timestamp'] or previous['count'] == 0:
                previous['count'] += 1
                previous['timestamp'] = frame.timestamp
                previous['last'] = now
            self.pending = previous
            if previous['count'] >= 8 and previous['last'] - previous['start'] >= .75:
                self.entries[frame.signature] = {'source': 'measured-boost', 'recorded_at': time.time()}
                self.pending = None
                self.save()

    def save(self):
        # One compact record per build, not one disk write per telemetry frame.
        self.entries = dict(sorted(self.entries.items(), key=lambda pair: pair[1]['recorded_at'])[-self.LIMIT:])
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps(self.entries, allow_nan=False), encoding='utf-8')
            temporary.replace(self.path)
            self.error = ''
        except OSError as exc:
            self.error = str(exc)

    def for_car(self, signature):
        with self.lock:
            value = self.entries.get(signature)
            return {'signature': signature, **value} if value else None
