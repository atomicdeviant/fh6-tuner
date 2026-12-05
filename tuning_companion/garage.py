"""One-hotkey scan and verified update across all FH6 tuning tabs."""
from copy import deepcopy
import json
import re
import shutil
import time
import uuid
import sqlite3
import traceback

from .macro import MacroController, PageApplier, values, same_page
from .screen_reader import PAGE_NAMES, target_for, tune_targets
from .windows_control import ControlError
from .drive_modes import capabilities, recorded_fields
from .build_capture import BuildCapture
from .upgrade_reader import read_upgrade, selected_box, basket_status, text_in, UpgradeFooterUnreadable, controller_confirm_prompt
from .screen_reader import clean, lines_in, OCRReadIncomplete, OCRValueConflict
from .screen_layout import ScreenUnreadable, upgrade_layout, region
from .tune_history import TuneHistory, restore_tune
from .scan_pause import ScanPauseGame
from .windows_control import FocusLost, ModifierHeld
from .error_log import ErrorLog
from .scan_cache import ScanCache, scan_references
from .car_identity import same_car_name, same_screen_car, matches_telemetry_name, recorded_car_matches
from .game_data import reference

TAB_ORDER = tuple(PAGE_NAMES)


def tab_tour(current, names=TAB_ORDER):
    """Sweep from the nearer end, with no blind multi-tab inputs."""
    ordered = sorted(names, key=TAB_ORDER.index)
    if not ordered: return []
    position = TAB_ORDER.index(current)
    return ordered if abs(position - TAB_ORDER.index(ordered[0])) <= abs(position - TAB_ORDER.index(ordered[-1])) else ordered[::-1]


def same_car(expected, actual):
    if not same_screen_car(expected, actual):
        raise ControlError("Stopped: the car or PI changed during the operation.")


def same_reading(expected, actual):
    same_car(expected, actual)
    if expected["page"] != actual["page"] or values(expected) != values(actual):
        raise ControlError("Stopped: the screenshot readings or saved settings no longer match. Scan all tabs again.")
    if {f['id']:bool(f.get('locked')) for f in expected['fields']} != {f['id']:bool(f.get('locked')) for f in actual['fields']}:
        raise ControlError('Stopped: the adjustable parts changed. Record Tune again.')


class TabNavigator:
    """Never sends another tab key until the previous transition is observed."""
    def __init__(self, observe, press, guard, stop, recover=None):
        self.observe, self.press, self.guard, self.stop = observe, press, guard, stop
        self.car = None
        self.recover = recover

    def check(self):
        if self.stop.is_set():
            raise ControlError("Stopped by you.")
        self.guard()

    def read(self):
        self.check()
        first = self.observe()
        for attempt in range(3):
            self.check()
            second = self.observe()
            same_car(first, second)
            if first['page'] == second['page'] and values(first) == values(second):
                same_reading(first, second)
                break
            if attempt == 2:
                if self.recover:
                    self.recover(ScreenUnreadable('Tuning readings are still changing. Keep the current tab visible.', 'tuning tab',
                        {'first':first,'second':second}), 'tune')
                    return self.read()
                same_reading(first, second)
            first = second
        if second["page"] not in TAB_ORDER:
            raise ControlError("This tuning tab is not supported.")
        if self.car is not None:
            same_car(self.car, second)
        else:
            self.car = deepcopy(second)
        return second

    def go(self, target, current=None):
        current = current or self.read()
        destination = TAB_ORDER.index(target)
        for _ in range(len(TAB_ORDER)):
            self.check()
            position = TAB_ORDER.index(current["page"])
            if position == destination:
                return current
            direction = 1 if destination > position else -1
            expected = TAB_ORDER[position + direction]
            self.press("page_down" if direction > 0 else "page_up")
            # The menu may still be animating. Re-read without repeating input.
            for attempt in range(5):
                next_page = self.read()
                if next_page["page"] == expected:
                    current = next_page
                    break
                if next_page["page"] != current["page"]:
                    raise ControlError("Stopped: FH6 moved to an unexpected tuning tab.")
                if attempt == 4 or self.stop.wait(.12):
                    raise ControlError("FH6 did not change tuning tabs. Check the Page Up / Page Down bindings and scan again.")
            else:
                raise ControlError("Could not verify the tuning tab transition.")
        raise ControlError("Could not reach the requested tuning tab.")


def compile_plan(bundle, tune):
    targets = tune_targets(tune)
    readable = {f["id"]: f for p in bundle["pages"] for f in p["fields"]}
    planned, manual = {}, []
    for ident, target in targets.items():
        field = readable.get(ident)
        if field is None or field["value"] is None:
            manual.append({"id": ident, "reason": "Locked or unreadable in the scan"})
            continue
        # Validate conversions before any game input and retain source units.
        target_for(field, {ident: target})
        planned[ident] = target
    for section in tune["sections"]:
        for row in section["rows"]:
            if "of slider" in row["value"] or "in-game" in row["value"]:
                manual.append({"id": section["title"] + " / " + row["label"], "reason": row["value"]})
    if not planned:
        raise ControlError("The generated tune has no supported numeric settings in this scan.")
    return planned, manual


