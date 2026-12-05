"""Receive FH6 Car Dash packets without touching the game process.

Wire layout reference (consulted 2026-09-10):
https://github.com/TheBanHammer/fh6-tel/blob/main/src-tauri/src/parser.rs
Boost PSI reference (consulted 2026-09-11):
https://github.com/Tautellini/ForzaTuningAdvisor/blob/main/Docs/forza-data-format.md
Horizon Dash is the 232-byte Sled block + 12-byte gap + Dash fields.
Unknown packet sizes are rejected rather than guessed.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
import math
import socket
import struct
import threading
import time
from .catalog import car_name
from .boost_evidence import BoostEvidence
from .local_runtime import DEFAULT_UDP_PORT


@dataclass(frozen=True)
class Frame:
    active: bool
    timestamp: int
    car_id: int
    car_class: int
    pi: int
    drivetrain: str
    cylinders: int
    rpm: float
    redline: float
    speed: float
    power_kw: float
    torque_nm: float
    temperatures: tuple[float, ...]
    suspension: tuple[float, ...]
    slip: tuple[float, ...]
    slip_angle: tuple[float, ...]
    throttle: float
    brake: float
    handbrake: float
    steer: float
    gear: int
    last_lap: float
    # Local axes: X right, Y up, Z forward. Standard gravity converts m/s² to g.
    acceleration: tuple[float, ...] = (0.0, 0.0, 0.0)
    clutch: float = 0.0
    current_lap: float = 0.0
    best_lap: float = 0.0
    lap_number: int = 0
    race_position: int = 0
    # Dash offset 284 is gauge pressure in PSI, including negative vacuum.
    boost_psi: float | None = None

    @property
    def signature(self) -> str:
        return f"{self.car_id}:{self.pi}:{self.drivetrain}:{self.cylinders}"

    def public(self) -> dict:
        result = asdict(self)
        result["signature"] = self.signature
        result["g_force"] = {"lateral": self.acceleration[0] / 9.80665,
                             "vertical": self.acceleration[1] / 9.80665,
                             "longitudinal": self.acceleration[2] / 9.80665}
        # FH6 reports both R and X as class 6; PI 999 distinguishes X.
        result["class_name"] = ("D", "C", "B", "A", "S1", "S2", "X" if self.pi == 999 else "R")[self.car_class]
        result.update(car_name(self.car_id))
        return result


def parse_packet(data: bytes) -> Frame:
    if len(data) not in (323, 324, 327, 331, 335, 339):
        raise ValueError(f"Unsupported {len(data)}-byte Data Out packet. Check that Forza Horizon 6 is sending to this port.")

    def floats(offset, count=1):
        values = struct.unpack_from(f"<{count}f", data, offset)
        if not all(math.isfinite(v) for v in values):
            raise ValueError("Telemetry contains non-finite values.")
        return values if count > 1 else values[0]

    active, timestamp = struct.unpack_from("<iI", data)
    car_id, car_class, pi, drive, cylinders = struct.unpack_from("<5i", data, 212)
    if active not in (0, 1) or not (0 <= car_id <= 1000000 and 0 <= car_class <= 6
                                  and 0 <= pi <= 999 and drive in (0, 1, 2)
                                  and 0 <= cylinders <= 32):
        raise ValueError("Invalid car identity in telemetry.")
    redline, rpm, speed = floats(8), floats(16), floats(256)
    temps = floats(268, 4)
    if not (0 <= redline <= 50000 and 0 <= rpm <= 60000 and 0 <= speed <= 600
            and all(-200 <= t <= 1500 for t in temps)):
        raise ValueError("Telemetry values are outside supported bounds.")
    return Frame(bool(active), timestamp, car_id, car_class, pi, ("FWD", "RWD", "AWD")[drive],
                 cylinders, rpm, redline, speed, floats(260) / 1000, floats(264), temps,
                 floats(68, 4), floats(84, 4), floats(164, 4), data[315] / 255,
                 data[316] / 255, data[318] / 255, struct.unpack_from("<b", data, 320)[0] / 127,
                 data[319], floats(300), acceleration=floats(20, 3), clutch=data[317] / 255,
                 current_lap=floats(304), best_lap=floats(296),
                 lap_number=struct.unpack_from("<H", data, 312)[0], race_position=data[314],
                 boost_psi=floats(284))


class Telemetry:
    def __init__(self, port=DEFAULT_UDP_PORT, host="127.0.0.1", clock=time.monotonic, evidence_path=None):
        self.port, self.host, self.clock = port, host, clock
        self.lock = threading.RLock()
        self.latest = None
        self.last_received = None
        self.last_sample = None
        self.last_timestamp = None
        self.samples = deque(maxlen=1200)  # at most 10 Hz / 120 seconds
        self.packets = self.rejected = self.generation = 0
        self.error = self.packet_error = ""
        self.sock = None
        self.thread = None
        self.stop_event = threading.Event()
        self.boost_evidence = BoostEvidence(evidence_path)

    def ingest(self, data: bytes):
        try:
            frame = parse_packet(data)
        except ValueError as exc:
            with self.lock:
                self.rejected += 1
                self.packet_error = str(exc)
            return False
        now = self.clock()
        with self.lock:
            self.packets += 1
            self.packet_error = ""
            self.last_received = now
            # Menu packets can report zero identity. Retain the actual last car.
            if frame.car_id == 0:
                self.boost_evidence.pending = None
                if self.latest:
                    self.latest = Frame(**{**asdict(self.latest), "active": False})
                return True
            if self.latest is None or frame.signature != self.latest.signature:
                self.samples.clear()
                self.last_sample = self.last_timestamp = None
                self.generation += 1
            self.latest = frame
            self.boost_evidence.observe(frame, now)
            # Exclude menus, idling, repeated timestamps, handbrake and rewinds.
            if self.last_timestamp is not None and frame.timestamp < self.last_timestamp:
                self.samples.clear()
                self.last_sample = None
            duplicate = frame.timestamp == self.last_timestamp
            self.last_timestamp = frame.timestamp
            if (frame.active and frame.speed >= 8 and frame.handbrake < 0.1 and not duplicate
                    and (self.last_sample is None or now - self.last_sample >= 0.095)):
                self.samples.append((now, frame))
                self.last_sample = now
        return True

    def start(self):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((self.host, self.port))
            sock.settimeout(0.5)
            self.port = sock.getsockname()[1]
            self.sock = sock
        except OSError as exc:
            if sock is not None:
                sock.close()
            self.error = (f"Cannot listen on UDP {self.port}: {exc}. Close the app using that port or restart "
                          "APEX with --udp-port followed by a free port. Set FH6 Data Out IP Port to match.")
            return
        self.thread = threading.Thread(target=self._listen, daemon=True)
        self.thread.start()

    def _listen(self):
        while not self.stop_event.is_set():
            try:
                data, _ = self.sock.recvfrom(4096)
                self.ingest(data)
            except socket.timeout:
                pass
            except OSError as exc:
                if not self.stop_event.is_set():
                    with self.lock:
                        self.error = f"Telemetry listener stopped: {exc}"
                break

    def close(self):
        self.stop_event.set()
        if self.sock:
            self.sock.close()
        if self.thread:
            self.thread.join(timeout=1)

    def reset_samples(self):
        with self.lock:
            self.samples.clear()
            self.last_sample = None

    def samples_since(self, verified_at):
        """Only this verified tune's samples, within the existing 120s window.

        Scan timestamps are wall time; UDP sampling uses a monotonic clock.
        Convert at read time without changing car generation or stored samples.
        """
        now = self.clock()
        cutoff = max(now - 120, now - max(0, time.time() - verified_at))
        with self.lock:
            return [(at, frame) for at, frame in self.samples if cutoff < at <= now]

    def snapshot(self, since=None):
        now = self.clock()
        with self.lock:
            while self.samples and now - self.samples[0][0] > 120:
                self.samples.popleft()
            age = None if self.last_received is None else max(0, now - self.last_received)
            status = "error" if self.error else "waiting" if age is None else "disconnected" if age > 3 else "live" if self.latest and self.latest.active else "paused"
            frames = [f for _, f in (self.samples_since(since) if since is not None else self.samples)]
            acceleration = [f for f in frames if f.throttle > .75 and f.brake < .1 and abs(f.steer) < .15]
            corners = [f for f in frames if abs(f.steer) > .15 and f.brake < .2]
            powered = [f for f in frames if f.throttle > .6 and f.brake < .1]
            low_gears = [f for f in powered if f.gear in (1, 2) and f.redline > 0]
            driven_indices = {"FWD": (0, 1), "RWD": (2, 3), "AWD": (0, 1, 2, 3)}
            def wheelspin(f):
                return any(abs(f.slip[i]) > 1 for i in driven_indices[f.drivetrain])
            summary = {
                "samples": len(frames),
                "driving_seconds": round(len(frames) / 10, 1),
                "acceleration_samples": len(acceleration), "corner_samples": len(corners),
                "wheelspin_fraction": sum(wheelspin(f) for f in acceleration) / max(1, len(acceleration)),
                "bottoming_fraction": sum(any(s > .97 for s in f.suspension) for f in frames) / max(1, len(frames)),
                "peak_power_kw": round(max((f.power_kw for f in acceleration), default=0), 1),
                "peak_speed_mph": round(max((f.speed for f in frames), default=0) * 2.236936, 1),
                "average_temperatures": [round(sum(f.temperatures[i] for f in frames) / len(frames), 1) for i in range(4)] if frames else [],
                "drift": {"powered_samples": len(powered), "low_gear_samples": len(low_gears),
                          "low_gear_near_limit_fraction": sum(f.rpm >= f.redline * .97 for f in low_gears) / max(1, len(low_gears)),
                          "rear_slip_fraction": sum(any(abs(f.slip[i]) > 1 for i in (2, 3)) for f in powered) / max(1, len(powered))},
            }
            car = self.latest.public() if self.latest else None
            if car:
                car['boost_evidence'] = self.boost_evidence.for_car(self.latest.signature)
            return {"status": status, "age": round(age, 1) if age is not None else None,
                    "car": car,
                    "generation": self.generation, "packets": self.packets, "rejected": self.rejected,
                    "error": self.error or self.packet_error, "udp_port": self.port, "udp_host": self.host,
                    "summary": summary}
