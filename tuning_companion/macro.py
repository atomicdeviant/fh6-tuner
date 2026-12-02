"""User-triggered, screenshot-verified tuning operations."""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import threading
import time
import uuid

from .ocr import WindowsOCR
from .car_identity import same_screen_car
from .screen_reader import OCRValueConflict, OCRReadIncomplete, read_page, target_for, tune_targets
from .screen_layout import ScreenUnreadable
from .windows_control import ControlError, Hotkeys, WindowsGame, RecheckAfterPause


def values(page):
    return {f["id"]: (f["value"], f["unit"]) for f in page["fields"]}


def same_page(expected, actual):
    if actual['page'] != expected['page'] or not same_screen_car(expected, actual):
        raise ControlError("Stopped: the car, tuning tab or layout changed. Scan again.")
    if {f["id"] for f in actual["fields"]} != {f["id"] for f in expected["fields"]}:
        raise ControlError("Stopped: the visible settings changed. Scan again.")
    if {f['id']:bool(f.get('locked')) for f in expected['fields']} != {f['id']:bool(f.get('locked')) for f in actual['fields']}:
        raise ControlError('Stopped: the adjustable parts changed. Record Tune again.')
    if any(f["value"] is not None and f["appearance"] not in ("selected", "available") for f in actual["fields"]):
        raise ControlError("Stopped: a setting looks locked or is covered by another window.")
    if sum(f["appearance"] == "selected" for f in actual["fields"]) != 1:
        raise ControlError("Stopped: the highlighted tuning row is unclear.")