class GarageController(MacroController):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.bundle = None
        self.progress = {"phase": "idle", "current": 0, "total": 9, "page": None}
        self.completion = 0
        self.page_status = {name: "pending" for name in TAB_ORDER}
        self.changed_pages = []
        self.updated_pages = {}
        self.operation_manual = []
        self.step_adjustments = {}
        self.applied_tune_id = None
        self.recording = None
        self.recording_error = ""
        self.installed_build = None
        self.fast_apply = True
        self.record_mode = "full"
        self.active_record_mode = "full"
        self.active_action = None
        self.operation_car = None
        self._car_context = None
        self.paused = False
        self.resume_at = None
        self._checking_resume = False
        self._scan_surface = None
        self._scan_pending_input = False
        self._pending_keys = []
        self._resume_read_required = False
        self._operation_expected = {}
        self._pause_epoch = 0
        self.requires_full_capture = False
        self.apply_metrics = {"inputs": 0, "screenshots": 0, "bursts": 0, "fallbacks": 0}
        self.errors = ErrorLog(self.folder.parent / 'errors')
        self.error_log_error = ''
        try:
            self.errors.import_reports(self.folder)
            self.errors.prune_evidence()
        except OSError as exc: self.error_log_error = f'Could not import previous errors: {exc}'
        self._load_recording()
        self._load_installed_build()
        self._load_settings()
        self.history = None
        self.history_error = ''
        self.operation_context = {}
        self._feel_cache_key = None
        self._feel_cache = None
        try:
            self.history = TuneHistory(self.folder.parent / 'garage.sqlite3')
            self.history.import_reports(self.folder)
            if self.recording:
                self.history.save(self.recording, 'scan:' + self.recording['id'])
            if self.installed_build:
                self.history.save_parts(self.installed_build)
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            self.history_error = f'Tune history could not be opened: {exc}'
        self.scan_storage = {}
        self._cleanup_scans()

    def _cleanup_scans(self, *, finished=False):
        with self.lock:
            # A pause is still an active operation. Never remove its checkpoint.
            if self.busy and not finished: return
            if self.history_error or self.error_log_error:
                self.scan_storage = {'error': 'Cleanup deferred until tune history and error evidence are saved.'}
                return
            protected = scan_references([self.bundle, self.recording, self.installed_build,
                                         self.scan, self.evidence, getattr(self, 'current_page', None)])
            if self.installed_build and self.installed_build.get('id'):
                protected.add(f"{self.installed_build['id']}-build.json")
            try:
                self.scan_storage = ScanCache(self.folder, self.history.path).prune(protected)
            except (OSError, sqlite3.Error, ValueError) as exc:
                self.scan_storage = {'error': f'Could not clean scan cache: {exc}'}

    def prepare_restore(self, entry_id, recording_id, car, generation):
        with self.lock:
            record = self.recorded_build(recording_id, car)
            identity = (car['signature'], generation, car['pi'])
            if (not self.bundle or not self.bundle['complete'] or self.bundle['id'] != recording_id
                    or not self.bundle.get('identity') or tuple(self.bundle['identity']) != identity
                    or time.time() - self.bundle['scanned_at'] > 1800):
                raise ValueError('Record the current car before preparing a restore.')
            if not self.history or self.history_error:
                raise ValueError(self.history_error or 'Tune history is unavailable.')
            entry = self.history.get(entry_id)
            current = deepcopy(self.bundle)
            current['id'] = record['id']
            result = restore_tune(entry, current, car['drivetrain'])
            result['tune_id'] = self.register_tune(result, generation, auto_stage=False)
            self.stage(result['tune_id'])
            return result

    def _load_installed_build(self):
        # A saved inventory cannot establish freshness after a restart;
        # telemetry generation numbers also restart.
        for path in sorted(self.folder.glob("*-build.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                if path.stat().st_size > 2_000_000: continue
                item = json.loads(path.read_text(encoding="utf-8"))
                ident = item["id"]
                if not re.fullmatch(r"[a-f0-9]{32}", ident) or path.name != f"{ident}-build.json": continue
                if not isinstance(item["car_name"], str) or not isinstance(item["pi"], int): continue
                if not isinstance(item["parts"], list) or not isinstance(item.get("unknown", []), list): continue
                if not all(isinstance(p.get("name"), str) and isinstance(p.get("category"), str)
                           and p.get("verified") is True and re.fullmatch(r"/scans/" + ident + r"-part-\d{3}\.png", p.get("image", ""))
                           for p in item["parts"]): continue
                item["restored"] = True
                self.installed_build = item
                return
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue

    def _load_settings(self):
        path = self.folder.parent / "macro-settings.json"
        if not path.exists(): return
        try:
            settings = json.loads(path.read_text(encoding="utf-8"))
            choice = settings["fast_apply"]
            self.fast_apply = choice if isinstance(choice, bool) else False
            self.record_mode = settings.get("record_mode") if settings.get("record_mode") in ("full", "tune", "parts") else "full"
            self.requires_full_capture = settings.get("requires_full_capture") is True
        except (OSError, ValueError, KeyError, TypeError):
            self.fast_apply = False

    def _save_settings(self, fast_apply, record_mode, requires_full_capture):
        path = self.folder.parent / "macro-settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"fast_apply": fast_apply, "record_mode": record_mode,
                                        "requires_full_capture": requires_full_capture}), encoding="utf-8")
        temporary.replace(path)

    def configure(self, fast_apply=None, record_mode=None):
        if fast_apply is None and record_mode is None: raise ValueError("Choose an update speed or recording mode")
        if fast_apply is not None and not isinstance(fast_apply, bool): raise ValueError("fast_apply must be true or false")
        if record_mode is not None and record_mode not in ("full", "tune", "parts"): raise ValueError("record_mode must be full, tune or parts")
        with self.lock:
            if self.busy: raise ValueError("Wait for the current operation to finish.")
            fast_apply = self.fast_apply if fast_apply is None else fast_apply
            record_mode = self.record_mode if record_mode is None else record_mode
            self._save_settings(fast_apply, record_mode, self.requires_full_capture)
            self.fast_apply, self.record_mode = fast_apply, record_mode
            self.revision += 1

    def _load_recording(self):
        path = self.folder.parent / "recording.json"
        try:
            if path.exists():
                candidate = json.loads(path.read_text(encoding="utf-8"))
            else:
                # Migrate the last complete scan from earlier companion versions.
                candidate = None
                for report in sorted(self.folder.glob("*-compiled.json"), key=lambda p: p.stat().st_mtime, reverse=True):
                    if report.stat().st_size > 2_000_000: continue
                    try: saved = json.loads(report.read_text(encoding="utf-8"))
                    except (OSError, ValueError): continue
                    if saved.get("status") == "scanned" and saved.get("after", {}).get("complete"):
                        candidate = saved["after"]
                        break
            if candidate:
                if not candidate["complete"] or {p["page"] for p in candidate["pages"]} != set(TAB_ORDER) or not recorded_fields(candidate):
                    raise ValueError("Incomplete recording")
                self.recording = candidate
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.recording_error = f"Saved recording could not be read: {exc}. Record the car again."

    def recorded_build(self, recording_id, car=None):
        with self.lock:
            if self.busy:
                raise ValueError("Wait for recording or applying to finish.")
            if not self.recording or self.recording["id"] != recording_id:
                raise ValueError("The recording changed. Record or reload the current car.")
            recording = deepcopy(self.recording)
            if car and not recorded_car_matches(recording, car):
                raise ValueError("This recording belongs to another car or build. Record the current car first.")
            return recording

    def sync_recording(self, car, generation):
        """Load saved context without capture, game input, or a new verification."""
        with self.lock:
            if self.busy:
                raise ValueError('Wait for the current operation to finish.')
            expected = (car['signature'], generation, car['pi'])
            previous = self._car_context or tuple((self.bundle or self.recording or self.installed_build or {}).get('identity') or ())
            operation = self.operation_car or {}
            switched = bool(previous and previous != expected) or bool(
                not previous and operation and (operation.get('pi') != car['pi'] or
                car.get('catalog_name') and not matches_telemetry_name(car, operation.get('car_name'))))
            self._car_context = expected
            if switched:
                # Saved error exports stay intact. Only the old builder's live
                # state is discarded; a different car never inherits a launch.
                self.bundle = self.current_page = self.staged = self.latest_tune = self.scan = None
                self.applied_tune_id = None
                self.step_adjustments = {}
                self.page_status = {name: 'pending' for name in TAB_ORDER}
                self.active_action = self.operation_car = None
                self.recording_error = ''
                self.phase('idle', message='Car changed. Ready to capture.')
            verified = bool(not self.requires_full_capture and self.bundle and self.recording
                            and self.bundle['complete'] and self.bundle['id'] == self.recording['id']
                            and tuple(self.bundle.get('identity') or ()) == expected
                            and time.time() - self.bundle['scanned_at'] <= 1800)
            matches = recorded_car_matches(self.recording, car)
            if switched or not matches:
                if not self.history or self.history_error:
                    raise ValueError(self.history_error or 'Saved recordings unavailable.')
                saved = self.history.latest_for_car(car)
                self.recording = deepcopy(saved)
                self.bundle = self.current_page = self.staged = self.latest_tune = None
                self.installed_build = self.history.parts_for_car(car)
                self._feel_cache_key = None
                self.revision += 1
            elif self.history and not self.history_error:
                inventory = self.installed_build or {}
                if (inventory.get('identity') or [None])[0] != car['signature'] or inventory.get('pi') != car['pi']:
                    self.installed_build = self.history.parts_for_car(car)
            if self.recording and not self.recording.get('identity'):
                self.recording['context_signature'] = car['signature']
            return {'status': 'verified' if verified else 'saved' if self.recording else 'new',
                    'recording_id': self.recording['id'] if self.recording else None}

    def phase(self, phase, current=0, page=None, message=None):
        with self.lock:
            self.progress = {"phase": phase, "current": current, "total": len(TAB_ORDER), "page": page}
            self.publish(message or phase.capitalize())

    def optional_identity(self):
        state = self.telemetry.snapshot()
        car = state["car"]
        return (car["signature"], state["generation"], car["pi"]) if car else None

    def _recording_identity(self, screen, expected):
        # A settled shop/tune header can already show a new build while Data
        # Out still describes the previous drive. Read-only capture may proceed
        # under its screen identity, but must never inherit that old signature.
        self.operation_car = {'car_name': screen['car_name'], 'pi': screen['pi'], 'identity': expected}
        live = self.telemetry.snapshot().get('car') or {}
        different_name = (expected is not None and live.get('signature') == expected[0]
                          and live.get('catalog_name') and not matches_telemetry_name(live, screen['car_name']))
        if expected is not None and (screen['pi'] != expected[2] or different_name):
            self.capture_identity_note = {
                'screen_car': screen['car_name'], 'screen_pi': screen['pi'],
                'telemetry_identity': list(expected),
                'reason': 'telemetry_pi_mismatch' if screen['pi'] != expected[2] else 'telemetry_name_mismatch',
            }
            self.operation_car['identity'] = None
            self._scan_identity = None
            return None
        if expected is not None and live.get('catalog_name') and not same_car_name(live['catalog_name'], screen['car_name']):
            self.capture_identity_note = {
                'screen_car': screen['car_name'], 'screen_pi': screen['pi'],
                'telemetry_identity': list(expected), 'catalog_car': live['catalog_name'],
                'reason': 'unique_catalog_glyph_match',
            }
        return expected

    def _confirmed_screen_identity(self, screen):
        state = self.telemetry.snapshot()
        car = state['car']
        # Reattaching an initially unbound recording requires both the name
        # and PI. Equal PI alone cannot identify a newly selected car.
        if car and car['pi'] == screen['pi'] and matches_telemetry_name(car, screen['car_name']):
            return car['signature'], state['generation'], car['pi']
        return None

    def enable(self, enabled):
        super().enable(enabled)
        if enabled:
            self.publish("Ready to capture.")

    def invalidate(self):
        with self.lock:
            failure = (self.status, self.error) if self.progress["phase"] in ("error", "stopped") else None
            super().invalidate()
            if failure:
                self.publish(*failure)
            elif not self.busy:
                self.phase("ready" if self.bundle and self.bundle["complete"] else "idle",
                           message="Build changed. Generate a new tune to prepare the quick update.")

    def register_tune(self, tune, generation, auto_stage=True):
        ident = super().register_tune(tune, generation)
        if auto_stage and self.bundle and self.bundle["complete"] and not self.busy:
            try:
                self.stage(ident)
            except (ValueError, ControlError) as exc:
                self.publish("Tune generated. The scan needs attention before it can be applied.", str(exc))
        return ident

    def stage(self, tune_id):
        identity = self.identity()
        with self.lock:
            if self.busy:
                raise ValueError("Wait for the current scan or update to finish.")
            if not self.bundle or not self.bundle["complete"]:
                raise ValueError("Scan all nine tuning tabs before preparing the quick update.")
            if self.bundle.get('identity') is None:
                raise ValueError("This screen recording is not matched to live telemetry. Drive briefly, then capture Tune before Launch.")
            if not self.latest_tune or self.latest_tune["id"] != tune_id:
                raise ValueError("Generate the current build's tune first.")
            saved = self.latest_tune
            if saved["tune"].get("source") == "recording" and saved["tune"].get("recording_id") != self.bundle["id"]:
                raise ValueError("The recording changed. Rebuild the slider update.")
            if (saved["tune"]["signature"] != identity[0] or saved["generation"] != identity[1]
                    or self.bundle["pi"] != identity[2]
                    or self.bundle["identity"] is not None and tuple(self.bundle["identity"]) != identity):
                raise ValueError("The scan and generated tune must match the current live car.")
            if time.time() - self.bundle["scanned_at"] > 1800:
                raise ValueError("This scan is more than 30 minutes old. Scan all tabs again.")
            targets, manual = compile_plan(self.bundle, saved["tune"])
            settled = {}
            if self.applied_tune_id:
                for page in self.bundle["pages"]:
                    for field in page["fields"]:
                        adjustment = self.step_adjustments.get(field["id"])
                        if (adjustment and field["value"] == adjustment["value"] and field["unit"] == adjustment["unit"]
                                and target_for(field, targets) == adjustment["requested"]):
                            settled[field["id"]] = deepcopy(adjustment)
                            targets[field["id"]] = {"value": adjustment["value"], "unit": adjustment["unit"]}
            self.bundle["identity"] = identity
            if saved["tune"].get("diagnosis"):
                count = sum(target_for(field, targets) != field["value"] for page in self.bundle["pages"]
                            for field in page["fields"] if field["id"] in targets and field["value"] is not None)
                if count > 8:
                    self.staged = None
                    raise ValueError("This improvement would change more than eight current values. Record the current setup first.")
            self.staged = {"identity": identity, "car_name": self.bundle["car_name"], "bundle_id": self.bundle["id"], "tune_id": tune_id,
                           "targets": targets, "manual": manual, "step_adjustments": settled,
                           "name": saved["tune"]["style_name"] + " / " + saved["tune"]["profile"]["build_name"],
                           "context": {"mode": saved['tune'].get('style'), "style_name": saved['tune']['style_name'],
                                       "dials": deepcopy(saved['tune'].get('dials', {})),
                                       "rules_version": saved['tune'].get('rules_version'),
                                       "problem": (saved['tune'].get('diagnosis') or {}).get('problem'),
                                       "source": (saved['tune'].get('diagnosis') or {}).get('source'),
                                       "feel_positions_valid": not saved['tune'].get('diagnosis') or (saved['tune']['diagnosis'].get('problem') == 'sliders' and not saved['tune']['diagnosis'].get('deferred')),
                                       "restore_of": saved['tune'].get('history_entry_id'),
                                       "restore_label": saved['tune']['profile']['build_name']}}
            self.phase("ready", 9, message="Quick update ready for Launch.")

    def start(self, action, delay=0, record_mode=None):
        with self.lock:
            if action not in ("scan", "apply", "test") or self.busy or not self.enabled or self.closed:
                return super().start(action, delay)
            selected = self.record_mode if record_mode is None else record_mode
            if selected not in ("full", "tune", "parts"):
                raise ValueError("record_mode must be full, tune or parts")
            if self.requires_full_capture and action == "apply":
                raise ValueError("The previous pass was interrupted. Record Tune or Full again before Launch.")
            if action == "apply" and (not self.bundle or not self.bundle["complete"]):
                raise ValueError("A complete nine-tab scan is required before applying.")
            self.active_action, self.active_record_mode = action, selected
            self.phase("starting", message="Return to FH6 to begin.")
            if action == "scan":
                self.full_required_before_scan = self.requires_full_capture
                # A closed browser/helper must never leave an unfinished pass apply-ready.
                self._save_settings(self.fast_apply, selected, True)
                self.record_mode = selected
                self.requires_full_capture = True
                self.staged = None
                if self.bundle: self.bundle["complete"] = False
            super().start(action, delay)

    def hotkey(self, action):
        if action in ('scan', 'apply') and self.paused:
            try: self.continue_scan(delay=0)
            except ValueError as exc: self.publish('Recording remains paused.', str(exc))
        else:
            super().hotkey(action)

    def continue_scan(self, delay=4):
        with self.lock:
            if not self.enabled or self.closed or not self.busy or not self.paused or self.active_action not in ('scan', 'apply') or self.stop_event.is_set():
                raise ValueError('There is no paused recording or launch to continue.')
            if self.resume_at is not None:
                raise ValueError('Continue is already queued. Return to FH6.')
            self.resume_at = time.monotonic() + delay
            self.publish('Switch back to FH6. Continuing in 4 seconds…' if delay else 'Checking FH6 before continuing…')

    def _remember_surface(self, kind, page):
        self._scan_surface = (kind, deepcopy(page))
        self._scan_pending_input = False
        self._pending_keys = []
        self._resume_read_required = False

    def observe(self):
        while True:
            epoch = getattr(self, '_pause_epoch', 0)
            try:
                page = super().observe()
            except (ScreenUnreadable, OCRReadIncomplete, OCRValueConflict) as exc:
                if self._checking_resume or self.active_action not in ('scan','apply'): raise
                self._recover_reading(exc,'tune')
                continue
            # A foreground guard may have paused halfway through OCR. Its
            # pre-pause frame must never become the post-resume measurement.
            if epoch != getattr(self, '_pause_epoch', 0): continue
            if self.active_action in ('scan', 'apply'): self._remember_surface('tune', page)
            return page

    def _recover_reading(self, exc, kind='tune'):
        if self._checking_resume: raise exc
        self._recovery_kind = kind
        self._wait_for_continue(getattr(self.game,'raw',self.game),reason=exc)

    def _verify_apply_resume(self, previous, current, keys):
        if keys and all(key in ('page_up', 'page_down') for key in keys):
            index = TAB_ORDER.index(previous['page'])
            for key in keys: index = max(0, min(8, index + (1 if key == 'page_down' else -1)))
            expected = self._operation_expected[TAB_ORDER[index]]
            same_reading(expected, current)
            return
        same_page(previous, current)
        if keys and all(key in ('left', 'right') for key in keys):
            ident = previous['selected']
            before, after = values(previous), values(current)
            if current['selected'] != ident or any(after[k] != v for k, v in before.items() if k != ident):
                raise FocusLost('The selected row or another setting changed. Restore the interrupted screen.')
            direction = 1 if keys[0] == 'right' else -1
            if len(set(keys)) != 1 or after[ident][0] is None or after[ident][1] != before[ident][1] or (after[ident][0] - before[ident][0]) * direction < 0:
                raise FocusLost('The interrupted slider no longer matches the input direction.')
            # The existing PageApplier validates movement and the nearest
            # available step before it can issue any subsequent adjustment.
            return
        same_reading(previous, current)
        ids = [f['id'] for f in previous['fields']]
        index = ids.index(previous['selected'])
        for key in keys:
            if key not in ('up', 'down'): raise FocusLost('Unrecognized interrupted input.')
            index = max(0, min(len(ids) - 1, index + (1 if key == 'down' else -1)))
        if current['selected'] != ids[index]:
            raise FocusLost('Return to the same tuning row before continuing.')

    def _wait_for_continue(self, game, reason=None):
        """Sleep without input, retaining verified tabs and upgrade traversal."""
        saved_progress = deepcopy(self.progress)
        anchor = deepcopy(self._scan_surface)
        pending = self._scan_pending_input
        pending_keys = list(self._pending_keys)
        applying = self.active_action == 'apply'
        operation = 'Launch' if applying else 'Recording'
        location = (anchor[1].get('title') or anchor[1].get('caption')) if anchor else 'the recording screen'
        with self.lock:
            self.paused = True
            self.resume_at = None
            self.progress = {**saved_progress, 'phase':'paused', 'resume_phase':saved_progress['phase']}
            affected = getattr(reason,'field',getattr(reason,'label',None))
            step = (affected or '').split('.')[0]
            self.progress['recovery'] = {'reason':str(reason) if reason else 'FH6 lost focus',
                'field':affected, 'step':step if step in TAB_ORDER else saved_progress.get('page'),
                'geometry_revision':((anchor[1].get('layout') or {}).get('revision') if anchor else None)}
            reading_failure = isinstance(reason,(ScreenUnreadable,OCRReadIncomplete,OCRValueConflict))
            self.publish(f'{operation} paused. {reason} Your progress is kept.' if isinstance(reason, ModifierHeld) or reading_failure else
                         f'{operation} paused. Return to FH6 without changing the settings, then Continue. Your progress is kept.' if pending else
                         f'{operation} paused. Return to {location} in FH6, then Continue. Your progress is kept.')
        if reading_failure:
            self._log_review(reason,self.active_action,self.progress,self.staged,self.bundle,
                             bool(self.applier and self.applier.changed))
        try:
            while True:
                if self.stop_event.wait(.05): raise ControlError('Stopped by you.')
                with self.lock: due = self.resume_at
                if due is None or time.monotonic() < due: continue
                if self._scan_identity is not None: self.check_identity(self._scan_identity)
                self._checking_resume = True
                try:
                    game.wait_modifiers(self.stop_event)
                    window = game.foreground()
                    if self.window:
                        if any(window[k] != self.window[k] for k in ('hwnd','pid')):
                            raise ValueError('FH6 was restarted. Start a new recording.')
                        # Geometry belongs to the next frame, not the saved car.
                        # Every resumed reader detects anchors at the new size.
                    self.window = window
                    if applying and anchor:
                        first, current = self.observe(), self.observe()
                        same_reading(first, current)
                        if first['selected'] != current['selected']: raise FocusLost('Wait for the selected row to settle.')
                        self._verify_apply_resume(anchor[1], current, pending_keys)
                    elif anchor and not pending:
                        current = self._capture_upgrade() if anchor[0] == 'parts' else self.observe()
                        previous = anchor[1]
                        if anchor[0] == 'tune':
                            same_reading(previous, current)
                            if previous['selected'] != current['selected']:
                                raise FocusLost('Return to the same tuning row, then Continue.')
                        elif not same_screen_car(previous, current) or any(previous[k] != current[k] for k in ('kind','heading','caption','installed','stats_mode','empty_basket')):
                            raise FocusLost('Return to the same upgrade screen and selected tile, then Continue.')
                    elif reading_failure or anchor and pending:
                        # Navigation may already have landed. Read the new screen
                        # twice without replaying Enter/Escape or a slider tap.
                        kind = getattr(self,'_recovery_kind',None) if reading_failure else anchor[0]
                        reader = self._capture_upgrade if kind=='parts' else self.observe
                        first,current = reader(),reader()
                        same_car(first,current)
                        if kind=='parts':
                            if any(first[k]!=current[k] for k in ('kind','caption','installed','stats','empty_basket')):
                                raise ScreenUnreadable('The upgrade screen is still moving.')
                        else:
                            same_reading(first,current)
                        if anchor: same_car(anchor[1],current)
                    game.guard(self.window)
                    if self.stop_event.is_set(): raise ControlError('Stopped by you.')
                except ControlError as exc:
                    if self._scan_identity is not None: self.check_identity(self._scan_identity)
                    with self.lock: self.resume_at = None
                    self._scan_surface = deepcopy(anchor)
                    self._scan_pending_input = pending
                    self._pending_keys = list(pending_keys)
                    self.progress['recovery'] = {**self.progress['recovery'], 'reason':str(exc), 'field':getattr(exc,'field',getattr(exc,'label',None))}
                    self.publish(f'Still paused. {exc}')
                    continue
                finally:
                    self._checking_resume = False
                with self.lock:
                    self.paused = False
                    self._pause_epoch += 1
                    # Do not let the old burst carry on from a pre-pause frame.
                    self._resume_read_required = applying and any(k in ('left','right') for k in pending_keys)
                    self._scan_surface = deepcopy(anchor)
                    self._scan_pending_input = pending
                    self._pending_keys = list(pending_keys)
                    self.progress = saved_progress
                    self.publish(f'Continuing {operation.lower()} from the saved step…')
                return
        finally:
            with self.lock:
                self.paused = False
                self.resume_at = None

    def _require_full_capture(self):
        self.requires_full_capture = True
        self.staged = None
        if self.bundle: self.bundle["complete"] = False
        try:
            self._save_settings(self.fast_apply, self.record_mode, True)
        except OSError as exc:
            self.recording_error = f"Could not save recovery status: {exc}"

    def stop(self):
        with self.lock:
            if self.busy: self._require_full_capture()
            super().stop()

    def _press(self, key):
        # Page transitions are observed immediately and retried by the reader;
        # their extra fixed 100ms delay is unnecessary.
        if key in ('page_up', 'page_down'):
            return super()._press_fast(key)
        return super()._press(key)

    def freeze(self, page, tag):
        result = deepcopy(page)
        source = self.folder / page["image"].rsplit("/", 1)[-1]
        filename = f"{self.session}-{page['page']}-{tag}.png"
        shutil.copyfile(source, self.folder / filename)
        result["image"] = "/scans/" + filename
        return result

    def _capture_upgrade(self):
        failures = 0
        while True:
            epoch = getattr(self, '_pause_epoch', 0)
            try:
                page = self._read_upgrade_once()
            except ScreenUnreadable as exc:
                if getattr(self,'_checking_resume',False) or not getattr(self,'busy',False): raise
                failures += 1
                if failures < 3:
                    if self.stop_event.wait(.15): raise ControlError('Stopped by you.')
                    continue
                self._recovery_kind = 'parts'
                self._wait_for_continue(getattr(self.game,'raw',self.game),reason=exc)
                failures = 0
                continue
            if epoch != getattr(self, '_pause_epoch', 0): continue
            self._remember_surface('parts', page)
            return page

    def _read_upgrade_once(self):
        if self.stop_event.is_set(): raise ControlError("Stopped by you.")
        path = self.folder / f"{self.session}-working.png"
        self.window = self.game.capture(path, self.window)
        self.last_capture = path
        raw = self.ocr.read(path)
        self.last_upgrade_raw = raw
        self.game.guard(self.window)
        names = [t for t in text_in(raw, (.075, .68, .025, .085)) if re.match(r"^\d{4}\s", t)]
        pis = [t for t in text_in(raw, (.045, .071, .025, .085)) if re.fullmatch(r"\d{3}", t)]
        build = getattr(self, "installed_build", None) or {}
        expected_name = build.get("car_name") if build.get("id") == self.session else None
        if len(names) != 1 or len(pis) != 1 or expected_name and not same_car_name(expected_name, names[0]):
            # Re-read the actual header; never substitute the previous car's
            # name when a bright background confuses full-frame OCR.
            identity_read = self.ocr.read(path, region=[.035, .025, .65, .06], scale=2)
            raw["identity_lines"] = identity_read["lines"]
            identity_raw = {**raw, 'lines':raw['identity_lines']}
            crop_names = [t for t in text_in(identity_raw, (.075, .68, .025, .085)) if re.match(r'^\d{4}\s', t)]
            crop_pis = [t for t in text_in(identity_raw, (.045, .071, .025, .085)) if re.fullmatch(r'\d{3}', t)]
            if len(crop_names) != 1 or len(crop_pis) != 1:
                # A fixed 2x crop leaves small-window text too small when
                # showroom glare touches the year. Normalize this header's
                # scale independently; never replace it with the catalog name.
                recovered = self.ocr.read(path, region=[.035, .025, .65, .06], scale=2880/raw['height'])
                raw.setdefault('ocr_crops', []).extend([
                    {'purpose':'upgrade identity','transform':identity_read.get('transform'),'lines':identity_read['lines']},
                    {'purpose':'upgrade identity recovery','transform':recovered.get('transform'),'lines':recovered['lines']}])
                recovered_raw = {**raw, 'lines':recovered['lines']}
                new_names = [t for t in text_in(recovered_raw, (.075, .68, .025, .085)) if re.match(r'^\d{4}\s', t)]
                new_pis = [t for t in text_in(recovered_raw, (.045, .071, .025, .085)) if re.fullmatch(r'\d{3}', t)]
                if (len(crop_pis) == len(new_pis) == 1 and crop_pis != new_pis or
                    len(crop_names) == len(new_names) == 1 and not same_car_name(crop_names[0], new_names[0])):
                    raise ScreenUnreadable('The car header readings disagree. Keep the menu clear and still.', 'upgrade header', raw)
                raw['identity_lines'] = recovered['lines']
        if expected_name:
            expected_pi = str(build["pi"])

            def exact_header(reading):
                found = [t for t in text_in(reading, (.075, .68, .025, .085)) if re.match(r"^\d{4}\s", t)]
                numbers = [t for t in text_in(reading, (.045, .071, .025, .085)) if re.fullmatch(r"\d{3}", t)]
                return len(found) == 1 and same_car_name(expected_name, found[0]) and numbers == [expected_pi]

            identity = {**raw, "lines": raw.get("identity_lines", raw["lines"])}
            if not exact_header(identity):
                # A showroom reflection can obscure the year. Both larger
                # crops must independently read the exact name and PI.
                for target, preprocess in ((3960, None), (4320, "gray")):
                    crop = self.ocr.read(path, region=[.035, .025, .65, .06],
                                         scale=target / raw["height"], preprocess=preprocess)
                    raw.setdefault("ocr_crops", []).append({"purpose": "verified upgrade header",
                        "transform": crop["transform"], "lines": crop["lines"]})
                    if not exact_header(crop):
                        raise ScreenUnreadable("The upgrade header differs from the verified car. Keep it visible and still.",
                                               "upgrade header", raw)
                raw["identity_lines"] = crop["lines"]
        self.ocr.set_frame(self.game.pixels,self.game.size)
        self.ocr.recover_header_gaps(path,raw,max(8,raw['height']*.0174))
        hub = any(clean(t) == "upgrades" for t in text_in(raw, (.04, .30, .15, .20)))
        if not hub and len(text_in(raw, (.04, .30, .10, .163))) != 1:
            raw["heading_lines"] = self.ocr.read(path, region=[.04, .10, .26, .063], scale=2)["lines"]
        box = selected_box(self.game.pixels, self.game.size, hub)
        raw["selection_fixture"] = box
        raw['layout'] = upgrade_layout(raw,self.game.pixels,self.game.size,box,hub,ui_spec=reference.upgrade_ui())
        caption_box = raw['layout']['regions'].get('caption')
        if caption_box and len(text_in(raw,caption_box)) != 1:
            caption_read = self.ocr.read(path,region=region(caption_box),scale=36/raw['layout']['text_height'])
            raw['caption_lines'] = caption_read['lines']
            raw.setdefault('ocr_crops',[]).append({'purpose':'upgrade caption','transform':caption_read['transform'],'lines':caption_read['lines']})
        basket = None
        if not hub:
            readings = [[],[]]
            raw['basket'] = basket_status(self.game.pixels,self.game.size,raw['layout'])
            for i,counter in enumerate(raw['basket']['counters']):
                if counter['state']=='empty' and counter['zero_similarity']>=.91: continue
                counter_region = raw['layout']['regions'].get('counter_ocr',raw['layout']['regions']['counters'])[i]
                for target,mode in ((32,None),(40,'contrast')):
                    crop = self.ocr.read(path,region=region(counter_region),
                        scale=target/raw['layout']['text_height'],preprocess=mode)
                    readings[i].extend(g['text'] for g in lines_in(crop,*counter_region))
                    raw.setdefault('ocr_crops',[]).append({'purpose':'basket','transform':crop.get('transform'),'lines':crop['lines']})
            raw['basket'] = basket_status(self.game.pixels,self.game.size,raw['layout'],readings)
            basket = {'empty':True,'nonempty':False,'unreadable':None}[raw['basket']['state']]
        raw["controller_confirm_verified"] = controller_confirm_prompt(self.game.pixels, self.game.size, raw)

        def read_badge(badge_region, preprocess):
            return self.ocr.read(path, region=badge_region, scale=1080 / raw["height"], preprocess=preprocess)

        try:
            page = read_upgrade(raw, box, basket, read_badge)
        except UpgradeFooterUnreadable:
            # Small key labels may be missed by full-frame OCR. Re-read only
            # the footer; an obscuring overlay must still stop the scan.
            raw["footer_lines"] = self.ocr.read(path, region=[.035, .90, .365, .065], scale=2)["lines"]
            raw["controller_confirm_verified"] = controller_confirm_prompt(self.game.pixels, self.game.size, raw)
            try:
                page = read_upgrade(raw, box, basket, read_badge)
            except UpgradeFooterUnreadable:
                crop = self.ocr.read(path,region=[.035,.90,.365,.065],scale=32/raw['layout']['text_height'],preprocess='contrast')
                raw['footer_lines'].extend(crop['lines'])
                raw.setdefault('ocr_crops',[]).append({'purpose':'footer','transform':crop.get('transform'),'lines':crop['lines']})
                # Mixed black-on-white keycaps and white-on-dark action text
                # need separate context. Both words must still be observed.
                keycap = self.ocr.read(path,region=[.035,.905,.07,.06],scale=30/raw['layout']['text_height'])
                raw['footer_lines'].extend(keycap['lines'])
                raw['ocr_crops'].append({'purpose':'primary footer control','transform':keycap.get('transform'),'lines':keycap['lines']})
                raw['controller_confirm_verified'] = controller_confirm_prompt(self.game.pixels,self.game.size,raw)
                page = read_upgrade(raw,box,basket,read_badge)
        # Only enlarge a verified installed statistics view, not every menu.
        if page["installed"] and page["stats_mode"]:
            raw["detail_lines"] = self.ocr.read(path, region=[.05, .66, .242, .18], scale=2)["lines"]
            page = read_upgrade(raw, box, basket, read_badge)
        self.game.guard(self.window)
        if expected_name and not same_car_name(expected_name, page["car_name"]):
            # The showroom background keeps moving. Retry the same screen
            # without navigating when a fresh header disagrees with the
            # settled car. Disagreement never authorizes a different name.
            raise ScreenUnreadable("The upgrade header differs from the verified car. Keep it visible and still.",
                                   "upgrade header", raw)
        self.last_image = path
        return page

    def _save_build_part(self, page, index):
        filename = f"{self.session}-part-{index:03d}.png"
        shutil.copyfile(self.last_image, self.folder / filename)
        return "/scans/" + filename

    def _build_progress(self, result, category):
        with self.lock:
            self.installed_build = deepcopy(result)
            self.installed_build["id"] = self.session
            self.progress = {"phase": "parts", "current": len(result["parts"]), "total": None, "page": category}
            self.publish(f"Recording parts: {category}")

    def _record_build_if_open(self, guard, identity):
        """Full and Parts start in Custom Upgrade; Tune bypasses this traversal."""
        path = self.folder / f"{self.session}-working.png"
        self.window = self.game.capture(path, self.window)
        raw = self.ocr.read(path)
        guard()
        if any(clean(t) == "tune" for t in text_in(raw, (.04, .26, .08, .145))):
            raise ControlError("Open Upgrades > Custom Upgrade for Full or Parts. Choose Tune to record this tuning screen only.")
        capture = BuildCapture(self._capture_upgrade, self._press, guard, self.stop_event,
                               self._save_build_part, self._build_progress)
        self.staged = None
        if self.bundle: self.bundle["complete"] = False
        try:
            result = capture.scan(identity, self._recording_identity)
            result["id"] = self.session
            self.installed_build = result
        finally:
            if capture.result.get("car_name"):
                saved = {**deepcopy(capture.result), "id": self.session}
                self.installed_build = saved
                (self.folder / f"{self.session}-build.json").write_text(json.dumps(saved, indent=2), encoding="utf-8")
                if self.history:
                    try:
                        self.history.save_parts(saved)
                    except (OSError, sqlite3.Error, ValueError) as exc:
                        self.history_error = f'Parts history could not be saved: {exc}'
        if self.active_record_mode != "parts":
            self.phase("opening_tune", message="Parts recorded. Opening Custom Tuning…")
            capture.open_tuning()
            if self.stop_event.wait(.6): guard()

    def _matching_build(self, start, identity):
        build = self.installed_build
        if (build and build.get("complete") and not build.get("restored") and same_car_name(build["car_name"], start["car_name"]) and build["pi"] == start["pi"]
                and time.time() - build["scanned_at"] <= 1800
                and ((identity is not None and build.get("identity") is not None and tuple(build["identity"]) == tuple(identity))
                     or build["id"] == self.session)):
            return deepcopy(build)
        return None

    def _run(self, action, delay):
        if action == "test":
            # Keep the diagnostic as a single-page operation. A new complete
            # scan is required afterward, including after a successful restore.
            super()._run(action, delay)
            with self.lock:
                if self.bundle: self.bundle["complete"] = False
                self.staged = None
                self.phase("idle", message=self.status + " Scan all tabs before the next update.")
                self._cleanup_scans()
            return
        state = self.telemetry.snapshot()
        car = state.get('car')
        self._car_context = (car['signature'], state['generation'], car['pi']) if car else None
        self.operation_car = ({'car_name': car.get('catalog_name') or car.get('game_short_name'),
                               'pi': car['pi'], 'identity': self._car_context} if car else None)
        self.applier = None
        self.changed_pages = []
        self.updated_pages = {}
        self.operation_manual = []
        self.step_adjustments = {}
        self.applied_tune_id = None
        if action == 'scan':
            self.page_status = {name: 'pending' for name in TAB_ORDER}
        self.session = uuid.uuid4().hex
        self.sequence = 0
        self.window = None
        self.current_page = None
        self._scan_surface = None
        self._scan_pending_input = False
        self._pending_keys = []
        self._resume_read_required = False
        self._operation_expected = {p['page']: deepcopy(p) for p in (self.bundle or {}).get('pages', [])}
        self._recovery_kind = None
        self._scan_identity = None
        self.capture_identity_note = None
        self.last_upgrade_raw = None
        self.last_capture = None
        if self.ocr is not None: self.ocr.last_tuning_raw = None
        self.apply_metrics = {"inputs": 0, "screenshots": 0, "bursts": 0, "fallbacks": 0}
        original_bundle = deepcopy(self.bundle) if action == 'apply' else None
        self.operation_context = deepcopy((self.staged or {}).get('context', {})) if action == 'apply' else {}
        original_game = self.game
        if action in ('scan', 'apply'): self.game = ScanPauseGame(original_game, self)
        try:
            if self.stop_event.wait(delay):
                raise ControlError("Stopped by you.")
            self.game.wait_modifiers(self.stop_event)
            self.folder.mkdir(parents=True, exist_ok=True)
            identity = self.optional_identity() if action == "scan" else self.identity()
            self._scan_identity = identity
            if identity:
                self._car_context = identity
            def guard():
                if self._scan_identity is not None: self.check_identity(self._scan_identity)
                if self.window: self.game.guard(self.window)
            if action == "scan" and self.active_record_mode != "tune":
                self._record_build_if_open(guard, identity)
                if self.active_record_mode == "parts":
                    guard()
                    if self.stop_event.is_set(): raise ControlError("Stopped by you.")
                    with self.lock:
                        # Parts cannot verify the current tune after an interruption.
                        self._save_settings(self.fast_apply, self.record_mode, True)
                        self.requires_full_capture = True
                        self.completion += 1
                        count = len(self.installed_build["parts"])
                        self.phase("parts_done", message=f"Parts recorded. {count} installed parts saved. Record Tune before Launch.")
                    return
            navigator = TabNavigator(self.observe, self._press, guard, self.stop_event,self._recover_reading)
            start = navigator.read()
            if action == 'scan':
                identity = self._recording_identity(start, self._scan_identity)
            elif identity is not None and start["pi"] != identity[2]:
                raise ControlError("Screenshot PI does not match telemetry. Briefly drive, then scan again.")
            if action == "scan":
                self._scan_all(navigator, start, identity)
            elif action == "apply":
                self._apply_all(navigator, start, identity)
        except Exception as exc:
            failed_plan = deepcopy(self.staged)
            failed_phase = deepcopy(self.progress)
            if action == "scan" and getattr(self, "last_upgrade_raw", None):
                working = self.folder / f"{self.session}-working.png"
                if working.exists(): shutil.copyfile(working, self.folder / f"{self.session}-verified.png")
                (self.folder / f"{self.session}-upgrade-ocr.json").write_text(json.dumps(self.last_upgrade_raw, indent=2), encoding="utf-8")
            changed = bool(self.changed_pages or self.applier and self.applier.changed)
            with self.lock:
                if self.applier: self.step_adjustments.update(self.applier.rounded)
                self.staged = None
                if self.bundle: self.bundle["complete"] = False
                if self.stop_event.is_set():
                    self._require_full_capture()
                elif action == "scan" and not self.full_required_before_scan:
                    # A handled read failure is not a cancellation. The partial
                    # bundle remains unusable, but the user can retry any mode.
                    # Preserve Full recovery if it was required before this run.
                    try:
                        self._save_settings(self.fast_apply, self.record_mode, False)
                        self.requires_full_capture = False
                    except OSError as storage_error:
                        self.recording_error = f"Could not save recovery status: {storage_error}"
                phase = "stopped" if self.stop_event.is_set() else "error"
                self.progress["phase"] = phase
                page = self.progress.get("page")
                if page: self.page_status[page] = phase
                self.publish("Stopped. Some settings may have changed. Record Tune or Full again before Launch." if changed
                             else "Recording stopped. Record Tune or Full again before Launch." if action == "scan" and self.requires_full_capture
                             else "Recording stopped. Choose Full, Tune or Parts to retry." if action == "scan"
                             else "Operation stopped. No tuning values were changed.", str(exc))
            self._write_operation_report("partial" if changed else phase, original_bundle, str(exc))
            self._log_review(exc, action, failed_phase, failed_plan, original_bundle, changed)
        finally:
            with self.lock:
                self.game = original_game
                try:
                    (self.folder / f"{self.session}-working.png").unlink(missing_ok=True)
                except OSError:
                    pass
                self._cleanup_scans(finished=True)
                self.busy = False
                if action == 'apply' and self.progress['phase'] == 'done':
                    self.staged = None
                    self.latest_tune = None
                self.revision += 1
            # Auto-prepare a previously generated tune only after a complete,
            # consistent scan. The apply hotkey remains a separate user action.
            if action == "scan" and self.bundle and self.bundle["complete"] and self.latest_tune:
                try:
                    self.stage(self.latest_tune["id"])
                except (ValueError, ControlError) as exc:
                    self.publish("Scan complete. Generate a tune for this car to enable the quick update.", str(exc))
    def _scan_all(self, navigator, start, identity):
        with self.lock:
            self.staged = None
            self.page_status = {name: "pending" for name in TAB_ORDER}
            self.bundle = {"id": self.session, "complete": False, "identity": identity, "car_name": start["car_name"],
                           "pi": start["pi"], "scanned_at": time.time(), "start_page": start["page"], "pages": []}
            self.bundle["installed_build"] = self._matching_build(start, identity)
        current = start
        for index, name in enumerate(TAB_ORDER):
            with self.lock:
                self.page_status[name] = "scanning"
                self.phase("scanning", index, name, f"Scanning {index + 1}/9: {PAGE_NAMES[name]}…")
            current = navigator.go(name, current)
            captured = self.freeze(current, "scan")
            captured["identity"], captured["scanned_at"] = identity, time.time()
            with self.lock:
                self.bundle["pages"].append(captured)
                self.scan = captured
                self.page_status[name] = "scanned"
                self.phase("scanning", index + 1, name, f"Read {index + 1}/9 tabs.")
        navigator.go(start["page"], current)
        final_identity = self.optional_identity() if identity is not None else self._confirmed_screen_identity(self.bundle)
        with self.lock:
            if identity is not None and final_identity != identity:
                raise ControlError("The live car changed during the scan.")
            if final_identity is not None and final_identity[2] == self.bundle["pi"]:
                self.bundle["identity"] = final_identity
                for page in self.bundle["pages"]:
                    page["identity"] = final_identity
            self.bundle["complete"] = True
            if self.capture_identity_note:
                self.bundle['capture_identity_note'] = deepcopy(self.capture_identity_note)
            self.bundle['pages'].sort(key=lambda page: TAB_ORDER.index(page['page']))
            self.bundle["scanned_at"] = time.time()
            self.recording = deepcopy(self.bundle)
            self.scan = next(p for p in self.bundle["pages"] if p["page"] == start["page"])
            count = sum(f["value"] is not None for p in self.bundle["pages"] for f in p["fields"])
            self.phase("compiling", 9, message=f"Saving {count} settings and the base map…")
        try:
            path = self.folder.parent / "recording.json"
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.recording, indent=2), encoding="utf-8")
            temporary.replace(path)
            self.recording_error = ""
        except OSError as exc:
            self.recording_error = f"The scan is usable, but could not be saved for next launch: {exc}"
        self._write_operation_report("scanned")
        with self.lock:
            if self.stop_event.is_set():
                self._require_full_capture()
                raise ControlError("Stopped by you. Record Tune or Full again before Launch.")
            self._save_settings(self.fast_apply, self.record_mode, False)
            self.requires_full_capture = False
            self.completion += 1
            message = f"Scan complete. All 9 tabs compiled, {count} numeric settings read."
            if self.bundle['identity'] is None:
                message += ' Saved from the screen. Drive briefly, then capture Tune to verify this build before Launch.'
            self.phase("ready", 9, message=message)

    def _apply_all(self, navigator, start, identity):
        with self.lock:
            staged, bundle = deepcopy(self.staged), deepcopy(self.bundle)
            self.operation_manual = deepcopy((staged or {}).get("manual", []))
            self.step_adjustments = deepcopy((staged or {}).get("step_adjustments", {}))
        if (not staged or staged["bundle_id"] != bundle["id"] or tuple(staged["identity"]) != identity
                or not same_car_name(staged["car_name"], start["car_name"]) or time.time() - bundle["scanned_at"] > 1800):
            raise ControlError("The prepared update is stale or belongs to another car. Scan and prepare it again.")
        baseline = {p["page"]: p for p in bundle["pages"]}
        if set(baseline) != set(TAB_ORDER):
            raise ControlError("All nine tuning pages are required.")
        # Preserve the original map before any value-changing input. A storage
        # failure here stops the launch, leaving the game settings untouched.
        if not self.history:
            raise ControlError(self.history_error or 'Tune history is unavailable.')
        self.history.save(self.recording, 'scan:' + self.recording['id'])
        current = start
        # Check the entire baseline before making the first setting change.
        for index, name in enumerate(tab_tour(current['page'])):
            self.phase("checking", index, name, f"Checking current settings {index + 1}/9: {PAGE_NAMES[name]}…")
            current = navigator.go(name, current)
            same_reading(baseline[name], current)
        expected = deepcopy(baseline)
        pending_pages = [name for name in TAB_ORDER if any(target_for(f, staged['targets']) is not None and target_for(f, staged['targets']) != f['value'] for f in baseline[name]['fields'])]
        for name in TAB_ORDER:
            if name not in pending_pages:
                with self.lock: self.page_status[name] = 'unchanged'
        for index, name in enumerate(tab_tour(current['page'], pending_pages)):
            self.phase("applying", 9 - len(pending_pages) + index, name, f"Updating changed tab {index + 1}/{len(pending_pages)}: {PAGE_NAMES[name]}…")
            current = navigator.go(name, current)
            planned = {}
            for field in current["fields"]:
                target = target_for(field, staged["targets"])
                if target is not None and target != field["value"]:
                    planned[field["id"]] = staged["targets"][field["id"]]
            if planned:
                self.applier = PageApplier(self.observe, self._press, navigator.check, self.stop_event, self.publish,
                                           fast=self.fast_apply, rapid_press=self._press_fast,recover=self._recover_reading)
                try:
                    updated = self.applier.apply(baseline[name], planned)
                finally:
                    for key, attr in (("inputs", "presses"), ("screenshots", "reads"), ("bursts", "bursts"), ("fallbacks", "fallbacks")):
                        self.apply_metrics[key] += getattr(self.applier, attr)
                self.step_adjustments.update(self.applier.rounded)
                self.changed_pages.append(name)
                current = updated
                expected[name] = self.freeze(updated, "updated")
                self._operation_expected[name] = deepcopy(expected[name])
                self.updated_pages[name] = deepcopy(expected[name])
                with self.lock: self.page_status[name] = "updated"
            else:
                same_reading(baseline[name], current)
                with self.lock: self.page_status[name] = "unchanged"
            self.phase("applying", 9 - len(pending_pages) + index + 1, name, f"Updated {index + 1}/{len(pending_pages)} changed tabs.")
        verified = []
        for index, name in enumerate(tab_tour(current['page'])):
            self.phase("verifying", index, name, f"Verifying final settings {index + 1}/9: {PAGE_NAMES[name]}…")
            current = navigator.read() if current['page'] == name else navigator.go(name, current)
            same_reading(expected[name], current)
            final = self.freeze(current, "done")
            final["identity"], final["scanned_at"] = identity, time.time()
            verified.append(final)
            with self.lock: self.page_status[name] = "verified"
        navigator.go(start["page"], current)
        with self.lock:
            self.bundle["pages"] = sorted(verified, key=lambda page: TAB_ORDER.index(page['page']))
            self.bundle["scanned_at"] = time.time()
            self.applied_tune_id = staged.get("tune_id")
            self.scan = next(p for p in verified if p["page"] == start["page"])
            self.completion += 1
            manual_count = len(staged["manual"])
            message = f"Done. Quick update applied and all 9 tabs verified."
            if manual_count: message += f" {manual_count} suggestions still need manual entry."
            if self.step_adjustments:
                message += f" {len(self.step_adjustments)} targets used the nearest available slider value."
                for ident, adjustment in self.step_adjustments.items():
                    self.staged["targets"][ident] = {"value": adjustment["value"], "unit": adjustment["unit"]}
                self.staged["step_adjustments"] = deepcopy(self.step_adjustments)
            self.phase("done", 9, message=message)
        self._write_operation_report("verified", bundle)

    def _write_operation_report(self, status, before=None, error=""):
        self._feel_cache_key = None
        if not self.bundle:
            return
        try:
            if not self.history: raise ValueError('Tune history is unavailable.')
            if status == 'scanned':
                self.history.save(self.bundle, 'scan:' + self.bundle['id'])
            elif status == 'verified':
                self.history.save(self.bundle, 'apply:' + self.session, 'applied', self.operation_context)
            elif before:
                self.history.save(before, 'failed:' + self.session, 'interrupted',
                                  {**self.operation_context, 'error': error, 'uncertain': status == 'partial'}, time.time())
            self.history_error = ''
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
            self.history_error = f'Could not save tune history: {exc}'
        filename = f"{self.session}-compiled.json"
        report = {"status": status, "error": error, "before": before, "after": deepcopy(self.bundle),
                  "changed_pages": list(self.changed_pages), "page_status": dict(self.page_status),
                  "updated_pages": deepcopy(self.updated_pages), "last_verified": deepcopy(self.current_page),
                  "step_adjustments": deepcopy(self.step_adjustments),
                  "applied_tune_id": self.applied_tune_id,
                  "apply_metrics": deepcopy(self.apply_metrics), "fast_apply": self.fast_apply,
                  "tune_context": deepcopy(self.operation_context),
                  "manual": deepcopy(self.operation_manual)}
        try:
            (self.folder / filename).write_text(json.dumps(report, indent=2), encoding="utf-8")
        except OSError as exc:
            self.publish(self.status, f"Could not save the operation report: {exc}")
            return
        with self.lock:
            self.evidence.insert(0, {"url": "/scans/" + filename, "status": status,
                                     "before": before["pages"][0]["image"] if before and before["pages"] else None,
                                     "after": self.current_page["image"] if self.current_page else None})
            self.evidence = self.evidence[:10]

    def _log_review(self, exc, action, progress, plan, before, changed):
        """Persist the failure before temporary screenshots are cleaned up."""
        try:
            car = self.operation_car or self.bundle or self.installed_build or self.recording or {}
            raw = getattr(self.ocr, 'last_tuning_raw', None)
            source_phase = progress.get('resume_phase',progress.get('phase'))
            if getattr(self, 'last_upgrade_raw', None) and (source_phase in ('parts','opening_tune','starting')
                    or progress.get('phase')=='paused' and self._recovery_kind=='parts'):
                raw = self.last_upgrade_raw
            attachments = []
            captured = getattr(self, 'last_capture', None)
            if captured and captured.exists():
                attachments.append(('capture.png', captured, 'last captured game frame at the failure'))
            elif (self.folder / f'{self.session}-working.png').exists():
                attachments.append(('capture.png', self.folder / f'{self.session}-working.png', 'last captured game frame at the failure'))
            attachments.append(('last-verified.png', self.folder / f'{self.session}-verified.png', 'last verified frame, may precede the error'))
            report = {'error_name': type(exc).__name__, 'message': str(exc), 'action': action,
                'record_mode': self.active_record_mode, 'phase': progress.get('phase'), 'page': progress.get('page'),
                'car_name': car.get('car_name'), 'pi': car.get('pi'), 'changed': changed,
                'traceback': ''.join(traceback.format_exception(exc)), 'progress': progress,
                'page_status': deepcopy(self.page_status), 'plan': plan, 'before': before,
                'partial_recording': deepcopy(self.bundle), 'last_verified': deepcopy(self.current_page),
                'ocr': raw if isinstance(raw, dict) else None, 'installed_build': deepcopy(self.installed_build),
                'step_adjustments': deepcopy(self.step_adjustments), 'metrics': deepcopy(self.apply_metrics),
                'fast_apply': self.fast_apply, 'pending_keys': list(self._pending_keys), 'app_version': 42,
                'capture_identity_note': deepcopy(getattr(self, 'capture_identity_note', None)),
                'recovery':deepcopy(progress.get('recovery')),
                'competing_readings':deepcopy(getattr(exc,'readings',None)),
                'layout_evidence':deepcopy(getattr(exc,'evidence',None)),
                'game_reference': deepcopy(reference.source),
                'evidence_note': 'No new screen capture is taken after stopping. Evidence comes from the operation itself.'}
            self.errors.save(self.session, report, attachments)
            self.error_log_error = ''
        except Exception as log_error:
            self.error_log_error = f'Could not save error evidence: {log_error}'

    def snapshot(self):
        result = super().snapshot()
        with self.lock:
            bundle = deepcopy(self.bundle)
            staged = deepcopy(self.staged)
            if bundle:
                for page in bundle["pages"]:
                    for field in page["fields"]:
                        try: field["target"] = target_for(field, staged["targets"]) if staged else None
                        except ControlError: field["target"] = None
            result.update(bundle=bundle, progress=deepcopy(self.progress), page_status=dict(self.page_status),
                          completion=self.completion, manual=deepcopy(staged["manual"]) if staged else [])
            record = self.recording
            result["recording"] = ({"id": record["id"], "car_name": record["car_name"], "pi": record["pi"],
                "identity": record.get("identity"), "scanned_at": record["scanned_at"],
                "context_signature": record.get('context_signature'),
                "count": len(recorded_fields(record)), "capabilities": capabilities(record),
                "installed_build": deepcopy(record.get("installed_build")),
                "fresh": bool(bundle and bundle["complete"] and bundle.get('identity') is not None and bundle["id"] == record["id"] and time.time() - bundle["scanned_at"] <= 1800)} if record else None)
            result["recording_error"] = self.recording_error
            result["step_adjustments"] = deepcopy(self.step_adjustments)
            result["applied_tune_id"] = self.applied_tune_id
            result["installed_build"] = deepcopy(self.installed_build)
            result["fast_apply"] = self.fast_apply
            result["record_mode"] = self.record_mode
            result["active_record_mode"] = self.active_record_mode
            result["active_action"] = self.active_action
            result['operation_car'] = deepcopy(self.operation_car)
            result['operation_id'] = getattr(self, 'session', None) if self.active_action else None
            result['paused'] = self.paused
            result['resume_pending'] = self.resume_at is not None
            # Expose the existing monotonic wait as a browser-readable deadline.
            result['resume_ends_at'] = (time.time() + max(0, self.resume_at - time.monotonic())
                                        if self.busy and self.paused and self.resume_at is not None else None)
            result["requires_full_capture"] = self.requires_full_capture
            result["apply_metrics"] = deepcopy(self.apply_metrics)
            result["history_error"] = self.history_error
            result['error_log_error'] = self.error_log_error
            result['scan_storage'] = deepcopy(self.scan_storage)
            result['prepared_tune_id'] = staged.get('tune_id') if staged else None
            if record and self.history:
                key = (record['id'], record.get('scanned_at'), (bundle or {}).get('id'),
                       (bundle or {}).get('scanned_at'), (bundle or {}).get('complete'), self.completion)
                if key != self._feel_cache_key:
                    try:
                        self._feel_cache = self.history.feel_context(record, bundle)
                        self._feel_cache_key = key
                    except (OSError, sqlite3.Error, ValueError, KeyError):
                        self._feel_cache = None
                result['feel_context'] = deepcopy(self._feel_cache)
            else:
                result['feel_context'] = None
        return result
