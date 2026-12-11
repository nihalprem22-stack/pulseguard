"""Opt-in caregiver notification providers for the PulseGuard demo bridge."""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


HTTP_TIMEOUT_SECONDS = 8
ALLOWED_EXOTEL_HOSTS = {"api.in.exotel.com", "api.exotel.com"}


@dataclass(frozen=True)
class NotificationOutcome:
    status: str
    provider: str | None
    detail: str
    firmware_command: str | None = None


class NotificationRouter:
    """Send only the firmware's explicit caregiver request actions."""

    def __init__(self, enabled: bool = False) -> None:
        self.enabled = enabled

    def send(
        self, action: str, patient_id: str, event_id: int, simulated: bool = False
    ) -> NotificationOutcome:
        if action not in {
            "CAREGIVER_MESSAGE_REQUEST",
            "CAREGIVER_CALL_REQUEST",
            "CAREGIVER_SENSOR_FAULT_REQUEST",
        }:
            return NotificationOutcome("IGNORED", None, "Action is not a caregiver request.")
        is_call = action == "CAREGIVER_CALL_REQUEST"
        offline_command = "CALL_OFFLINE" if is_call else "MSG_OFFLINE"
        if not self.enabled:
            return NotificationOutcome(
                "DISABLED", None, "Notifications are disabled by default.", offline_command
            )

        if is_call:
            return self._send_call(patient_id, event_id, simulated=simulated)
        return self._send_message(
            patient_id,
            event_id,
            sensor_fault=action == "CAREGIVER_SENSOR_FAULT_REQUEST",
            simulated=simulated,
        )

    @staticmethod
    def _env(name: str) -> str | None:
        value = os.environ.get(name, "").strip()
        return value or None

    def _exotel_base(self) -> tuple[str, str, str] | None:
        api_key = self._env("EXOTEL_API_KEY")
        api_token = self._env("EXOTEL_API_TOKEN")
        account_sid = self._env("EXOTEL_ACCOUNT_SID")
        host = self._env("EXOTEL_HOST") or "api.in.exotel.com"
        if not (api_key and api_token and account_sid):
            return None
        if host not in ALLOWED_EXOTEL_HOSTS:
            return None
        return host, account_sid, self._basic_auth(api_key, api_token)

    @staticmethod
    def _basic_auth(username: str, password: str) -> str:
        encoded = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        return f"Basic {encoded}"

    def _send_message(
        self, patient_id: str, event_id: int, sensor_fault: bool = False,
        simulated: bool = False,
    ) -> NotificationOutcome:
        message = self._message_text(patient_id, event_id, sensor_fault, simulated)
        caregiver = self._env("PULSEGUARD_CAREGIVER_PHONE")
        exotel = self._exotel_base()
        exotel_from = self._env("EXOTEL_SMS_FROM")
        dlt_entity = self._env("EXOTEL_DLT_ENTITY_ID")
        if caregiver and exotel and exotel_from and dlt_entity:
            return self._exotel_sms(
                patient_id,
                event_id,
                caregiver,
                sender=exotel_from,
                dlt_entity=dlt_entity,
                exotel=exotel,
                message=message,
            )

        telegram_token = self._env("TELEGRAM_BOT_TOKEN")
        telegram_chat_id = self._env("TELEGRAM_CHAT_ID")
        if telegram_token and telegram_chat_id:
            return self._telegram_message(
                patient_id, event_id, telegram_token, telegram_chat_id, message=message
            )

        return NotificationOutcome(
            "NOT_CONFIGURED",
            None,
            "Configure Exotel SMS or Telegram text notifications.",
            "MSG_OFFLINE",
        )

    def _send_call(self, patient_id: str, event_id: int, simulated: bool = False) -> NotificationOutcome:
        caregiver = self._env("PULSEGUARD_CAREGIVER_PHONE")
        caller_id = self._env("EXOTEL_CALLER_ID")
        flow_url = self._env("EXOTEL_CALL_FLOW_URL")
        exotel = self._exotel_base()
        if not (caregiver and caller_id and flow_url and exotel):
            return NotificationOutcome(
                "NOT_CONFIGURED",
                None,
                "Voice requires Exotel credentials, caregiver phone, caller ID, and call-flow URL.",
                "CALL_OFFLINE",
            )
        return self._exotel_call(patient_id, event_id, caregiver, caller_id, flow_url, exotel, simulated)

    @staticmethod
    def _message_text(
        patient_id: str, event_id: int, sensor_fault: bool = False,
        simulated: bool = False,
    ) -> str:
        prefix = (
            "SIMULATED PROTOTYPE TEST ONLY: generated demo heart-rate data; not a real patient event. "
            if simulated else ""
        )
        if sensor_fault:
            return prefix + (
                f"PulseGuard demo sensor alert for {patient_id} (event {event_id}): movement "
                "event is still open, but MPU6050 movement data was lost. Please check the "
                "device and contact the user. Prototype alert, not a medical diagnosis."
            )
        if simulated:
            return prefix + (
                f"PulseGuard demo alert for {patient_id} (event {event_id}): synthetic heart-rate "
                "scenario entered its configured abnormal range. Please review the demo dashboard. "
                "This is not a real patient event or medical diagnosis."
            )
        return (
            f"PulseGuard demo alert for {patient_id} (event {event_id}): unusual repeated "
            "movement pattern. Please review the caregiver dashboard. Prototype demo, "
            "not a medical diagnosis."
        )

    def _telegram_message(
        self, patient_id: str, event_id: int, token: str, chat_id: str, message: str | None = None
    ) -> NotificationOutcome:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        body = json.dumps(
            {"chat_id": chat_id, "text": message or self._message_text(patient_id, event_id)}
        ).encode("utf-8")
        request = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict):
                return NotificationOutcome("FAILED", "TELEGRAM", "Telegram returned an unexpected response.", "MSG_FAILED")
            if response.status == 200 and payload.get("ok") is True:
                return NotificationOutcome(
                    "REQUEST_ACCEPTED",
                    "TELEGRAM",
                    "Telegram accepted the message request; recipient delivery is not confirmed.",
                    "MSG_SENT",
                )
            return NotificationOutcome("FAILED", "TELEGRAM", "Telegram rejected the message request.", "MSG_FAILED")
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            return NotificationOutcome("FAILED", "TELEGRAM", "Telegram request failed or timed out.", "MSG_FAILED")

    def _exotel_sms(
        self,
        patient_id: str,
        event_id: int,
        caregiver: str,
        sender: str,
        dlt_entity: str,
        exotel: tuple[str, str, str],
        message: str | None = None,
    ) -> NotificationOutcome:
        host, account_sid, authorization = exotel
        fields = {
            "From": sender,
            "To": caregiver,
            "Body": message or self._message_text(patient_id, event_id),
            "DltEntityId": dlt_entity,
            "SmsType": "transactional",
        }
        template_id = self._env("EXOTEL_DLT_TEMPLATE_ID")
        if template_id:
            fields["DltTemplateId"] = template_id
        request = Request(
            f"https://{host}/v1/Accounts/{account_sid}/Sms/send.json",
            data=urlencode(fields).encode("utf-8"),
            headers={
                "Authorization": authorization,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict):
                return NotificationOutcome("FAILED", "EXOTEL_SMS", "Exotel returned an unexpected SMS response.", "MSG_FAILED")
            message = payload.get("SMSMessage") or {}
            if not isinstance(message, dict):
                return NotificationOutcome("FAILED", "EXOTEL_SMS", "Exotel returned an unexpected SMS status.", "MSG_FAILED")
            accepted_statuses = {"queued", "sending", "submitted", "sent"}
            sms_status = str(message.get("Status", "")).lower()
            if response.status == 200 and message.get("Sid") and sms_status in accepted_statuses:
                return NotificationOutcome(
                    "REQUEST_ACCEPTED",
                    "EXOTEL_SMS",
                    "Exotel accepted the SMS request; handset delivery is not confirmed.",
                    "MSG_SENT",
                )
            if payload.get("RestException") or sms_status in {"failed", "failed-dnd"}:
                return self._telegram_fallback(
                    patient_id, event_id, "Exotel rejected the SMS request.", message
                )
            return NotificationOutcome(
                "FAILED", "EXOTEL_SMS", "Exotel returned an unclear SMS status; fallback was skipped to avoid duplicates.", "MSG_FAILED"
            )
        except HTTPError as exc:
            # A clear client-side rejection (for example trial/KYC/DLT settings)
            # is safe to fall back from. Timeouts and server errors may be
            # ambiguous, so they must not trigger a duplicate message.
            if 400 <= exc.code < 500 and exc.code not in {408, 429}:
                return self._telegram_fallback(
                    patient_id, event_id, f"Exotel rejected SMS with HTTP {exc.code}.", message
                )
            return NotificationOutcome("FAILED", "EXOTEL_SMS", "Exotel SMS request failed or timed out.", "MSG_FAILED")
        except (URLError, TimeoutError, OSError, ValueError):
            return NotificationOutcome("FAILED", "EXOTEL_SMS", "Exotel SMS request failed or timed out.", "MSG_FAILED")

    def _telegram_fallback(
        self, patient_id: str, event_id: int, reason: str, message: str | None = None
    ) -> NotificationOutcome:
        token = self._env("TELEGRAM_BOT_TOKEN")
        chat_id = self._env("TELEGRAM_CHAT_ID")
        if not (token and chat_id):
            return NotificationOutcome("FAILED", "EXOTEL_SMS", reason, "MSG_FAILED")
        fallback = self._telegram_message(patient_id, event_id, token, chat_id, message=message)
        if fallback.status == "REQUEST_ACCEPTED":
            return NotificationOutcome(
                "REQUEST_ACCEPTED",
                "TELEGRAM",
                f"{reason} Telegram fallback accepted the message request; delivery is not confirmed.",
                "MSG_SENT",
            )
        return NotificationOutcome(
            fallback.status,
            "TELEGRAM",
            f"{reason} Telegram fallback also failed.",
            "MSG_FAILED",
        )

    def _exotel_call(
        self,
        patient_id: str,
        event_id: int,
        caregiver: str,
        caller_id: str,
        flow_url: str,
        exotel: tuple[str, str, str],
        simulated: bool = False,
    ) -> NotificationOutcome:
        host, account_sid, authorization = exotel
        fields = {
            "From": caregiver,
            "CallerId": caller_id,
            "Url": flow_url,
            "CallType": "trans",
            "CustomField": (
                f"SIMULATED DEMO TEST PulseGuard {patient_id} event {event_id}"
                if simulated else f"PulseGuard demo {patient_id} event {event_id}"
            )[:128],
        }
        request = Request(
            f"https://{host}/v1/Accounts/{account_sid}/Calls/connect.json",
            data=urlencode(fields).encode("utf-8"),
            headers={
                "Authorization": authorization,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=HTTP_TIMEOUT_SECONDS) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, dict):
                return NotificationOutcome("FAILED", "EXOTEL_VOICE", "Exotel returned an unexpected call response.", "CALL_FAILED")
            call = payload.get("Call") or {}
            if not isinstance(call, dict):
                return NotificationOutcome("FAILED", "EXOTEL_VOICE", "Exotel returned an unexpected call status.", "CALL_FAILED")
            failed_statuses = {"failed", "busy", "no-answer"}
            status = str(call.get("Status", "")).lower()
            if response.status == 200 and call.get("Sid") and status not in failed_statuses:
                return NotificationOutcome(
                    "REQUEST_ACCEPTED",
                    "EXOTEL_VOICE",
                    "Exotel accepted/started the call request; caregiver answer is not confirmed.",
                    "CALL_SENT",
                )
            return NotificationOutcome("FAILED", "EXOTEL_VOICE", "Exotel rejected the call request.", "CALL_FAILED")
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            return NotificationOutcome("FAILED", "EXOTEL_VOICE", "Exotel call request failed or timed out.", "CALL_FAILED")