class PageApplier:
    """Adapter-independent control loop, tested with a simulated game."""
    def __init__(self, observe, press, guard, stop, progress=lambda message: None, *, fast=False, rapid_press=None, recover=None):
        self.observe, self.press, self.guard = observe, press, guard
        self.stop, self.progress = stop, progress
        self.presses = 0
        self.changed = False
        self.rounded = {}
        self.fast, self.rapid_press = fast, rapid_press or press
        self.reads = self.bursts = self.fallbacks = 0
        self.recover = recover

    def check(self):
        if self.stop.is_set():
            raise ControlError("Stopped by you. Review the current values before continuing.")
        self.guard()

    def stable(self, expected):
        while True:
            self.check()
            first = self.observe()
            self.reads += 1
            for attempt in range(3):
                self.check()
                second = self.observe()
                self.reads += 1
                same_page(expected, first)
                same_page(expected, second)
                if values(first) == values(second) and first['selected'] == second['selected']:
                    return second
                if attempt < 2: first = second
            error = ScreenUnreadable('Screenshot readings disagree. Keep the current tuning row visible.', second.get('selected'),
                {'first':first,'second':second})
            if not self.recover: raise error
            self.recover(error)

    def key(self, key, rapid=False):
        self.check()
        if self.presses >= 1200:
            raise ControlError("Stopped after the per-page input limit. Scan the remaining settings again.")
        # Input can be sent before the adapter raises on cancellation.
        # Record the attempt first so a partial update is never hidden.
        if key in ("left", "right"):
            self.changed = True
        self.presses += 1
        (self.rapid_press if rapid else self.press)(key)

    def apply(self, baseline, targets):
        page = self.stable(baseline)
        if values(page) != values(baseline):
            raise ControlError("Values changed since your scan. Scan again before applying.")
        planned = [(f["id"], target_for(f, targets)) for f in page["fields"] if f["id"] in targets and f["value"] is not None]
        if any(f["id"] in targets and f["value"] is None for f in page["fields"]):
            raise ControlError("A requested setting is locked or unreadable. Correct the installed-parts profile and generate a new tune.")
        if not planned:
            raise ControlError("No numeric targets on this page. Generate a tune for the installed adjustable parts.")
        for ident, target in planned:
            # FH6 allows selection of a locked row, such as front aero. Keep
            # it in the navigation order while excluding it from numeric targets.
            ids = [f["id"] for f in page["fields"]]
            for _ in range(len(ids) + 1):
                self.check()
                if page["selected"] == ident:
                    break
                before = values(page)
                current_index = ids.index(page["selected"])
                target_index = ids.index(ident)
                direction = "down" if target_index > current_index else "up"
                self.key(direction)
                next_page = self.stable(page)
                wanted_index = current_index + (1 if direction == "down" else -1)
                if values(next_page) != before or next_page["selected"] != ids[wanted_index]:
                    raise ControlError("Stopped: row navigation did not match the screenshot.")
                page = next_page
            if page["selected"] != ident:
                raise ControlError("Could not select the intended tuning row.")
            measured, consistent, precise = None, 0, not self.fast
            for _ in range(1000):
                field = next(f for f in page["fields"] if f["id"] == ident)
                current = field["value"]
                self.progress(f"{field['label']}: {current:g} → {target:g} {field['unit']}")
                if abs(target - current) < 10 ** (-field["decimals"]) * .05:
                    break
                direction = 1 if target > current else -1
                before = values(page)
                count = 1
                if not precise and consistent >= 2 and measured:
                    # Leave at least two observed steps for individual readback.
                    count = max(1, min(6, int((abs(target - current) + 1e-6) / measured) - 2))
                if count > 1:
                    self.bursts += 1
                for tap in range(count):
                    try:
                        self.key("right" if direction > 0 else "left", rapid=count > 1)
                    except RecheckAfterPause:
                        # The adapter did not send this tap. Read the taps that
                        # did land, then remeasure from the observed value.
                        count = tap
                        precise, consistent = True, 0
                        self.fallbacks += 1
                        break
                next_page = self.stable(page)
                after = values(next_page)
                if next_page["selected"] != ident or any(after[k] != v for k, v in before.items() if k != ident):
                    raise ControlError("Stopped: an unexpected setting changed. Check the before/after screenshots.")
                new_value, new_unit = after[ident]
                if new_value is None:
                    raise ControlError("Stopped: the changed value became unreadable. No further input was sent.")
                delta = round((new_value - current) * direction, 6)
                if new_unit != field["unit"] or delta < 0:
                    raise ControlError("Stopped: the slider did not move as expected. It may be at its limit or the game may have ignored input.")
                if count == 0:
                    if after != before:
                        raise ControlError('The tuning value changed while paused. Record the current tune again.')
                    page = next_page
                    continue
                if delta == 0 and count == 1:
                    if not measured:
                        raise ControlError('Stopped: the slider did not move as expected. No step has been measured for this control.')
                    # A limit is accepted only after an observed step, an inward
                    # probe, its verified return, and a second outward readback.
                    inward = 'left' if direction > 0 else 'right'
                    outward = 'right' if direction > 0 else 'left'
                    self.key(inward)
                    probe = self.stable(next_page)
                    probe_values = values(probe)
                    if (probe['selected'] != ident or probe_values[ident][1] != new_unit
                            or probe_values[ident][0] is None or (current-probe_values[ident][0])*direction <= 0
                            or any(probe_values[k] != before[k] for k in before if k != ident)):
                        raise ControlError('Stopped: could not confirm the slider limit. Record Tune again.')
                    self.key(outward)
                    restored = self.stable(probe)
                    if restored['selected'] != ident or values(restored) != before:
                        raise ControlError('Stopped: could not restore the value while checking its limit.')
                    self.key(outward)
                    endpoint = self.stable(restored)
                    end_values = values(endpoint)
                    if endpoint['selected'] != ident or any(end_values[k] != before[k] for k in before if k != ident):
                        raise ControlError('Stopped: another setting changed during the limit check.')
                    if end_values[ident] != before[ident]:
                        raise ControlError('Stopped: the slider limit could not be confirmed. No endpoint was assumed.')
                    self.rounded[ident] = {'id':ident,'label':field['label'],'requested':target,'value':current,
                        'unit':field['unit'],'decimals':field['decimals'],'reason':'observed slider limit'}
                    self.progress(f"{field['label']}: using this car's verified slider limit, {current:g} {field['unit']}.")
                    page = endpoint
                    break
                if count > 1:
                    if abs(delta - measured * count) > 1e-5 or delta > abs(target - current) + 1e-5:
                        # A dropped tap, changed increment or overshoot invalidates
                        # calibration. A burst is never treated as one slider step.
                        precise, consistent = True, 0
                        self.fallbacks += 1
                        self.progress(f"{field['label']}: switching to individual clicks after unexpected movement.")
                    page = next_page
                    continue
                consistent = consistent + 1 if measured is not None and abs(delta - measured) < 1e-5 else 1
                measured = delta
                if delta > abs(target - current) + 1e-5:
                    # Display precision is not the game's step size. Metric
                    # conversions can also alternate increments. Once the game
                    # brackets the target, use the closer observed endpoint.
                    if abs(target - current) <= abs(target - new_value):
                        self.key("left" if direction > 0 else "right")
                        restored = self.stable(next_page)
                        if restored["selected"] != ident or values(restored) != before:
                            raise ControlError("Stopped: could not verify the return to the nearer slider value.")
                        next_page = restored
                    settled = values(next_page)[ident][0]
                    self.rounded[ident] = {"id": ident, "label": field["label"], "requested": target,
                                           "value": settled, "unit": field["unit"], "decimals": field["decimals"]}
                    self.progress(f"{field['label']}: using nearest verified value {settled:g} {field['unit']} (requested {target:g}).")
                    page = next_page
                    break
                page = next_page
            else:
                raise ControlError("Stopped at the slider input limit.")
        verified = self.stable(page)
        if values(verified) != values(page):
            raise ControlError("Stopped: final values changed after the update. Scan again.")
        return verified


