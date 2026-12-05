"""Standard-library local web companion with a loopback-only control API."""
from __future__ import annotations

import argparse
import errno
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import threading
import uuid
import webbrowser

from .engine import DEFAULT_PROFILE, STYLES, build_tune, manual_sheet, driving_feedback, tune_text, validate_profile
from .telemetry import Telemetry
from .control_error import ControlError
from .drive_modes import public_modes, build_recorded_tune
from .guidance import public_guidance
from .drift import public_problems
from .improve import assess_drive
from .mode_improvements import public_improvements
from .game_data import reference
from .studio import StudioStore
from .local_runtime import DEFAULT_PORT, DEFAULT_UDP_PORT, Endpoint, endpoint_ready, write_endpoint
from .app_runtime import default_data_dir, invite_beta

ROOT = Path(__file__).resolve().parent.parent
UI = Path(__file__).resolve().parent / "ui"
LIVE_ROUTES = ("/api/macro", "/api/recording", "/api/drive-tune", "/api/improve",
               "/api/garage", "/api/errors", "/api/studio/launch", "/scans")
MANUAL_INPUTS = ("name", "build_name", "weight_kg", "front_percent", "drivetrain", "compound",
                 "front_width", "rear_width", "tire_diameter", "redline", "gears")


class ProfileStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.error = ""
        self.profiles = {}
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if data.get("version") != 1 or not isinstance(data.get("profiles"), dict):
                    raise ValueError("Unrecognized profile file format")
                for ident, item in data["profiles"].items():
                    if not isinstance(item.get("signature"), str):
                        raise ValueError("Invalid saved build signature")
                    item["profile"] = validate_profile(item["profile"])
                self.profiles = data["profiles"]
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                self.error = f"Saved profiles could not be loaded. The file is preserved at {self.path}. {exc}"

    def all(self):
        with self.lock:
            return json.loads(json.dumps(self.profiles))

    def save(self, signature, profile, ident=None):
        with self.lock:
            if self.error:
                raise ValueError(self.error)
            if not isinstance(signature, str) or not signature or len(signature) > 100:
                raise ValueError("Invalid car signature.")
            profile = validate_profile(profile)
            if ident is not None and ident not in self.profiles:
                raise ValueError("That saved build no longer exists. Save as a new build.")
            if ident and self.profiles[ident]["signature"] != signature:
                raise ValueError("Cannot overwrite a build belonging to another car.")
            if len(self.profiles) >= 1000 and not ident:
                raise ValueError("Profile limit reached. Back up the profiles file before starting a new garage.")
            ident = ident or uuid.uuid4().hex
            updated = dict(self.profiles)
            updated[ident] = {"signature": signature, "profile": profile,
                              "saved_at": datetime.now(timezone.utc).isoformat()}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"version": 1, "profiles": updated}, indent=2, allow_nan=False), encoding="utf-8")
            os.replace(temporary, self.path)
            self.profiles = updated
            return ident


class CompanionServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    allow_reuse_port = False

    def __init__(self, port=DEFAULT_PORT, udp_port=DEFAULT_UDP_PORT, data_dir=None, *, auto_port=False, instance_id=None):
        self.auto_port = auto_port
        self.instance_id = instance_id or uuid.uuid4().hex
        self.token = secrets.token_urlsafe(32)
        self.operation_lock = threading.RLock()
        self.store = ProfileStore(Path(data_dir or default_data_dir(ROOT)) / "profiles.json")
        self.studio = StudioStore(self.store.path.parent / 'studio' / 'projects.sqlite3')
        self.telemetry = Telemetry(udp_port, evidence_path=self.store.path.parent / 'boost-evidence.json')
        if not invite_beta():
            from .garage import GarageController
            from .studio_launch import StudioLaunch
            self.studio_launch = StudioLaunch(self.store.path.parent / 'studio' / 'launches')
            self.macro = GarageController(self.store.path.parent / "scans", self.telemetry)
        super().__init__(("127.0.0.1", port), Handler)
        self.url = f"http://127.0.0.1:{self.server_port}"

    def server_bind(self):
        # On Windows, allow_reuse_address=False alone does not stop another
        # process using SO_REUSEADDR from taking over this same listening port.
        if os.name == 'nt':
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            super().server_bind()
        except OSError as exc:
            busy = exc.errno in (errno.EADDRINUSE, errno.EACCES) or getattr(exc, 'winerror', None) in (10048, 10013)
            if not self.auto_port or not busy or self.server_address[1] == 0:
                raise
            # Bind port zero directly, without a check-then-bind race.
            self.server_address = ('127.0.0.1', 0)
            super().server_bind()

    def server_close(self):
        if not invite_beta():
            self.studio_launch.close()
            self.macro.close()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    server: CompanionServer

    def log_message(self, *args):
        pass

    def deny_live_beta_route(self):
        path = self.path.split('?', 1)[0]
        if invite_beta() and any(path == route or path.startswith(route + '/') for route in LIVE_ROUTES):
            self.respond({"error": "Game automation is unavailable in the APEX invite beta."}, 403)
            return True
        return False

    def respond(self, value, code=200):
        content = json.dumps(value, allow_nan=False).encode("utf-8")
        self.send_content(content, "application/json; charset=utf-8", code)

    def send_content(self, content, mime, code=200):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        try:
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def host_allowed(self):
        if self.headers.get("Host") not in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"):
            self.respond({"error": "Localhost access only."}, 403)
            return False
        return True

    def download_errors(self, ident=None):
        with self.server.macro.errors.export(ident) as archive:
            archive.seek(0, 2); size = archive.tell(); archive.seek(0)
            self.send_response(200)
            self.send_header('Content-Type', 'application/zip')
            self.send_header('Content-Disposition', f'attachment; filename="APEX-errors-{ident or "all"}.zip"')
            self.send_header('Content-Length', str(size))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            shutil.copyfileobj(archive, self.wfile, length=64 * 1024)

    def do_GET(self):
        if not self.host_allowed() or self.deny_live_beta_route():
            return
        if self.path.partition('?')[0].rstrip('/') == '/advanced':
            self.send_response(302)
            self.send_header('Location', '/')
            self.send_header('Content-Length', '0')
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
        elif self.path == "/api/state":
            snapshot = self.server.telemetry.snapshot()
            self.respond({**snapshot, "csrf_token": self.server.token,
                          "feedback": {style: driving_feedback(snapshot["summary"], style) for style in STYLES},
                          "profiles": self.server.store.all(), "storage_error": self.server.store.error})
        elif self.path == '/api/studio/launch':
            self.respond(self.server.studio_launch.snapshot())
        elif self.path == '/api/studio/projects' or re.fullmatch(r'/api/studio/projects/[a-f0-9]{32}', self.path):
            try:
                self.respond({'projects': self.server.studio.list()} if self.path == '/api/studio/projects' else self.server.studio.get(self.path.rsplit('/', 1)[-1]))
            except (ValueError, OSError, sqlite3.Error) as exc:
                self.respond({'error': str(exc)}, 400)
        elif self.path == "/api/macro":
            self.respond(self.server.macro.snapshot())
        elif self.path == "/api/config":
            self.respond({"invite_beta": invite_beta(), "default_udp_port": DEFAULT_UDP_PORT,
                          "defaults": DEFAULT_PROFILE, "styles": STYLES, "drive_modes": public_modes(), "drift_problems": public_problems(), "improve_problems": public_improvements(), "guidance": public_guidance()})
        elif self.path == '/api/garage' or re.fullmatch(r'/api/garage/entries/[a-f0-9]{32}', self.path):
            try:
                history = self.server.macro.history
                if not history: raise ValueError(self.server.macro.history_error or 'Tune history is unavailable.')
                self.respond(history.summary() if self.path == '/api/garage' else history.get(self.path.rsplit('/', 1)[-1]))
            except (OSError, sqlite3.Error, ValueError) as exc:
                self.respond({'error': str(exc)}, 400)
        elif self.path == '/api/errors':
            self.respond({**self.server.macro.errors.summary(), 'storage_error': self.server.macro.error_log_error})
        elif self.path == '/api/errors/export.zip' or re.fullmatch(r'/api/errors/[a-f0-9]{32}/export.zip', self.path):
            try: self.download_errors(None if self.path == '/api/errors/export.zip' else self.path.split('/')[3])
            except (OSError, ValueError, KeyError): self.respond({'error': 'Error export unavailable.'}, 404)
        elif re.fullmatch(r'/api/errors/[a-f0-9]{32}(?:/[a-z0-9-]+\.(?:png|jpg|json))?', self.path):
            pieces = self.path.split('/')
            try:
                if len(pieces)==4: self.respond(self.server.macro.errors.get(pieces[3]))
                else:
                    file = self.server.macro.errors.attachment(pieces[3], pieces[4])
                    mime = {'.png':'image/png','.jpg':'image/jpeg','.json':'application/json'}[file.suffix]
                    self.send_content(file.read_bytes(), mime)
            except (OSError, ValueError, KeyError): self.respond({'error': 'Error evidence not found.'}, 404)
        elif self.path == '/api/game-reference':
            self.respond(reference.library())
        elif self.path == "/api/health":
            self.respond({"app": "fh6-tuning-companion", "version": 43,
                          "instance_id": self.server.instance_id, "invite_beta": invite_beta(),
                          "udp_port": self.server.telemetry.port})
        elif self.path == '/guidance/tested-drift':
            self.send_content((Path(__file__).parent.parent / 'docs/forza_drift_autotuner_guidance.md').read_bytes(), 'text/plain; charset=utf-8')
        elif self.path.startswith("/scans/"):
            filename = self.path.removeprefix("/scans/")
            folder = self.server.macro.folder.resolve()
            target = (folder / filename).resolve()
            if (not re.fullmatch(r"[a-f0-9]{32}-(?:(?:initial|verified|part-\d{3}|(?:tires|gearing|alignment|arb|springs|damping|aero|brakes|differential)-(?:scan|updated|done))\.png|(?:report|compiled|build)\.json)", filename)
                    or target.parent != folder or not target.is_file()):
                self.respond({"error": "Scan not found"}, 404)
                return
            self.send_content(target.read_bytes(), "image/png" if target.suffix == ".png" else "application/json")
        elif self.path.startswith("/exports/"):
            filename = self.path.removeprefix("/exports/")
            folder = (self.server.store.path.parent / "exports").resolve()
            target = (folder / filename).resolve()
            if (not re.fullmatch(r"FH6-[A-Za-z0-9_-]+\.txt", filename)
                    or target.parent != folder or not target.is_file()):
                self.respond({"error": "Export not found"}, 404)
                return
            self.send_content(target.read_bytes(), "text/plain; charset=utf-8")
        else:
            files = {"/": ("index.html", "text/html; charset=utf-8"),
                     '/studio': ('studio.html', 'text/html; charset=utf-8'),
                     '/studio-raster.js': ('studio-raster.js', 'text/javascript; charset=utf-8'),
                     '/studio.js': ('studio.js', 'text/javascript; charset=utf-8'),
                     '/studio-model.js': ('studio-model.js', 'text/javascript; charset=utf-8'),
                     '/studio.css': ('studio.css', 'text/css; charset=utf-8'),
                     "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json; charset=utf-8"),
                     "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
                     "/pwa.js": ("pwa.js", "text/javascript; charset=utf-8"),
                     "/offline.html": ("offline.html", "text/html; charset=utf-8"),
                     "/offline.js": ("offline.js", "text/javascript; charset=utf-8"),
                     "/pwa.css": ("pwa.css", "text/css; charset=utf-8"),
                     "/icons/apex-192.png": ("icons/apex-192.png", "image/png"),
                     "/icons/apex-512.png": ("icons/apex-512.png", "image/png"),
                     "/icons/apex.svg": ("icons/apex.svg", "image/svg+xml"),
                     "/icons/apex-flag-192.png": ("icons/apex-flag-192.png", "image/png"),
                     "/icons/apex-flag-512.png": ("icons/apex-flag-512.png", "image/png"),
                     "/icons/apex-mondwest.svg": ("icons/apex-mondwest.svg", "image/svg+xml"),
                     "/icons/apex-mondwest-192.png": ("icons/apex-mondwest-192.png", "image/png"),
                     "/icons/apex-mondwest-512.png": ("icons/apex-mondwest-512.png", "image/png"),
                     "/drive.js": ("drive.js", "text/javascript; charset=utf-8"),
                     "/manual.js": ("manual.js", "text/javascript; charset=utf-8"),
                     "/drive.css": ("drive.css", "text/css; charset=utf-8"),
                     "/fonts/VT323-Regular.ttf": ("fonts/VT323-Regular.ttf", "font/ttf"),
                     "/fonts/PPMondwest-Regular.woff2": ("fonts/PPMondwest-Regular.woff2", "font/woff2"),
                     "/fonts/OFL.txt": ("fonts/OFL.txt", "text/plain; charset=utf-8"),
                     "/style.css": ("style.css", "text/css; charset=utf-8")}
            if self.path not in files:
                self.respond({"error": "Not found"}, 404)
                return
            filename, mime = files[self.path]
            self.send_content((UI / filename).read_bytes(), mime)

    def do_POST(self):
        with self.server.operation_lock:
            self._do_POST()

    def _do_POST(self):
        if not self.host_allowed():
            return
        origins = (self.server.url, f"http://localhost:{self.server.server_port}")
        if (self.headers.get("Origin") not in origins
                or not secrets.compare_digest(self.headers.get("X-Companion-Token", ""), self.server.token)):
            self.respond({"error": "Reload the companion before saving changes."}, 403)
            return
        if self.deny_live_beta_route():
            return
        try:
            self.connection.settimeout(5)
            size = int(self.headers.get("Content-Length", "0"))
            maximum = 4194304 if self.path in ('/api/studio/save', '/api/studio/launch') else 65536
            if not 0 < size <= maximum:
                raise ValueError(f"Request must contain at most {maximum // 1024} KB of JSON.")
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Send JSON data.")
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError("Incomplete request.")
            body = json.loads(raw)
            if not isinstance(body, dict):
                raise ValueError("Expected an object.")
            if self.path.startswith('/api/macro/') and self.path != '/api/macro/stop' and self.server.studio_launch.snapshot().get('active'):
                raise ValueError('Wait for Studio launch to finish before changing the game through tuning controls.')
            if self.path == '/api/studio/launch':
                if self.server.macro.snapshot().get('busy'):
                    raise ValueError('Wait for the active tuning operation to finish before launching Studio.')
                self.respond(self.server.studio_launch.start(body))
            elif self.path == '/api/studio/launch/cancel':
                self.respond(self.server.studio_launch.cancel())
            elif self.path == '/api/studio/save':
                self.respond(self.server.studio.save(body))
            elif self.path == '/api/recording/sync':
                with self.server.telemetry.lock:
                    state = self.server.telemetry.snapshot()
                    car = state['car']
                    if (not car or state['status'] not in ('live', 'paused') or body.get('signature') != car['signature']
                            or body.get('generation') != state['generation']):
                        raise ValueError('Wait for the current car to connect.')
                    self.respond(self.server.macro.sync_recording(car, state['generation']))
            elif self.path == '/api/garage/restore':
                with self.server.telemetry.lock:
                    state = self.server.telemetry.snapshot()
                    car = state['car']
                    if (not car or body.get('signature') != car['signature'] or body.get('generation') != state['generation']):
                        raise ValueError('Connect this car and record its current settings before restoring.')
                    if not isinstance(body.get('entry_id'), str) or not re.fullmatch(r'[a-f0-9]{32}', body['entry_id']):
                        raise ValueError('Choose a saved tune.')
                    self.respond(self.server.macro.prepare_restore(body['entry_id'], body.get('recording_id'), car, state['generation']))
            elif self.path == "/api/improve":
                # Read-only: never prepares, clears or applies a tune.
                with self.server.telemetry.lock:
                    state = self.server.telemetry.snapshot()
                    car = state["car"]
                    if (not car or state["status"] not in ("live", "paused")
                            or body.get("signature") != car["signature"] or body.get("generation") != state["generation"]):
                        raise ValueError("Connect the recorded car before checking its drive.")
                    if body.get("mode") not in public_modes():
                        raise ValueError("Choose a driving mode.")
                    with self.server.macro.lock:
                        recording = self.server.macro.recorded_build(body.get("recording_id"), car)
                        macro_state = self.server.macro.snapshot()
                        bundle = macro_state.get("bundle")
                        if (not macro_state["recording"]["fresh"] or not bundle or not bundle["complete"]
                                or macro_state.get("requires_full_capture")
                                or list(bundle["identity"]) != [car["signature"], state["generation"], car["pi"]]
                                or bundle["scanned_at"] != body.get("observed_at")):
                            raise ValueError("The verified tune changed. Refresh the recording before checking this drive.")
                        result = assess_drive(self.server.telemetry.samples_since(bundle["scanned_at"]), body["mode"])
                        result["observed_at"] = bundle["scanned_at"]
                        if result["problem"]:
                            observed = {f["id"]: f["value"] for p in bundle["pages"] for f in p["fields"] if isinstance(f.get("value"), (int, float))}
                            preview = build_recorded_tune(recording, body["mode"], {}, car["drivetrain"], result["problem"], {}, observed)
                            if not preview["changes"]:
                                result.update(problem=None, detail="No further supported gearing test from this baseline. Compare the run or record your accepted tune as a new baseline.")
                        self.respond(result)
            elif self.path == "/api/drive-tune":
                with self.server.telemetry.lock:
                    state = self.server.telemetry.snapshot()
                    car = state["car"]
                    if (body.get("signature") != (car["signature"] if car else None)
                            or body.get("generation") != state["generation"]):
                        raise ValueError("The live car changed. Wait for APEX to refresh, then try again.")
                    recording = self.server.macro.recorded_build(body.get("recording_id"), car)
                    macro_state = self.server.macro.snapshot()
                    verified_at = (macro_state.get("bundle") or {}).get("scanned_at")
                    if "observed_at" in body and body["observed_at"] != verified_at:
                        raise ValueError("The current tune changed. Let APEX refresh before staging another update.")
                    observed = {f["id"]: f["value"] for p in (macro_state.get("bundle") or recording)["pages"] for f in p["fields"]
                                if isinstance(f.get("value"), (int, float))}
                    result = build_recorded_tune(recording, body.get("mode", "road"), body.get("dials", {}),
                                                 car["drivetrain"] if car else None, body.get("problem", body.get("drift_problem", "sliders")),
                                                 self.server.telemetry.snapshot(since=verified_at)["summary"] if verified_at else {}, observed)
                    result["signature"] = car["signature"] if car else "preview"
                    current = macro_state["recording"]
                    result["can_apply"] = bool(car and current and current["fresh"])
                    if result["diagnosis"]:
                        difference = sum(f["value"] != observed.get(f["id"], f["recorded"]) for f in result["settings"])
                        result["diagnosis"]["current_changes"] = difference
                        if difference > 8:
                            result["can_apply"] = False
                            message = "This would change more than eight current values. Record the current setup before starting this improvement."
                            result["warnings"].append(message)
                            result["diagnosis"]["note"] = message
                    result["text"] = tune_text(result)
                    result["tune_id"] = self.server.macro.register_tune(result, state["generation"], auto_stage=result["can_apply"])
                    self.respond(result)
            elif self.path in ("/api/tune", "/api/profiles"):
                if invite_beta() and body.get("signature", "manual") != "manual":
                    self.respond({"error": "Use a confirmed manual profile in the APEX invite beta."}, 403)
                    return
                if body.get("signature", "manual") == "manual" and (invite_beta() or body.get("confirmed") is True):
                    profile = body.get("profile")
                    if body.get("confirmed") is not True or not isinstance(profile, dict) or not all(key in profile for key in MANUAL_INPUTS):
                        raise ValueError("Enter and confirm the car, dimensions and installed controls before continuing.")
                    if self.path == "/api/profiles":
                        self.respond({"id": self.server.store.save("manual", profile, body.get("id"))})
                    else:
                        result = manual_sheet(profile, body.get("style", "road"), body.get("balance", 0), body.get("target_speed"))
                        self.respond({**result, "text": tune_text(result)})
                    return
                # Hold the identity lock through calculation/save. A car swap cannot
                # attach a profile or evidence to the previously displayed vehicle.
                with self.server.telemetry.lock:
                    state = self.server.telemetry.snapshot()
                    signature = body.get("signature", "manual")
                    if signature != "manual":
                        if (not state["car"] or state["car"]["signature"] != signature
                                or state["generation"] != body.get("generation")):
                            raise ValueError("The detected car changed. Review the current build before continuing.")
                        if body.get("profile", {}).get("drivetrain") != state["car"]["drivetrain"]:
                            raise ValueError("Build drivetrain does not match the detected car.")
                    if self.path == "/api/profiles":
                        ident = self.server.store.save(signature, body.get("profile"), body.get("id"))
                        self.respond({"id": ident})
                    else:
                        result = build_tune(body.get("profile"), body.get("style", "road"), body.get("balance", 0),
                                            body.get("target_speed"), state["summary"] if signature != "manual" else {})
                        result["text"] = tune_text(result)
                        result["signature"] = signature
                        result["tune_id"] = self.server.macro.register_tune(result, state["generation"])
                        self.respond(result)
            elif self.path == "/api/macro/enable":
                self.server.macro.enable(body.get("enabled"))
                self.respond(self.server.macro.snapshot())
            elif self.path == "/api/macro/settings":
                self.server.macro.configure(body.get("fast_apply"), body.get("record_mode"))
                self.respond(self.server.macro.snapshot())
            elif self.path == "/api/macro/stage":
                self.server.macro.stage(body.get("tune_id"))
                self.respond(self.server.macro.snapshot())
            elif self.path == "/api/macro/clear":
                self.server.macro.invalidate()
                self.respond({"ok": True})
            elif self.path == "/api/macro/scan":
                self.server.macro.start("scan", delay=5, record_mode=body.get("record_mode"))
                self.respond({"ok": True})
            elif self.path == '/api/macro/continue':
                self.server.macro.continue_scan(delay=4)
                self.respond({'ok': True})
            elif self.path == "/api/macro/apply":
                with self.server.macro.lock:
                    if 'tune_id' in body and body['tune_id'] != (self.server.macro.staged or {}).get('tune_id'):
                        raise ValueError('The prepared tune changed in another window. Prepare this tune again.')
                    self.server.macro.start("apply", delay=4)
                self.respond({"ok": True})
            elif self.path == "/api/macro/test":
                self.server.macro.start("test", delay=4)
                self.respond({"ok": True})
            elif self.path == "/api/macro/stop":
                self.server.macro.stop()
                self.respond({"ok": True})
            elif self.path == "/api/reset-test":
                self.server.telemetry.reset_samples()
                self.respond({"ok": True})
            elif self.path == "/api/export":
                content, name = body.get("text"), body.get("name")
                if not isinstance(content, str) or not content.strip() or not isinstance(name, str):
                    raise ValueError("A tune sheet and file name are required.")
                slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name)[:70].strip("-") or "tune"
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
                filename = f"FH6-{slug}-{stamp}-{uuid.uuid4().hex[:6]}.txt"
                folder = self.server.store.path.parent / "exports"
                folder.mkdir(parents=True, exist_ok=True)
                target = folder / filename
                with target.open("x", encoding="utf-8", newline="\n") as handle:
                    handle.write(content)
                self.respond({"path": str(target.resolve()), "url": f"/exports/{filename}", "filename": filename})
            elif self.path == "/api/quit":
                self.respond({"ok": True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self.respond({"error": "Not found"}, 404)
        except (ValueError, TypeError, KeyError, AttributeError, TimeoutError, ControlError) as exc:
            self.respond({"error": str(exc)}, 400)
        except (OSError, sqlite3.Error) as exc:
            self.respond({"error": f"Could not save local data: {exc}"}, 500)


def open_window(url, chrome=False):
    if chrome:
        for base in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""),
                     os.environ.get("LOCALAPPDATA", "")):
            executable = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if executable.is_file():
                try:
                    subprocess.Popen([str(executable), url])
                    return
                except OSError:
                    pass
        webbrowser.open(url)
        return
    for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        edge = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if edge.is_file():
            try:
                subprocess.Popen([str(edge), f"--app={url}", "--window-size=1440,980"])
                return
            except OSError:
                pass
    webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser(description="FH6 tuning companion")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--udp-port", type=int, default=DEFAULT_UDP_PORT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--chrome", action="store_true", help="Open Chrome for PWA installation")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument('--auto-port', action='store_true', help='Choose a free local port if the preferred port is busy')
    parser.add_argument('--ready-file', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--instance-id', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.instance_id is not None and not re.fullmatch(r'[a-f0-9]{32}', args.instance_id):
        parser.error('Invalid instance ID')
    for port in (args.port, args.udp_port):
        if not 1 <= port <= 65535:
            parser.error("Ports must be between 1 and 65535")
    try:
        server = CompanionServer(args.port, args.udp_port, args.data_dir,
                                 auto_port=args.auto_port, instance_id=args.instance_id)
    except OSError:
        # Re-open only a confirmed instance of this app, never an unrelated server.
        try:
            url = f"http://127.0.0.1:{args.port}"
            if not endpoint_ready(Endpoint(args.port), beta=invite_beta()):
                raise ValueError('Different app')
            if not args.no_browser:
                open_window(url, chrome=args.chrome)
            return
        except Exception:
            parser.exit(1, f"Port {args.port} is unavailable. Open start_apex.bat to choose an available port automatically.\n")
    try:
        server.telemetry.start()
        if args.ready_file:
            write_endpoint(args.ready_file, Endpoint(server.server_port, server.instance_id))
        print(f"FH6 tuning companion: {server.url}\nFH6 Data Out: 127.0.0.1 UDP {args.udp_port}", flush=True)
        if not args.no_browser:
            open_window(server.url, chrome=args.chrome)
        server.serve_forever(poll_interval=.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.telemetry.close()
        server.server_close()


if __name__ == "__main__":
    main()
