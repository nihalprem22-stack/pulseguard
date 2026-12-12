"""USB-serial to localhost API bridge for the PulseGuard educational demo."""

from __future__ import annotations

import argparse
import json
import logging
import math
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from pulseguard_notifications import NotificationRouter


DEFAULT_BAUD = 115200
DEFAULT_API_PORT = 8765
DEFAULT_PATIENT_ID = "DEMO-001"
DEFAULT_STALE_SECONDS = 3.0
EVENT_HISTORY_LIMIT = 1000
MAX_EVENTS_PER_REQUEST = 500
MAX_HTTP_BODY_BYTES = 4096
MAX_SERIAL_LINE_BYTES = 16384
SERIAL_RETRY_SECONDS = 2.0
LOG = logging.getLogger("pulseguard.bridge")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def numeric(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or math.isfinite(value)


def parse_finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("non-finite JSON number")
    return value


def reject_json_constant(token: str) -> None:
    raise ValueError(f"non-standard JSON number: {token}")


class BridgeState:
    """Thread-safe current state and bounded dashboard event history."""

    def __init__(self, patient_id: str, stale_seconds: float) -> None:
        self.patient_id = patient_id
        self.stale_seconds = stale_seconds
        self._lock = threading.RLock()
        self.instance_id = uuid.uuid4().hex[:12]
        # Telemetry is high-rate; keep it apart so it cannot evict alerts/ACKs/notifications.
        self._history: deque[dict[str, Any]] = deque(maxlen=EVENT_HISTORY_LIMIT)
        self._telemetry_history: deque[dict[str, Any]] = deque(maxlen=EVENT_HISTORY_LIMIT)
        self._lost_event_seq = 0
        self._lost_telemetry_seq = 0
        self._next_sequence = 1
        self._latest_telemetry: dict[str, Any] | None = None
        self._latest_received_at: str | None = None
        self._last_received_monotonic: float | None = None
        self._connected = False
        self._serial_port: str | None = None
        self._parse_errors = 0
        self._last_reported_freshness: str | None = None

    def _append_event_locked(self, event: dict[str, Any]) -> dict[str, Any]:
        event = dict(event)
        event["seq"] = self._next_sequence
        self._next_sequence += 1
        event.setdefault("patient_id", self.patient_id)
        event.setdefault("received_at", utc_now())
        if event.get("event_type") == "telemetry":
            if len(self._telemetry_history) == self._telemetry_history.maxlen:
                self._lost_telemetry_seq = self._telemetry_history[0]["seq"]
            self._telemetry_history.append(event)
        else:
            if len(self._history) == self._history.maxlen:
                self._lost_event_seq = self._history[0]["seq"]
            self._history.append(event)
        return event

    def append_event(self, event: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            return self._append_event_locked(event)

    def set_connection(self, connected: bool, port: str | None, detail: str | None = None) -> None:
        with self._lock:
            changed = connected != self._connected or port != self._serial_port
            self._connected = connected
            self._serial_port = port if connected else (port or self._serial_port)
            if changed:
                status = "CONNECTED" if connected else "DISCONNECTED"
                event: dict[str, Any] = {
                    "event_type": "connection",
                    "source": "LIVE",
                    "status": status,
                    "device_connected": connected,
                    "port": self._serial_port,
                }
                if detail:
                    event["detail"] = detail
                self._append_event_locked(event)

    def connection_error(self, detail: str) -> None:
        self.append_event({"event_type": "connection_error", "source": "LIVE", "detail": detail})

    def parse_error(self, detail: str) -> None:
        with self._lock:
            self._parse_errors += 1
            self._append_event_locked(
                {"event_type": "parse_error", "source": "LIVE", "detail": detail, "count": self._parse_errors}
            )

    def add_telemetry(self, record: dict[str, Any]) -> None:
        received_at = utc_now()
        pulse_ok = record.get("pulse_ok") is True
        imu_ok = record.get("imu_ok") is True
        raw_hr = record.get("hr")
        raw_bpm = record.get("bpm")
        bpm_display_status = record.get("bpm_display_status")
        bpm_display_age = record.get("bpm_display_age_ms")
        simulation_active = record.get("simulation_active") is True
        simulated_hr_valid = (
            record.get("hr_source") == "SIMULATED"
            and simulation_active
            and record.get("finger") is True
            and isinstance(raw_hr, int)
            and not isinstance(raw_hr, bool)
            and 40 <= raw_hr <= 220
        )
        hr_is_valid = simulated_hr_valid or (
            isinstance(raw_hr, int)
            and not isinstance(raw_hr, bool)
            and 40 <= raw_hr <= 220
            and pulse_ok
            and imu_ok
            and record.get("finger") is True
            and record.get("motion_active") is False
        )
        hr_value = int(raw_hr) if hr_is_valid else None
        raw_hr_status = record.get("hr_status")
        bpm_is_displayable = simulated_hr_valid or hr_is_valid or (
            not imu_ok and raw_hr_status == "IMU_OFFLINE_UNVERIFIED"
        )
        bpm_hold_is_valid = (
            bpm_display_status == "HOLD_LAST"
            and record.get("finger") is True
            and imu_ok
            and record.get("motion_active") is False
            and numeric(raw_bpm)
            and 40 <= raw_bpm <= 220
            and numeric(bpm_display_age)
            and 0 <= bpm_display_age <= 8000
        )
        bpm_is_displayable = bpm_is_displayable or bpm_hold_is_valid
        bpm_value = (
            0 if raw_bpm == 0 and bpm_display_status == "NO_FINGER"
            else
            int(raw_bpm)
            if simulated_hr_valid and isinstance(raw_bpm, int)
            and not isinstance(raw_bpm, bool) and 40 <= raw_bpm <= 220
            else
            int(raw_bpm)
            if isinstance(raw_bpm, int)
            and not isinstance(raw_bpm, bool)
            and 40 <= raw_bpm <= 220
            and (pulse_ok or bpm_hold_is_valid)
            and record.get("finger") is True
            and bpm_is_displayable
            else None
        )
        raw_motion = record.get("motion")
        raw_peak = record.get("peak")
        motion_value = raw_motion if imu_ok and numeric(raw_motion) and raw_motion >= 0 else None
        peak_value = raw_peak if imu_ok and numeric(raw_peak) and raw_peak >= 0 else None
        source_hr_status = raw_hr_status
        allowed_hr_statuses = {"MOTION_ARTIFACT", "IMU_OFFLINE_UNVERIFIED", "NO_RECENT_BEAT", "UNAVAILABLE", "NO_FINGER", "SIMULATED"}
        hr_status = "SIMULATED" if simulated_hr_valid else "VALID" if hr_value is not None else (
            source_hr_status if source_hr_status in allowed_hr_statuses else "UNAVAILABLE"
        )

        normalized = dict(record)
        normalized.update(
            {
                "patient_id": self.patient_id,
                "received_at": received_at,
                "source": "LIVE",
                "freshness": "LIVE",
                "hr": hr_value,
                "bpm": bpm_value,
                "bpm_display_status": (
                    "SIMULATED" if simulated_hr_valid else
                    "NO_FINGER" if bpm_display_status == "NO_FINGER" and raw_bpm == 0 else
                    "LIVE" if hr_value is not None else
                    "HOLD_LAST" if bpm_hold_is_valid else
                    "UNVERIFIED" if bpm_value is not None and not imu_ok else
                    "UNAVAILABLE"
                ),
                "bpm_display_age_ms": bpm_display_age if numeric(bpm_display_age) and bpm_display_age >= 0 else None,
                "hr_status": hr_status,
                "hr_source": "SIMULATED" if simulated_hr_valid else "LIVE" if hr_value is not None else "UNAVAILABLE",
                "simulation_active": simulation_active,
                "motion": motion_value,
                "peak": peak_value,
                "motion_active": record.get("motion_active") if imu_ok else None,
                "motion_source": "LIVE" if motion_value is not None else "UNAVAILABLE",
            }
        )

        with self._lock:
            self._latest_telemetry = normalized
            self._latest_received_at = received_at
            self._last_received_monotonic = time.monotonic()
            self._append_event_locked({"event_type": "telemetry", **normalized})

    def add_action(self, record: dict[str, Any]) -> dict[str, Any]:
        simulated = record.get("simulated") is True
        event = {
            "event_type": "action",
            "source": "SIMULATED" if simulated else "LIVE",
            "simulated": simulated,
            "ts_ms": record.get("ts_ms"),
            "event_id": record.get("event_id"),
            "action": str(record.get("action", "UNKNOWN_ACTION")),
        }
        return self.append_event(event)

    def add_notification(
        self, action: str, event_id: Any, status: str, provider: str | None, detail: str,
        firmware_command: str | None, firmware_command_written: bool | None,
    ) -> dict[str, Any]:
        return self.append_event(
            {
                "event_type": "notification",
                "source": "LIVE",
                "action": action,
                "event_id": event_id,
                "status": status,
                "provider": provider,
                "detail": detail,
                "firmware_command": firmware_command,
                "firmware_command_written": firmware_command_written,
            }
        )

    def _freshness_locked(self) -> tuple[str, float | None]:
        age = None
        if self._last_received_monotonic is not None:
            age = max(0.0, time.monotonic() - self._last_received_monotonic)
        if not self._connected:
            return "OFFLINE", age
        if age is None:
            return "UNKNOWN", None
        if age >= self.stale_seconds:
            return "STALE", age
        return "LIVE", age

    def _record_freshness_transition_locked(self, freshness: str, age: float | None) -> None:
        if freshness == self._last_reported_freshness:
            return
        previous = self._last_reported_freshness or "UNKNOWN"
        self._last_reported_freshness = freshness
        details = {
            "LIVE": "Telemetry is current.",
            "STALE": "No telemetry arrived within the configured freshness window.",
            "OFFLINE": "The serial device is disconnected.",
            "UNKNOWN": "The serial device is connected but has not sent telemetry yet.",
        }
        self._append_event_locked(
            {
                "event_type": "data_quality",
                "source": "BRIDGE",
                "status": freshness,
                "previous_status": previous,
                "age_seconds": round(age, 3) if age is not None else None,
                "detail": details[freshness],
            }
        )

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            freshness, age = self._freshness_locked()
            self._record_freshness_transition_locked(freshness, age)
            telemetry = dict(self._latest_telemetry or {})
            if not telemetry:
                telemetry = {
                    "type": "telemetry",
                    "ts_ms": None,
                    "event_id": None,
                    "hr": None,
                    "bpm": None,
                    "bpm_display_status": "UNAVAILABLE",
                    "bpm_display_age_ms": None,
                    "motion": None,
                    "peak": None,
                    "finger": None,
                    "pulse_ok": None,
                    "imu_ok": None,
                    "lcd_ok": None,
                    "motion_active": None,
                    "hr_status": "UNAVAILABLE",
                    "ppg_raw": None,
                    "ppg_min": None,
                    "ppg_max": None,
                    "ppg_span": None,
                    "event_state": "DEVICE_OFFLINE" if freshness == "OFFLINE" else "UNKNOWN",
                    "source": "UNAVAILABLE",
                    "received_at": None,
                    "hr_source": "UNAVAILABLE",
                    "motion_source": "UNAVAILABLE",
                }

            if freshness != "LIVE":
                for field in ("hr", "bpm", "motion", "peak", "finger", "pulse_ok", "imu_ok", "lcd_ok", "motion_active", "ppg_raw", "ppg_min", "ppg_max", "ppg_span"):
                    telemetry[field] = None
                telemetry["hr_status"] = "STALE" if freshness == "STALE" else "UNAVAILABLE"
                telemetry["bpm_display_status"] = "UNAVAILABLE"
                telemetry["bpm_display_age_ms"] = None
                telemetry["hr_source"] = "UNAVAILABLE"
                telemetry["simulation_active"] = False
                telemetry["motion_source"] = "UNAVAILABLE"
                telemetry["event_state"] = "DEVICE_OFFLINE" if freshness == "OFFLINE" else freshness

            telemetry["freshness"] = freshness
            telemetry["bridge_instance_id"] = self.instance_id
            telemetry["age_seconds"] = round(age, 3) if age is not None else None
            telemetry["device"] = {
                "connected": self._connected,
                "status": freshness,
                "port": self._serial_port,
                "last_seen_at": self._latest_received_at,
            }
            return telemetry

    def events_after(self, after: int, limit: int) -> dict[str, Any]:
        with self._lock:
            freshness, age = self._freshness_locked()
            self._record_freshness_transition_locked(freshness, age)
            history = sorted([*self._history, *self._telemetry_history], key=lambda e: e["seq"])
            oldest = history[0]["seq"] if history else self._next_sequence
            latest = self._next_sequence - 1
            cursor_ahead = after > latest
            cursor = min(after, latest)
            selected = [event for event in history if event["seq"] > cursor][:limit]
            next_after = selected[-1]["seq"] if selected else cursor
            return {
                "events": selected,
                "bridge_instance_id": self.instance_id,
                "oldest_seq": oldest,
                "latest_seq": latest,
                "next_after": next_after,
                "truncated": after < max(self._lost_event_seq, self._lost_telemetry_seq),
                "important_events_truncated": after < self._lost_event_seq,
                "cursor_ahead": cursor_ahead,
            }

    def health(self) -> dict[str, Any]:
        snapshot = self.snapshot()
        return {
            "ok": True,
            "service": "pulseguard-bridge",
            "bridge_instance_id": self.instance_id,
            "device": snapshot["device"],
            "freshness": snapshot["freshness"],
            "parse_errors": self._parse_errors,
        }


class SerialWorker(threading.Thread):
    def __init__(self, port: str, baud: int, state: BridgeState, notifier: NotificationRouter) -> None:
        super().__init__(name="pulseguard-serial", daemon=True)
        self.port = port
        self.baud = baud
        self.state = state
        self.notifier = notifier
        self.stop_event = threading.Event()
        self._serial_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._last_device_ts: int | None = None
        self._open_failure_reported = False
        self._serial_line_buffer = bytearray()
        self._discarding_oversized_serial_line = False
        self._serial: Any = None
        self._notification_pool = None
        self._seen_actions: set[tuple[str, str]] = set()
        self._seen_lock = threading.Lock()

    def run(self) -> None:
        try:
            import serial  # pySerial is installed from requirements.txt
        except ImportError:
            self.state.connection_error("pySerial is missing; run python -m pip install -r requirements.txt.")
            self.state.set_connection(False, self.port)
            return

        from concurrent.futures import ThreadPoolExecutor

        self._notification_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pulseguard-notify")
        while not self.stop_event.is_set():
            try:
                if self._serial is None:
                    self._open_serial(serial)
                with self._serial_lock:
                    device = self._serial
                # Read outside the lock so a blocking read cannot delay ACK/status writes.
                chunk = device.readline(MAX_SERIAL_LINE_BYTES + 1) if device is not None else b""
                if not chunk:
                    continue
                self._feed_serial_chunk(chunk)
            except Exception as exc:  # reconnect any USB/serial transport error
                opening = self._serial is None
                detail = f"Serial {'open' if opening else 'read'} failed ({type(exc).__name__})."
                LOG.warning(detail)
                if opening and not self._open_failure_reported:
                    self._open_failure_reported = True  # one event per outage, not one per retry
                    self.state.connection_error(detail)
                self._close_serial(detail)
                self.stop_event.wait(SERIAL_RETRY_SECONDS)

        self._close_serial("Bridge stopping.")
        if self._notification_pool is not None:
            self._notification_pool.shutdown(wait=False, cancel_futures=True)

    def stop(self) -> None:
        self.stop_event.set()

    def _open_serial(self, serial_module: Any) -> None:
        device = serial_module.Serial(self.port, self.baud, timeout=1)
        with self._serial_lock:
            self._serial = device
        with self._seen_lock:
            self._seen_actions.clear()
        self._last_device_ts = None
        self._open_failure_reported = False
        self._serial_line_buffer.clear()
        self._discarding_oversized_serial_line = False
        LOG.info("Connected to serial device on %s at %s baud.", self.port, self.baud)
        self.state.set_connection(True, self.port)

    def _close_serial(self, detail: str) -> None:
        with self._serial_lock:
            device, self._serial = self._serial, None
            if device is not None:
                try:
                    device.close()
                except Exception:
                    pass
        self.state.set_connection(False, self.port, detail)

    def write_command(self, command: str) -> bool:
        if command not in {
            "ACK", "SIM_EVENT", "MSG_SENT", "MSG_FAILED", "CALL_SENT", "CALL_FAILED",
            "MSG_OFFLINE", "CALL_OFFLINE",
        }:
            return False
        try:
            with self._serial_lock:
                device = self._serial
            if device is None:
                return False
            with self._write_lock:
                device.write(f"{command}\n".encode("ascii"))
                device.flush()
            return True
        except Exception as exc:
            LOG.warning("Serial command write failed (%s).", type(exc).__name__)
            self._close_serial("Serial command write failed.")
            return False

    def _handle_line(self, line: str) -> None:
        if not line:
            return
        try:
            record = json.loads(
                line,
                parse_float=parse_finite_float,
                parse_constant=reject_json_constant,
            )
        except (json.JSONDecodeError, ValueError):
            self.state.parse_error("Received a non-JSON serial line.")
            return
        if not isinstance(record, dict):
            self.state.parse_error("Received a JSON value that was not an object.")
            return

        self._note_device_clock(record.get("ts_ms"))
        record_type = record.get("type")
        if record_type == "telemetry":
            self.state.add_telemetry(record)
        elif record_type == "action":
            event = self.state.add_action(record)
            self._maybe_notify(event)
        else:
            self.state.append_event(
                {"event_type": "unknown_serial_record", "source": "LIVE", "record_type": record_type}
            )

    def _feed_serial_chunk(self, chunk: bytes) -> None:
        """Frame bounded readline chunks, retaining partial lines and discarding oversized ones."""
        if self._discarding_oversized_serial_line:
            if not chunk.endswith(b"\n"):
                return
            self._discarding_oversized_serial_line = False
            return

        if len(self._serial_line_buffer) + len(chunk) > MAX_SERIAL_LINE_BYTES:
            self._serial_line_buffer.clear()
            self._discarding_oversized_serial_line = not chunk.endswith(b"\n")
            self.state.parse_error(f"Serial JSON line exceeded {MAX_SERIAL_LINE_BYTES} bytes.")
            return

        self._serial_line_buffer.extend(chunk)
        if chunk.endswith(b"\n"):
            line = self._serial_line_buffer[:-1].decode("utf-8", errors="replace").strip()
            self._serial_line_buffer.clear()
            self._handle_line(line)

    def _note_device_clock(self, ts_ms: Any) -> None:
        """A backwards firmware clock means the board restarted; its event IDs restart too."""
        if isinstance(ts_ms, bool) or not isinstance(ts_ms, int):
            return
        previous = self._last_device_ts
        self._last_device_ts = ts_ms
        if previous is not None and ts_ms + 1000 < previous:
            with self._seen_lock:
                self._seen_actions.clear()
            self.state.append_event(
                {"event_type": "device_reset", "source": "BRIDGE",
                 "detail": "Firmware clock went backwards; treating this as a device restart."}
            )

    def _maybe_notify(self, event: dict[str, Any]) -> None:
        action = event.get("action")
        if action not in {
            "CAREGIVER_MESSAGE_REQUEST",
            "CAREGIVER_CALL_REQUEST",
            "CAREGIVER_SENSOR_FAULT_REQUEST",
        }:
            return
        event_id = event.get("event_id")
        key = (str(event_id), str(action))
        with self._seen_lock:
            if key in self._seen_actions:
                return
            self._seen_actions.add(key)
        if self._notification_pool is not None:
            self._notification_pool.submit(
                self._dispatch_notification, action, event_id, event.get("simulated") is True
            )

    def _dispatch_notification(self, action: str, event_id: Any, simulated: bool = False) -> None:
        safe_event_id = event_id if isinstance(event_id, int) and not isinstance(event_id, bool) else 0
        try:
            outcome = self.notifier.send(action, self.state.patient_id, safe_event_id, simulated=simulated)
        except Exception as exc:
            LOG.error("Notification routing failed (%s).", type(exc).__name__)
            message_actions = {
                "CAREGIVER_MESSAGE_REQUEST",
                "CAREGIVER_SENSOR_FAULT_REQUEST",
            }
            command = "MSG_FAILED" if action in message_actions else "CALL_FAILED"
            written = self.write_command(command)
            self.state.add_notification(
                action, event_id, "FAILED", None,
                "Notification routing failed unexpectedly; see bridge log.", command, written,
            )
            return
        written = None
        if outcome.firmware_command:
            written = self.write_command(outcome.firmware_command)
        self.state.add_notification(
            action,
            event_id,
            outcome.status,
            outcome.provider,
            outcome.detail,
            outcome.firmware_command,
            written,
        )


class BridgeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], state: BridgeState, serial_worker: SerialWorker, notifier_enabled: bool) -> None:
        self.state = state
        self.serial_worker = serial_worker
        self.notifier_enabled = notifier_enabled
        super().__init__(address, BridgeRequestHandler)