class MacroController:
    def __init__(self, folder, telemetry, game_factory=WindowsGame, ocr_factory=WindowsOCR):
        self.folder = Path(folder)
        self.telemetry = telemetry
        self.game_factory, self.ocr_factory = game_factory, ocr_factory
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.hotkeys = None
        self.game = self.ocr = None
        self.worker = None
        self.enabled = False
        self.closed = False
        self.busy = False
        self.countdown_ends_at = None
        self.status = "Ready to capture."
        self.error = ""
        self.scan = None
        self.staged = None
        self.latest_tune = None
        self.revision = 0
        self.sequence = 0
        self.evidence = []
        self.window = None
        self.applier = None

    def publish(self, message, error=""):
        with self.lock:
            self.status, self.error = message, error
            self.revision += 1

    def register_tune(self, tune, generation):
        ident = uuid.uuid4().hex
        with self.lock:
            self.stop_event.set()
            self.staged = None
            self.latest_tune = {"id": ident, "tune": deepcopy(tune), "generation": generation}
            self.revision += 1
        return ident

    def invalidate(self):
        with self.lock:
            self.stop_event.set()
            self.staged = self.latest_tune = None
            self.publish("Prepared tune cleared. Generate and prepare the current build.")

    def enable(self, enabled):
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be true or false")
        with self.lock:
            if self.closed:
                raise ValueError("The companion is closing.")
            if not enabled:
                self.enabled = False
                self.stop_event.set()
                self.staged = None
                self.publish("Hotkeys disabled.")
                if self.hotkeys:
                    self.hotkeys.close()
                    self.hotkeys = None
                return
            if self.enabled:
                return
            self.game = self.game_factory()
            self.ocr = self.ocr or self.ocr_factory()
            self.hotkeys = Hotkeys(self.hotkey)
            self.hotkeys.start()
            if self.hotkeys.error:
                error = self.hotkeys.error
                self.hotkeys.close()
                self.hotkeys = None
                raise ControlError(error)
            self.enabled = True
            self.publish("Capture controls ready.")

    def identity(self):
        state = self.telemetry.snapshot()
        if not state["car"]:
            raise ControlError("Drive briefly with Data Out enabled so APEX can identify the current car, then return to Tune Car.")
        return state["car"]["signature"], state["generation"], state["car"]["pi"]

    def check_identity(self, expected):
        if self.identity() != expected:
            raise ControlError("Stopped: telemetry detected a different car or build. Generate a new tune.")

    def stage(self, tune_id):
        identity = self.identity()
        with self.lock:
            if self.busy:
                raise ValueError("Wait for the current operation to finish.")
            if not self.scan or not self.latest_tune or self.latest_tune["id"] != tune_id:
                raise ValueError("Scan a page and generate a current tune before preparing it.")
            saved = self.latest_tune
            tune = saved["tune"]
            if (tune["signature"] != identity[0] or saved["generation"] != identity[1]
                    or tuple(self.scan["identity"]) != identity):
                raise ValueError("The scan and tune must belong to the current live car. Manual builds cannot send game input.")
            self.staged = {"identity": identity, "car_name": self.scan["car_name"],
                           "targets": tune_targets(tune), "name": tune["style_name"] + " / " + tune["profile"]["build_name"]}
            self.publish("Tune prepared for Launch.")

    def hotkey(self, action):
        try:
            if action == "stop":
                self.stop()
            else:
                self.start(action)
        except (ValueError, ControlError) as exc:
            self.publish("No action taken.", str(exc))

    def stop(self):
        self.stop_event.set()
        self.publish("Stop requested. No further changes will be sent.")

    def start(self, action, delay=0):
        if action not in ("scan", "apply", "test"):
            raise ValueError("Unknown screenshot action")
        with self.lock:
            if not self.enabled or self.closed:
                raise ValueError("Enable capture controls first.")
            if self.busy:
                raise ValueError("A capture operation is already running.")
            if action == "apply" and (not self.staged or not self.scan):
                raise ValueError("Scan a tuning page and prepare a generated tune first.")
            if action == "test" and not self.scan:
                raise ValueError("Scan a tuning page first.")
            self.busy = True
            self.stop_event.clear()
            self.countdown_ends_at = time.time() + delay if delay else None
            self.publish(f"Switch to FH6. Starting in {delay:g} seconds…" if delay else "Reading FH6…")
            self.worker = threading.Thread(target=self._run, args=(action, delay), daemon=True, name="apex-screen-worker")
            self.worker.start()

    def observe(self):
        # An animated menu can produce missing values/units or conflicting OCR
        # passes. Recheck a fresh frame without input; never vote away a digit or
        # substitute the requested target. PageApplier still requires two
        # independently accepted screenshots before the next input.
        for attempt in range(3):
            if self.stop_event.is_set():
                raise ControlError("Stopped by you.")
            if self.window is not None:
                self.game.guard(self.window)
            self.sequence += 1
            filename = f"{self.session}-{'initial' if self.sequence == 1 else 'working'}.png"
            path = self.folder / filename
            self.window = self.game.capture(path, self.window)
            self.last_capture = path
            try:
                if hasattr(self.ocr, 'set_frame'):
                    self.ocr.set_frame(self.game.pixels, self.game.size)
                raw = self.ocr.read_tuning(path)
                if hasattr(self.game, 'set_layout'):
                    self.game.set_layout(raw.get('layout'))
                self.game.guard(self.window)
                if self.stop_event.is_set():
                    raise ControlError("Stopped by you.")
                page = read_page(raw, self.game.row_appearance, getattr(self.game, 'row_locked', None))
            except (OCRValueConflict, OCRReadIncomplete, ScreenUnreadable) as exc:
                if self.stop_event.is_set():
                    raise ControlError("Stopped by you.") from exc
                self.game.guard(self.window)
                if attempt == 2:
                    # Working images are cleaned up at the end of an operation.
                    # Keep the actual failed frame and its readings separately
                    # from the last good screenshot for diagnosis.
                    try:
                        shutil.copyfile(path, self.folder / f"{self.session}-failed.png")
                        (self.folder / f"{self.session}-failed-ocr.json").write_text(
                            json.dumps({"error": str(exc), "attempts": attempt + 1,
                                        "field": exc.label, "readings": exc.readings,
                                        "ocr": exc.ocr}, indent=2), encoding="utf-8")
                    except OSError:
                        pass  # A diagnostic write failure must not mask the stop.
                    raise
                if self.stop_event.wait(.15 * (attempt + 1)):
                    raise ControlError("Stopped by you.") from exc
                continue
            break
        page["image"] = "/scans/" + filename
        if self.sequence > 1:
            verified = self.folder / f"{self.session}-verified.png"
            shutil.copyfile(path, verified)
            page["image"] = "/scans/" + verified.name
        # Keep initial/working/verified images, plus a failed OCR frame if any,
        # rather than one full screenshot for every key press.
        self.current_page = page
        self.last_image = path
        return page

    def _run(self, action, delay):
        self.applier = None
        try:
            if self.stop_event.wait(delay):
                raise ControlError("Stopped by you.")
            self.game.wait_modifiers(self.stop_event)
            identity = self.identity()
            self.window = None
            self.session = uuid.uuid4().hex
            self.sequence = 0
            self.folder.mkdir(parents=True, exist_ok=True)
            if action == "scan":
                page = self.observe()
                if page["pi"] != identity[2]:
                    raise ControlError("Screenshot PI does not match telemetry. Drive briefly and scan again.")
                self.check_identity(identity)
                page["identity"] = identity
                page["scanned_at"] = time.time()
                # Two reads must agree before exposing targets for application.
                again = self.observe()
                if values(page) != values(again) or page["car_name"] != again["car_name"] or page["page"] != again["page"]:
                    raise ControlError("The two scan readings disagree. Scan again after the menu settles.")
                with self.lock:
                    self.scan = page
                    if self.staged and (tuple(self.staged["identity"]) != identity or self.staged["car_name"] != page["car_name"]):
                        self.staged = None
                    self.publish(f"Read {page['title']}: {len(page['fields'])} settings. " + ("Prepared targets ready for Launch." if self.staged else "Generate your tune to prepare an update."))
            else:
                with self.lock:
                    staged, baseline = deepcopy(self.staged), deepcopy(self.scan)
                testing = action == "test"
                if testing:
                    selected = next((f for f in baseline["fields"] if f["id"] == baseline["selected"]), None)
                    if not selected or selected["value"] is None:
                        raise ControlError("Select an unlocked numeric setting and scan it before testing controls.")
                    if baseline["page"] not in ("tires", "damping", "alignment", "brakes", "differential", "gearing", "arb"):
                        raise ControlError("Test controls on Tires or Differential, where a single display increment is supported.")
                    original = {selected["id"]: {"value": selected["value"], "unit": selected["unit"]}}
                    step = 10 ** -selected["decimals"]
                    target = round(selected["value"] + (step if selected["value"] <= 0 else -step), selected["decimals"])
                    staged = {"identity": tuple(baseline["identity"]), "car_name": baseline["car_name"],
                              "targets": {selected["id"]: {"value": target, "unit": selected["unit"]}}, "name": "One-step control test with restoration"}
                if not staged or not baseline:
                    raise ControlError("The prepared tune was cleared.")
                self.check_identity(tuple(staged["identity"]))
                if (tuple(baseline["identity"]) != identity or baseline["car_name"] != staged["car_name"]
                        or time.time() - baseline["scanned_at"] > 600):
                    raise ControlError("Scan this car's current tuning page again before applying.")
                self.applier = PageApplier(self.observe,
                    lambda key: self._press(key),
                    lambda: self._guard(tuple(staged["identity"])), self.stop_event, self.publish)
                result = self.applier.apply(baseline, staged["targets"])
                if testing:
                    result = self.applier.apply(result, original)
                result["identity"], result["scanned_at"] = identity, time.time()
                report = {"before": baseline, "after": result, "key_presses": self.applier.presses,
                          "status": "verified", "prepared_tune": staged["name"]}
                self._save_report(report)
                with self.lock:
                    self.scan = result
                    self.publish("Control test passed. The original value was restored and verified." if testing else f"{result['title']} verified.")
        except Exception as exc:
            if action in ("apply", "test") and self.applier and self.applier.changed:
                try:
                    self._save_report({"before": baseline, "after": getattr(self, "current_page", None),
                                       "status": "partial", "error": str(exc), "key_presses": self.applier.presses})
                except OSError:
                    pass
            with self.lock:
                if action == "scan": self.scan = None
                if action in ("apply", "test"): self.staged = None
                self.publish("Stopped. Review the current game values." if self.applier and self.applier.changed else "No settings changed.", str(exc))
        finally:
            if hasattr(self, "session"):
                try:
                    (self.folder / f"{self.session}-working.png").unlink(missing_ok=True)
                except OSError:
                    pass
            with self.lock:
                self.busy = False
                self.revision += 1

    def _press(self, key):
        self.game.key(key, self.window, self.stop_event)
        if self.stop_event.wait(.10):
            raise ControlError("Stopped by you.")

    def _press_fast(self, key):
        self.game.key(key, self.window, self.stop_event)
        if self.stop_event.wait(.035):
            raise ControlError("Stopped by you.")

    def _guard(self, identity):
        self.check_identity(identity)
        if self.window:
            self.game.guard(self.window)

    def _save_report(self, report):
        path = self.folder / f"{self.session}-report.json"
        path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        with self.lock:
            self.evidence.insert(0, {"url": "/scans/" + path.name, "status": report["status"],
                                     "before": report["before"]["image"],
                                     "after": (report.get("after") or {}).get("image")})
            self.evidence = self.evidence[:10]

    def snapshot(self):
        with self.lock:
            page = deepcopy(self.scan)
            staged = deepcopy(self.staged)
            if page:
                for field in page["fields"]:
                    try:
                        field["target"] = target_for(field, staged["targets"]) if staged else None
                    except ControlError:
                        field["target"] = None
            return {"supported": os.name == "nt", "enabled": self.enabled, "busy": self.busy,
                    "countdown_ends_at": self.countdown_ends_at if self.busy else None,
                    "status": self.status, "error": self.error, "revision": self.revision,
                    "scan": page, "prepared": staged["name"] if staged else None,
                    "evidence": deepcopy(self.evidence)}

    def close(self):
        self.closed = True
        self.stop_event.set()
        if self.hotkeys:
            self.hotkeys.close()
        if self.worker:
            self.worker.join(3)
        if self.ocr:
            self.ocr.close()
