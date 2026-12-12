"""Automated test suite for PulseGuard caregiver dashboard, adapter, and simulator."""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adapter import (
    adapt_bridge_state,
    adapt_engine_record,
    detect_live_feed_row,
    format_escalation_label,
    load_engine_backend,
    send_bridge_command,
    translate_raw_row,
)
from charts import build_trend_figure
from mock_states import build_mock_history_for_state, get_mock_state_records
from simulator import ScenarioRunner, run_scenario_steps, step_engine_with_row


class AdapterTests(unittest.TestCase):
    @patch("adapter.urlopen")
    def test_send_bridge_command_sends_only_allowlisted_commands(self, mock_urlopen) -> None:
        response = mock_urlopen.return_value.__enter__.return_value
        response.status = 202
        response.read.return_value = b'{"status":"QUEUED"}'

        status, body = send_bridge_command("SIM_EVENT")

        self.assertEqual(status, 202)
        self.assertIn("QUEUED", body)
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(json.loads(request.data), {"command": "SIM_EVENT"})
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(send_bridge_command("MSG_SENT")[0], 400)
        self.assertEqual(mock_urlopen.call_count, 1)

    def test_live_bridge_state_preserves_synthetic_bpm_and_device_event(self) -> None:
        view = adapt_bridge_state(
            {
                "patient_id": "PG-DEMO",
                "freshness": "LIVE",
                "age_seconds": 0.2,
                "bpm": 184,
                "hr": 184,
                "bpm_display_status": "SIMULATED",
                "hr_source": "SIMULATED",
                "finger": True,
                "imu_ok": True,
                "motion": 0.42,
                "motion_active": True,
                "event_state": "SIM_HR_ALERT",
                "sim_ack_pending": True,
                "sim_ack_remaining_ms": 2750,
                "sim_repeat_remaining_ms": 170000,
                "device": {"connected": True, "port": "COM10", "status": "LIVE"},
                "notification_mode": "ENABLED",
            },
            notification={
                "status": "REQUEST_ACCEPTED",
                "provider": "TELEGRAM",
                "detail": "Telegram accepted the message request; recipient delivery is not confirmed.",
            },
            now=1000.0,
        )

        self.assertEqual(view["mode"], "LIVE")
        self.assertEqual(view["hr"]["value"], 184.0)
        self.assertEqual(view["hr"]["source"], "SIMULATED")
        self.assertEqual(view["alert"]["state"], "PENDING_ACK")
        self.assertTrue(view["ack"]["required"])
        self.assertEqual(view["ack"]["seconds_left"], 2.75)
        self.assertEqual(view["motion"]["value"], 0.42)
        self.assertTrue(view["motion"]["active"])
        self.assertEqual(view["notification"]["provider"], "TELEGRAM")
        self.assertEqual(view["event_state"], "SIM_HR_ALERT")

    def test_live_bridge_no_finger_and_sensor_fault_are_not_presented_as_valid_readings(self) -> None:
        no_finger = adapt_bridge_state(
            {
                "freshness": "LIVE",
                "bpm": 0,
                "hr": None,
                "bpm_display_status": "NO_FINGER",
                "hr_source": "UNAVAILABLE",
                "finger": False,
                "imu_ok": False,
                "motion": None,
                "motion_active": None,
                "event_state": "SENSOR_FAULT",
                "device": {"connected": True, "status": "LIVE"},
            },
        )
        self.assertEqual(no_finger["hr"]["display"], "000 BPM")
        self.assertIsNone(no_finger["hr"]["value"])
        self.assertEqual(no_finger["hr"]["source"], "UNAVAILABLE")
        self.assertEqual(no_finger["alert"]["state"], "SENSOR_FAULT")
        self.assertIsNone(no_finger["motion"]["value"])
        self.assertIsNone(no_finger["motion"]["active"])

    def test_stale_bridge_state_never_shows_old_bpm_as_current(self) -> None:
        stale = adapt_bridge_state(
            {
                "freshness": "STALE",
                "age_seconds": 7,
                "bpm": 184,
                "hr": 184,
                "bpm_display_status": "SIMULATED",
                "hr_source": "SIMULATED",
                "finger": True,
                "imu_ok": True,
                "motion": 0.8,
                "motion_active": True,
                "event_state": "SIM_HR_ALERT",
                "device": {"connected": True, "status": "STALE"},
            },
        )
        self.assertEqual(stale["alert"]["state"], "OFFLINE")
        self.assertIsNone(stale["hr"]["value"])
        self.assertEqual(stale["hr"]["status_note"], "TELEMETRY STALE")
        self.assertIsNone(stale["motion"]["value"])

    def test_live_repeat_cooldown_is_shown_as_a_message_window(self) -> None:
        view = adapt_bridge_state(
            {
                "freshness": "LIVE",
                "bpm": 76,
                "hr": 76,
                "bpm_display_status": "SIMULATED",
                "hr_source": "SIMULATED",
                "finger": True,
                "imu_ok": True,
                "motion": 0.03,
                "motion_active": False,
                "event_state": "CALL_COOLDOWN",
                "sim_repeat_remaining_ms": 170000,
                "device": {"connected": True, "status": "LIVE"},
            },
        )
        self.assertEqual(view["alert"]["state"], "REPEAT_WINDOW")
        self.assertEqual(view["repeat_remaining_s"], 170.0)
        self.assertIn("Repeat message window", view["alert"]["reason"])

    def test_translates_hr_and_bpm_and_unconfirmed_keys(self) -> None:
        row_hr, issues_hr = translate_raw_row(
            {
                "hr": 74,
                "motion": 0.08,
                "finger": True,
                "pulseok": True,
                "imuok": True,
                "motionactive": False,
                "eventstate": "REST",
                "source": "LIVE",
            }
        )
        self.assertEqual(issues_hr, [])
        self.assertIsNotNone(row_hr)
        self.assertEqual(row_hr["hr"], 74.0)
        self.assertEqual(row_hr["bpm"], 74.0)
        self.assertEqual(row_hr["source"], "LIVE")

        row_bpm, issues_bpm = translate_raw_row(
            {
                "bpm": 81,
                "peak": 0.91,
                "finger": 1,
                "pulseok": 1,
                "imuok": 1,
                "motionactive": True,
                "eventstate": "MOTION",
                "source": "REPLAY",
            }
        )
        self.assertEqual(issues_bpm, [])
        self.assertIsNotNone(row_bpm)
        self.assertEqual(row_bpm["hr"], 81.0)
        self.assertEqual(row_bpm["bpm"], 81.0)
        self.assertEqual(row_bpm["motion"], 0.91)
        self.assertTrue(row_bpm["motionactive"])
        self.assertEqual(row_bpm["source"], "REPLAY")

    def test_malformed_and_partial_rows_do_not_crash_and_surface_issues(self) -> None:
        none_row, none_issues = translate_raw_row(None)
        self.assertIsNone(none_row)
        self.assertEqual(none_issues, [])

        bad_type, bad_issues = translate_raw_row("not-a-dict")
        self.assertIsNone(bad_type)
        self.assertTrue(any("Malformed raw row" in msg for msg in bad_issues))

        partial, partial_issues = translate_raw_row(
            {"bpm": "NaN", "motion": -3, "motionactive": "maybe", "finger": "bad"}
        )
        self.assertIsNotNone(partial)
        self.assertIsNone(partial["hr"])
        self.assertFalse(partial["pulseok"])
        self.assertFalse(partial["finger"])
        self.assertGreaterEqual(len(partial_issues), 3)

        nan_row, nan_issues = translate_raw_row({"hr": math.nan, "motion": 0.1, "motionactive": False})
        self.assertIsNotNone(nan_row)
        self.assertIsNone(nan_row["hr"])
        self.assertTrue(any("Malformed HR" in msg for msg in nan_issues))

    def test_missing_and_stale_engine_fields_never_look_healthy(self) -> None:
        adapted_empty = adapt_engine_record({})
        self.assertEqual(adapted_empty["patient_id"], "unknown")
        self.assertEqual(adapted_empty["mode"], "OFFLINE")
        self.assertEqual(adapted_empty["device"]["conn_label"], "unknown")
        self.assertEqual(adapted_empty["device"]["age_label"], "unknown")
        self.assertEqual(adapted_empty["alert"]["state"], "UNKNOWN")
        self.assertEqual(adapted_empty["hr"]["display"], "-- BPM")
        self.assertIsNone(adapted_empty["hr"]["value"])

        adapted_zero = adapt_engine_record(
            {
                "mode": "LIVE",
                "device": {"connected": True, "age_s": 1},
                "hr": {"value": 0, "source": "LIVE", "quality": "POOR", "baseline": 72, "recovered": True},
                "alert": {"state": "STABLE", "tier": "NONE", "reason": "Test"},
            }
        )
        self.assertNotEqual(adapted_zero["hr"]["display"], "0 BPM")
        self.assertEqual(adapted_zero["hr"]["display"], "-- BPM")
        self.assertIsNone(adapted_zero["hr"]["value"])

    def test_escalation_labels_follow_strict_rules(self) -> None:
        self.assertEqual(format_escalation_label("call", "REQUESTED"), "CALL REQUESTED")
        self.assertEqual(format_escalation_label("call", "NOT_CONFIGURED"), "NOT CONFIGURED")
        self.assertEqual(format_escalation_label("call", "SENT"), "CALL SENT (SIMULATED)")
        self.assertEqual(format_escalation_label("call", "FAILED"), "CALL FAILED")
        self.assertEqual(format_escalation_label("message", "SENT"), "MESSAGE SENT (SIMULATED)")
        self.assertEqual(format_escalation_label("call", None), "unknown")

    def test_live_feed_detection_without_serial_port(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            feed = Path(tmp) / "live_feed.jsonl"
            detected, row, count = detect_live_feed_row(feed_path=feed, last_line_count=0)
            self.assertFalse(detected)
            self.assertIsNone(row)
            self.assertEqual(count, 0)

            feed.write_text(json.dumps({"bpm": 74, "motion": 0.05, "motionactive": False}) + "\n", encoding="utf-8")
            detected, row, count = detect_live_feed_row(feed_path=feed, last_line_count=0)
            self.assertTrue(detected)
            self.assertIsNotNone(row)
            self.assertEqual(row["source"], "LIVE")
            self.assertEqual(count, 1)

    def test_upstream_bridge_underscore_keys_and_provenance(self) -> None:
        # Upstream pulseguard_bridge.py telemetry with simulated HR over live serial transport
        bridge_payload = {
            "type": "telemetry",
            "patient_id": "DEMO-001",
            "source": "LIVE",
            "freshness": "LIVE",
            "hr": 184,
            "bpm": 184,
            "hr_source": "SIMULATED",
            "simulation_active": True,
            "motion": 0.02,
            "peak": 0.04,
            "finger": True,
            "pulse_ok": False,
            "imu_ok": True,
            "motion_active": False,
            "event_state": "IDLE",
            "device": {"connected": True, "status": "LIVE"},
        }
        norm, issues = translate_raw_row(bridge_payload, default_source="LIVE")
        self.assertEqual(issues, [])
        self.assertIsNotNone(norm)
        self.assertEqual(norm["source"], "LIVE")
        self.assertEqual(norm["hr_source"], "SIMULATED")
        self.assertTrue(norm["pulseok"])
        self.assertEqual(norm["hr"], 184.0)
        self.assertFalse(norm["motionactive"])

        # NO_FINGER with bpm=0 must reject 0 BPM as None
        no_finger = dict(bridge_payload, hr=None, bpm=0, finger=False, bpm_display_status="NO_FINGER", hr_source="UNAVAILABLE")
        nf_norm, _ = translate_raw_row(no_finger, default_source="LIVE")
        self.assertIsNotNone(nf_norm)
        self.assertIsNone(nf_norm["hr"])
        self.assertFalse(nf_norm["pulseok"])

        # STALE / OFFLINE bridge freshness maps to None (no row)
        stale_row, _ = translate_raw_row(dict(bridge_payload, freshness="STALE"))
        self.assertIsNone(stale_row)

        # Engine preserves hr.source="SIMULATED" and patient_id="DEMO-001"
        EngineCls, ConfigCls, _ = load_engine_backend()
        engine = EngineCls(config=ConfigCls.demo(), patient_id="PG-SYNTH-001")
        rec, _, _ = step_engine_with_row(engine, 1000.0, bridge_payload, default_source="LIVE")
        self.assertEqual(rec["patient_id"], "DEMO-001")
        self.assertEqual(rec["mode"], "LIVE")
        self.assertEqual(rec["hr"]["source"], "SIMULATED")
        self.assertEqual(rec["motion"]["source"], "LIVE")


class MockStateAndChartTests(unittest.TestCase):
    def test_all_required_alert_states_adapt_properly(self) -> None:
        records = get_mock_state_records()
        required = {
            "STABLE",
            "MOVEMENT",
            "RECOVERY_WAIT",
            "PENDING_ACK",
            "PENDING_ACK (Unrecovered HR)",
            "MESSAGE_REQUESTED",
            "CALL_REQUESTED",
            "ACKNOWLEDGED",
            "OFFLINE",
        }
        self.assertEqual(set(records.keys()), required)

        for key, rec in records.items():
            view = adapt_engine_record(rec)
            if key in {"MOVEMENT", "RECOVERY_WAIT", "OFFLINE", "PENDING_ACK (Unrecovered HR)"}:
                self.assertEqual(view["hr"]["display"], "-- BPM", msg=f"Failed for {key}")
                self.assertIsNone(view["hr"]["value"], msg=f"Plot value must be None for {key}")
            if key == "OFFLINE":
                self.assertEqual(view["device"]["conn_label"], "DEVICE OFFLINE")
                self.assertEqual(view["mode"], "OFFLINE")

    def test_plotly_chart_preserves_gaps_and_occasion_bands(self) -> None:
        history = build_mock_history_for_state("CALL_REQUESTED")
        fig = build_trend_figure(history, current_baseline=72.0, current_hr=106.0, hr_source="SIMULATED")
        hr_traces = [tr for tr in fig.data if "Heart Rate" in (tr.name or "")]
        self.assertEqual(len(hr_traces), 1)
        hr_trace = hr_traces[0]
        self.assertFalse(hr_trace.connectgaps)
        self.assertIn(None, list(hr_trace.y))
        self.assertNotIn(0, list(hr_trace.y))
        # Occasion vertical shapes should be drawn on the unified chart
        self.assertGreater(len(fig.layout.shapes), 0)


class ScenarioAndEngineContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.EngineCls, self.ConfigCls, _ = load_engine_backend()

    def test_auto_cycle_transitions_through_all_occasions_on_one_chart(self) -> None:
        cfg_demo = self.ConfigCls.demo()
        records = run_scenario_steps(self.EngineCls, cfg_demo, "auto_cycle", steps=46)
        states = [r["alert"]["state"] for r in records]
        for expected in ("STABLE", "MOVEMENT", "RECOVERY_WAIT", "PENDING_ACK", "CALL_REQUESTED", "OFFLINE"):
            self.assertIn(expected, states, msg=f"Expected {expected} in auto_cycle states: {states}")
        # After OFFLINE (33..40), rows resume at 41s+ and device reconnects
        self.assertTrue(records[-1]["device"]["connected"])

    def test_five_scenarios_end_to_end_and_repeat_identically(self) -> None:
        cfg_demo = self.ConfigCls.demo()

        s1_a = run_scenario_steps(self.EngineCls, cfg_demo, "stable", steps=12)
        s1_b = run_scenario_steps(self.EngineCls, cfg_demo, "stable", steps=12)
        self.assertEqual(s1_a[-1]["alert"]["state"], "STABLE")
        self.assertEqual(s1_a[-1]["hr"]["source"], "SIMULATED")
        self.assertEqual([r["alert"]["state"] for r in s1_a], [r["alert"]["state"] for r in s1_b])

        s2_a = run_scenario_steps(self.EngineCls, cfg_demo, "movement", steps=18)
        s2_b = run_scenario_steps(self.EngineCls, cfg_demo, "movement", steps=18)
        states_s2 = [r["alert"]["state"] for r in s2_a]
        self.assertIn("MOVEMENT", states_s2)
        self.assertIn("RECOVERY_WAIT", states_s2)
        self.assertIn("PENDING_ACK", states_s2)
        self.assertEqual(states_s2, [r["alert"]["state"] for r in s2_b])

        s3_a = run_scenario_steps(self.EngineCls, cfg_demo, "simulated_event", steps=25)
        s3_b = run_scenario_steps(self.EngineCls, cfg_demo, "simulated_event", steps=25)
        states_s3 = [r["alert"]["state"] for r in s3_a]
        self.assertIn("CALL_REQUESTED", states_s3)
        self.assertEqual(s3_a[-1]["mode"], "SIMULATED")
        self.assertEqual(states_s3, [r["alert"]["state"] for r in s3_b])

        s4_a = run_scenario_steps(self.EngineCls, cfg_demo, "no_ack", steps=40)
        s4_b = run_scenario_steps(self.EngineCls, cfg_demo, "no_ack", steps=40)
        states_s4 = [r["alert"]["state"] for r in s4_a]
        self.assertIn("MESSAGE_REQUESTED", states_s4)
        self.assertEqual(s4_a[-1]["escalation"]["message"], "REQUESTED")
        self.assertEqual(states_s4, [r["alert"]["state"] for r in s4_b])

        s5_a = run_scenario_steps(self.EngineCls, cfg_demo, "device_offline", steps=14)
        s5_b = run_scenario_steps(self.EngineCls, cfg_demo, "device_offline", steps=14)
        self.assertEqual(s5_a[-1]["alert"]["state"], "OFFLINE")
        self.assertEqual(s5_a[-1]["mode"], "OFFLINE")
        self.assertFalse(s5_a[-1]["device"]["connected"])
        self.assertEqual([r["alert"]["state"] for r in s5_a], [r["alert"]["state"] for r in s5_b])

    def test_acknowledge_and_notify_result_appear_in_timeline(self) -> None:
        cfg = self.ConfigCls.demo()
        engine = self.EngineCls(config=cfg, patient_id="PG-SYNTH-001")
        runner = ScenarioRunner()
        runner.reset("no_ack")
        queued_actions = []
        for i in range(36):
            rec, _issues, actions = step_engine_with_row(engine, 1000.0 + i, runner.next_raw_row())
            queued_actions.extend(actions)

        self.assertTrue(any(a["channel"] == "message" and a["mock"] for a in queued_actions))
        rec_sent = engine.notify_result(1036.0, "message", True)
        self.assertEqual(rec_sent["escalation"]["message"], "SENT")

        rec_ack = engine.acknowledge(1037.0, "Nurse Maya")
        self.assertEqual(rec_ack["alert"]["state"], "ACKNOWLEDGED")
        self.assertEqual(rec_ack["ack"]["acknowledged_by"], "Nurse Maya")
        event_types = [ev["type"] for ev in rec_ack["events"]]
        self.assertIn("ACTION_QUEUED_MESSAGE", event_types)
        self.assertIn("SIM_NOTIFY_MESSAGE_SENT", event_types)
        self.assertIn("ACK", event_types)


class StreamlitAppTests(unittest.TestCase):
    @patch("adapter.fetch_bridge_events", return_value=None)
    @patch("adapter.fetch_bridge_state", return_value=(False, None))
    def test_streamlit_app_starts_empty_until_device_or_simulation_started(
        self, _mock_fetch_bridge_state, _mock_fetch_bridge_events
    ) -> None:
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15)
        at.run()
        self.assertFalse(at.exception, msg=f"App raised exception on load: {at.exception}")

        rendered_html = "\n".join(el.value for el in at.markdown)
        self.assertIn("PROTOTYPE — NOT MEDICAL", rendered_html)
        self.assertIn("PG-SYNTH-001", rendered_html)
        # Ensure zero HTML lines start with 4+ spaces (prevents Markdown rendering raw <code> blocks)
        for md_el in list(at.markdown) + list(at.sidebar.markdown):
            for ln in md_el.value.splitlines():
                self.assertFalse(
                    ln.startswith("    "),
                    msg=f"Indented markdown line would render as raw code block: {ln!r}",
                )
        self.assertEqual(at.session_state["scenario_id"], "auto_cycle")
        # Must NOT add any data to the chart until device connects or user starts simulation
        self.assertFalse(at.session_state["simulation_enabled"])
        self.assertEqual(at.session_state["history"], [])
        self.assertEqual(at.session_state["last_record"]["mode"], "OFFLINE")

        # Clicking main-canvas Start Guided Demo button explicitly populates chart history
        at.button(key="btn_main_start_demo").click().run()
        self.assertFalse(at.exception)
        self.assertTrue(at.session_state["simulation_enabled"])
        self.assertGreaterEqual(len(at.session_state["history"]), 1)

        # Clicking Clear Chart resets chart back to empty awaiting state
        at.sidebar.button(key="btn_clear_chart").click().run()
        self.assertFalse(at.exception)
        self.assertFalse(at.session_state["simulation_enabled"])
        self.assertEqual(at.session_state["history"], [])

        # Clicking sidebar Start Simulation also starts simulation
        at.sidebar.button(key="btn_start_sim").click().run()
        self.assertFalse(at.exception)
        self.assertTrue(at.session_state["simulation_enabled"])
        self.assertGreaterEqual(len(at.session_state["history"]), 1)

        # Toggling demo timers preserves active simulation cleanly
        demo_toggle = at.sidebar.toggle(key="demo_timers_toggle")
        demo_toggle.set_value(True).run()
        self.assertFalse(at.exception)
        self.assertTrue(at.session_state["demo_timers"])
        self.assertTrue(at.session_state["simulation_enabled"])
        self.assertEqual(at.session_state["engine_config"].ack_timeout_s, 20)
        self.assertEqual(at.session_state["engine_config"].repeat_window_s, 30)

        for state_key in get_mock_state_records().keys():
            at.sidebar.selectbox(key="mock_preview_select").select(state_key).run()
            self.assertFalse(at.exception, msg=f"Failed rendering preview state {state_key}")
            html_out = "\n".join(el.value for el in at.markdown)
            if state_key == "OFFLINE":
                self.assertIn("DEVICE OFFLINE", html_out)
            if state_key == "PENDING_ACK":
                self.assertIn("PRESS ACK", html_out)
            if state_key == "CALL_REQUESTED":
                self.assertIn("CALL REQUESTED", html_out)

    @patch("simulator.step_engine_with_row", side_effect=AssertionError("live mode must not run the demo engine"))
    @patch(
        "adapter.fetch_bridge_events",
        return_value={
            "events": [
                {
                    "seq": 1,
                    "event_type": "action",
                    "action": "CAREGIVER_MESSAGE_REQUEST",
                    "event_id": 4,
                    "simulated": True,
                },
                {
                    "seq": 2,
                    "event_type": "notification",
                    "action": "CAREGIVER_MESSAGE_REQUEST",
                    "status": "REQUEST_ACCEPTED",
                    "provider": "TELEGRAM",
                    "detail": "Telegram accepted the request; delivery is not confirmed.",
                },
            ],
            "bridge_instance_id": "test-bridge",
            "next_after": 2,
            "cursor_ahead": False,
        },
    )
    @patch(
        "adapter.fetch_bridge_state",
        return_value=(
            True,
            {
                "patient_id": "PG-DEMO",
                "freshness": "LIVE",
                "age_seconds": 0.1,
                "bpm": 184,
                "hr": 184,
                "bpm_display_status": "SIMULATED",
                "hr_source": "SIMULATED",
                "finger": True,
                "imu_ok": True,
                "motion": 0.88,
                "motion_active": True,
                "event_state": "SIM_ACK_PENDING",
                "sim_ack_pending": True,
                "sim_ack_remaining_ms": 3200,
                "sim_repeat_remaining_ms": 0,
                "device": {"connected": True, "port": "COM10", "status": "LIVE"},
                "notification_mode": "ENABLED",
            },
        ),
    )
    def test_live_dashboard_uses_bridge_without_running_mock_alert_engine(
        self, _mock_state, _mock_events, _mock_step
    ) -> None:
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
        self.assertFalse(at.exception, msg=f"Live dashboard raised exception: {at.exception}")
        self.assertTrue(at.session_state["bridge_active"])
        self.assertEqual(at.session_state["live_bridge_state"]["bpm"], 184)
        self.assertEqual(at.session_state["timeline_extra"], [])
        self.assertTrue(any(row["type"] == "TELEGRAM_REQUEST_ACCEPTED" for row in at.session_state["bridge_timeline"]))
        html_out = "\n".join(el.value for el in at.markdown)
        self.assertIn("SIMULATED", html_out)
        self.assertIn("Accepted by Telegram", html_out)
        self.assertIn("delivery is not confirmed", html_out)

    @patch("adapter.send_bridge_command", return_value=(202, '{"status":"QUEUED"}'))
    @patch(
        "adapter.fetch_bridge_events",
        return_value={"events": [], "bridge_instance_id": "repeat-test", "next_after": 0},
    )
    @patch(
        "adapter.fetch_bridge_state",
        return_value=(
            True,
            {
                "patient_id": "PG-DEMO",
                "freshness": "LIVE",
                "age_seconds": 0.1,
                "bpm": 76,
                "hr": 76,
                "bpm_display_status": "SIMULATED",
                "hr_source": "SIMULATED",
                "finger": True,
                "imu_ok": True,
                "motion": 0.02,
                "motion_active": False,
                "event_state": "CALL_READY",
                "sim_repeat_remaining_ms": 0,
                "device": {"connected": True, "port": "COM10", "status": "LIVE"},
                "notification_mode": "ENABLED",
            },
        ),
    )
    def test_live_dashboard_shows_repeat_event_control_only_when_ready_and_finger_present(
        self, _mock_state, _mock_events, _mock_send
    ) -> None:
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
        self.assertFalse(at.exception, msg=f"Live dashboard raised exception: {at.exception}")
        buttons = [button for button in at.button if button.label == "▶ Start Repeat Test Event"]
        self.assertEqual(len(buttons), 1)
        self.assertFalse(buttons[0].disabled)
        buttons[0].click().run()
        _mock_send.assert_called_with("SIM_EVENT")


if __name__ == "__main__":
    unittest.main()