class BridgeRequestHandler(BaseHTTPRequestHandler):
    server: BridgeHTTPServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format_string: str, *args: Any) -> None:
        LOG.info("%s - %s", self.client_address[0], format_string % args)

    def _send_json(self, status: int, body: dict[str, Any]) -> None:
        encoded = json.dumps(body, separators=(",", ":"), allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        parsed = urlsplit(self.path)
        if parsed.path == "/healthz":
            self._send_json(200, self.server.state.health())
            return
        if parsed.path == "/api/v1/state":
            state = self.server.state.snapshot()
            state["notification_mode"] = "ENABLED" if self.server.notifier_enabled else "DISABLED"
            self._send_json(200, state)
            return
        if parsed.path == "/api/v1/events":
            params = parse_qs(parsed.query)
            try:
                after = max(0, int(params.get("after", ["0"])[0]))
                limit = min(MAX_EVENTS_PER_REQUEST, max(1, int(params.get("limit", ["200"])[0])))
            except ValueError:
                self._send_json(400, {"error": "after and limit must be integers."})
                return
            self._send_json(200, self.server.state.events_after(after, limit))
            return
        self._send_json(404, {"error": "Route not found."})

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        # Any early rejection may leave an unread body on a keep-alive socket; close it.
        self.close_connection = True
        if urlsplit(self.path).path != "/api/v1/commands":
            self._send_json(404, {"error": "Route not found."})
            return
        if not self.client_address[0].startswith("127.") and self.client_address[0] != "::1":
            self._send_json(403, {"error": "Commands are restricted to loopback clients."})
            return
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host not in {"127.0.0.1", "localhost", "::1"} or self.headers.get("Origin") is not None:
            self._send_json(403, {"error": "Browser/cross-origin requests are not accepted."})
            return
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            self._send_json(415, {"error": "Content-Type must be application/json."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_HTTP_BODY_BYTES:
                raise ValueError("invalid body length")
            payload = json.loads(
                self.rfile.read(length).decode("utf-8"),
                parse_float=parse_finite_float,
                parse_constant=reject_json_constant,
            )
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(400, {"error": "Body must be a small JSON object."})
            return
        command = payload.get("command") if isinstance(payload, dict) else None
        if command not in {"ACK", "SIM_EVENT"}:
            self._send_json(400, {"error": "Only ACK and SIM_EVENT commands are accepted."})
            return
        if not self.server.serial_worker.write_command(command):
            self._send_json(503, {"error": f"The device is offline; {command} was not sent."})
            return
        self.close_connection = False
        detail = (
            "Sent to the device; watch the event feed for PATIENT_ACK confirmation."
            if command == "ACK"
            else "Repeat-test command sent; firmware will accept it only when its cooldown and finger-contact checks pass."
        )
        self._send_json(
            202,
            {
                "status": "QUEUED",
                "command": command,
                "detail": detail,
            },
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PulseGuard ESP32 serial-to-dashboard bridge")
    parser.add_argument("--port", required=True, help="ESP32 serial port, for example COM5")
    parser.add_argument("--baud", type=int, default=DEFAULT_BAUD, help=f"serial baud (default {DEFAULT_BAUD})")
    parser.add_argument("--api-port", type=int, default=DEFAULT_API_PORT, help=f"localhost API port (default {DEFAULT_API_PORT})")
    parser.add_argument("--patient-id", default=DEFAULT_PATIENT_ID, help="synthetic/demo patient ID")
    parser.add_argument("--stale-after", type=float, default=DEFAULT_STALE_SECONDS, help="seconds without telemetry before values become stale")
    parser.add_argument("--enable-notifications", action="store_true", help="allow configured provider requests; off by default")
    parser.add_argument("--log-level", choices=("DEBUG", "INFO", "WARNING", "ERROR"), default="INFO")
    args = parser.parse_args()
    if (
        args.baud <= 0
        or args.api_port < 1
        or args.api_port > 65535
        or not math.isfinite(args.stale_after)
        or args.stale_after <= 0
    ):
        parser.error("baud, api-port, and stale-after must be positive; api-port must be <= 65535")
    if not args.patient_id.strip():
        parser.error("patient-id cannot be blank")
    return args


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    state = BridgeState(args.patient_id.strip(), args.stale_after)
    notifier = NotificationRouter(enabled=args.enable_notifications)
    serial_worker = SerialWorker(args.port, args.baud, state, notifier)
    server = BridgeHTTPServer(("127.0.0.1", args.api_port), state, serial_worker, args.enable_notifications)
    serial_worker.start()
    LOG.info("Dashboard API listening on http://127.0.0.1:%s", args.api_port)
    LOG.info("Notification requests are %s.", "enabled" if args.enable_notifications else "disabled")
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        LOG.info("Stopping bridge.")
    finally:
        server.shutdown()
        server.server_close()
        serial_worker.stop()
        serial_worker.join(timeout=2.5)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
