"""Offline simulation for the PulseGuard bridge. Uses mocked serial devices and mocked
notification providers only. No hardware, network, SMS or calls. Run from the folder
containing pulseguard_bridge.py:  python offline_simulation.py"""
import sys, os, json, time, threading, http.client, types, urllib.error
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pulseguard_bridge as B, pulseguard_notifications as N


class FakeSerial:
    def __init__(s, lines=(), block=1.0):
        s.lines = list(lines); s.written = []; s.closed = False; s.block = block
    def readline(s, *a):
        if s.lines: time.sleep(0.01); return (s.lines.pop(0) + "\n").encode()
        time.sleep(s.block); return b""
    def write(s, b): s.written.append(b)
    def flush(s): pass
    def close(s): s.closed = True

def tel(ts, hr=72, **k):
    d = dict(type="telemetry", ts_ms=ts, event_id=0, hr=hr, motion=0.02, peak=0.04, finger=True,
             pulse_ok=True, imu_ok=True, lcd_ok=True, motion_active=False, hr_status="VALID",
             ppg_raw=500, event_state="IDLE", source="LIVE"); d.update(k); return json.dumps(d)
def act(ts, eid, a): return json.dumps(dict(type="action", ts_ms=ts, event_id=eid, action=a))
def mk(notifier=None, stale=3.0):
    st = B.BridgeState("DEMO-001", stale)
    return st, B.SerialWorker("COMX", 115200, st, notifier or N.NotificationRouter(False))

class Resp:
    def __init__(s, body): s.b = body; s.status = 200
    def read(s): return s.b
    def __enter__(s): return s
    def __exit__(s, *a): pass

ENV = dict(EXOTEL_API_KEY="k", EXOTEL_API_TOKEN="t", EXOTEL_ACCOUNT_SID="sid",
           PULSEGUARD_CAREGIVER_PHONE="+910000000000", EXOTEL_SMS_FROM="EXOTEL",
           EXOTEL_DLT_ENTITY_ID="123456", TELEGRAM_BOT_TOKEN="tok", TELEGRAM_CHAT_ID="1",
           EXOTEL_CALLER_ID="c", EXOTEL_CALL_FLOW_URL="http://f")

def run(mode, action="CAREGIVER_MESSAGE_REQUEST"):
    calls = []
    def uo(req, timeout=None):
        exo = "exotel" in req.full_url
        calls.append(req.full_url.split("/v1/")[-1] if exo else "telegram")
        if exo:
            if mode == "4xx": raise urllib.error.HTTPError(req.full_url, 403, "no", {}, None)
            if mode == "timeout": raise TimeoutError()
            if mode == "5xx": raise urllib.error.HTTPError(req.full_url, 500, "x", {}, None)
            if mode == "html": return Resp(b"<xml/>")
            return Resp(json.dumps({"SMSMessage": {"Sid": "x", "Status": "queued"},
                                    "Call": {"Sid": "y", "Status": "in-progress"}}).encode())
        return Resp(b'{"ok":true}')
    with mock.patch.dict("os.environ", ENV), mock.patch.object(N, "urlopen", uo):
        o = N.NotificationRouter(True).send(action, "DEMO-001", 1)
    return (o.status, o.provider, o.firmware_command, calls)

R = {}
R["sms_ok"] = run("ok"); R["sms_4xx_fallback"] = run("4xx"); R["sms_timeout_nofallback"] = run("timeout")
R["sms_5xx"] = run("5xx"); R["sms_nonjson"] = run("html"); R["call_ok"] = run("ok", "CAREGIVER_CALL_REQUEST")
R["disabled"] = N.NotificationRouter(False).send("CAREGIVER_MESSAGE_REQUEST", "D", 1).status
with mock.patch.dict("os.environ", {}, clear=True):
    R["not_configured"] = N.NotificationRouter(True).send("CAREGIVER_CALL_REQUEST", "D", 1).status

st, w = mk(); sent = []
w._notification_pool = mock.Mock(); w._notification_pool.submit = lambda f, *a: sent.append(a)
for l in [act(5000, 1, "CAREGIVER_MESSAGE_REQUEST"), act(5100, 1, "CAREGIVER_MESSAGE_REQUEST"),
          act(100, 1, "CAREGIVER_MESSAGE_REQUEST")]: w._handle_line(l)
R["dedup_submits_expect_2"] = len(sent)

st, w = mk(); w._handle_line(act(1, 1, "CAREGIVER_MESSAGE_REQUEST"))
for i in range(1100): w._handle_line(tel(i + 10))
ev = st.events_after(0, 2000)
R["action_survives_telemetry_flood"] = any(e.get("event_type") == "action" for e in ev["events"])
R["truncation"] = (ev["truncated"], ev["important_events_truncated"])
R["cursor_ahead"] = st.events_after(99999, 10)["cursor_ahead"]

st, w = mk()
for l in ["garbage", "[1]", '{"type":"telemetry","hr":NaN}', '{"type":"x"}',
          '{"type":"telemetry","hr":300,"pulse_ok":true,"finger":true,"imu_ok":true,"motion":-1}', tel(1, hr=True)]:
    w._handle_line(l)
R["malformed_parse_errors_expect_3"] = st._parse_errors
R["bool_hr_becomes_null"] = st._latest_telemetry["hr"] is None

st, w = mk()
w._feed_serial_chunk(b"x" * (B.MAX_SERIAL_LINE_BYTES + 1))
R["oversized_serial_line_counted"] = st._parse_errors == 1
R["oversized_serial_line_discarded"] = w._discarding_oversized_serial_line
w._feed_serial_chunk(b"discarded-tail\n")
w._feed_serial_chunk((tel(2) + "\n").encode())
R["valid_line_after_oversize"] = st._latest_telemetry is not None and st._latest_telemetry["ts_ms"] == 2

st, w = mk(stale=0.2); st.set_connection(True, "COMX"); st.add_telemetry(json.loads(tel(1)))
a = st.snapshot()["freshness"]; time.sleep(0.3); b = st.snapshot()
st.set_connection(False, "COMX", "x"); c = st.snapshot()
R["freshness_LIVE_STALE_OFFLINE"] = (a, b["freshness"], b["hr"], c["freshness"], c["hr"])
sr, _ = mk(stale=3.0); sr.set_connection(True, "COMR"); sr.add_telemetry(json.loads(tel(1)))
sr.set_connection(False, "COMR", "quick unplug")
sr.set_connection(True, "COMR")
d = sr.snapshot()
R["reconnect_requires_new_telemetry"] = (d["freshness"], d["hr"])
sr.add_telemetry(json.loads(tel(2)))
R["telemetry_after_reconnect_restores_live"] = sr.snapshot()["freshness"]

devs = [FakeSerial([tel(1), "bad", act(2, 7, "CAREGIVER_MESSAGE_REQUEST")], block=0.2), FakeSerial([tel(1)], block=0.2)]
orig = devs[0].readline; fail = {"on": False}
def rl(*a):
    if not devs[0].lines: fail["on"] = True
    if fail["on"]: raise OSError("unplug")
    return orig()
devs[0].readline = rl; opens = []
def Serial(port, baud, timeout=1):
    opens.append(port)
    if len(opens) == 2: raise OSError("port busy")
    return devs[0] if len(opens) == 1 else devs[1]
fake = types.ModuleType("serial"); fake.Serial = Serial
B.SERIAL_RETRY_SECONDS = 0.2
st, w = mk()
with mock.patch.dict(sys.modules, {"serial": fake}):
    w.start(); time.sleep(1.5); R["ack_after_reconnect"] = w.write_command("ACK"); w.stop(); w.join(3)
R["open_fail_events"] = [e.get("detail") for e in st._history if e["event_type"] == "connection_error"]
R["connection_events"] = [e["status"] for e in st._history if e["event_type"] == "connection"]

st, w = mk(); srv = B.BridgeHTTPServer(("127.0.0.1", 0), st, w, False); port = srv.server_address[1]
server_thread = threading.Thread(target=srv.serve_forever, daemon=True); server_thread.start()
def post(path, body, h=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=3); hh = {"Content-Type": "application/json"}; hh.update(h or {})
    c.request("POST", path, body=body, headers=hh); r = c.getresponse(); r.read()
    if path != "/nope": c.close()
    return r.status, c
ACK = '{"command":"ACK"}'
R["ack_offline_503"] = post("/api/v1/commands", ACK)[0]
w._serial = FakeSerial()
R["ack_ok_202"] = post("/api/v1/commands", ACK)[0]
R["text_plain_415"] = post("/api/v1/commands", ACK, {"Content-Type": "text/plain"})[0]
R["origin_403"] = post("/api/v1/commands", ACK, {"Origin": "http://evil"})[0]
R["bad_host_403"] = post("/api/v1/commands", ACK, {"Host": "evil.example"})[0]
R["other_command_400"] = post("/api/v1/commands", '{"command":"MSG_SENT"}')[0]
R["oversize_400"] = post("/api/v1/commands", '{"command":"ACK","x":"' + "a" * 5000 + '"}')[0]
R["nan_400"] = post("/api/v1/commands", '{"command":NaN}')[0]
R["ack_writes_expect_1"] = len(w._serial.written)
s, c = post("/nope", ACK); c.request("GET", "/healthz"); health_response = c.getresponse(); health_response.read()
R["keepalive_after_error"] = (s, health_response.status); c.close()
c = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
for q in ["after=x", "limit=abc", "after=-5&limit=0", "limit=999999"]:
    c.request("GET", "/api/v1/events?" + q); r = c.getresponse(); r.read(); R["events?" + q] = r.status
srv.shutdown(); srv.server_close(); server_thread.join(2); c.close()

st, w = mk(); w._serial = FakeSerial(block=1.0)
def reader():
    while not w.stop_event.is_set():
        with w._serial_lock: d = w._serial
        d.readline()
threading.Thread(target=reader, daemon=True).start(); time.sleep(0.1)
t0 = time.time(); w.write_command("ACK"); R["ack_latency_s_during_blocking_read"] = round(time.time() - t0, 3); w.stop_event.set()

checks = {
    "SMS accepted": R["sms_ok"][0:3] == ("REQUEST_ACCEPTED", "EXOTEL_SMS", "MSG_SENT") and R["sms_ok"][3][0].endswith("Sms/send.json"),
    "4xx falls back to Telegram": R["sms_4xx_fallback"][0:3] == ("REQUEST_ACCEPTED", "TELEGRAM", "MSG_SENT") and R["sms_4xx_fallback"][3][-1] == "telegram",
    "timeout, 5xx and non-JSON do not fallback": all(R[k][0] == "FAILED" and len(R[k][3]) == 1 for k in ("sms_timeout_nofallback", "sms_5xx", "sms_nonjson")),
    "voice accepted": R["call_ok"][0:3] == ("REQUEST_ACCEPTED", "EXOTEL_VOICE", "CALL_SENT") and R["call_ok"][3][0].endswith("Calls/connect.json"),
    "notifications disabled and missing credentials handled": R["disabled"] == "DISABLED" and R["not_configured"] == "NOT_CONFIGURED",
    "dedup resets on clock reset": R["dedup_submits_expect_2"] == 2,
    "important action survives telemetry flood": R["action_survives_telemetry_flood"] is True and R["truncation"] == (True, False),
    "future cursor reported": R["cursor_ahead"] is True,
    "malformed records counted and bool heart rate nulled": R["malformed_parse_errors_expect_3"] == 3 and R["bool_hr_becomes_null"] is True,
    "oversized serial frame discarded and recovery succeeds": R["oversized_serial_line_counted"] and R["oversized_serial_line_discarded"] and R["valid_line_after_oversize"],
    "freshness and offline readings": R["freshness_LIVE_STALE_OFFLINE"] == ("LIVE", "STALE", None, "OFFLINE", None),
    "reconnect hides pre-disconnect telemetry until a new sample": R["reconnect_requires_new_telemetry"] == ("UNKNOWN", None) and R["telemetry_after_reconnect_restores_live"] == "LIVE",
    "serial reconnect emits errors and accepts ACK": R["ack_after_reconnect"] is True and R["open_fail_events"] == ["Serial open failed (OSError)."] and R["connection_events"] == ["CONNECTED", "DISCONNECTED", "CONNECTED", "DISCONNECTED"],
    "HTTP ACK statuses and rejections": (R["ack_offline_503"], R["ack_ok_202"], R["text_plain_415"], R["origin_403"], R["bad_host_403"], R["other_command_400"], R["oversize_400"], R["nan_400"], R["ack_writes_expect_1"]) == (503, 202, 415, 403, 403, 400, 400, 400, 1),
    "rejected request closes cleanly": R["keepalive_after_error"] == (404, 200),
    "event query validation and clamping": [R["events?" + q] for q in ("after=x", "limit=abc", "after=-5&limit=0", "limit=999999")] == [400, 400, 200, 200],
    "ACK write is not blocked by a serial read": R["ack_latency_s_during_blocking_read"] < 0.5,
}
failed = [name for name, passed in checks.items() if not passed]
print(json.dumps({"passed": len(checks) - len(failed), "total": len(checks), "failed": failed, "results": R}, indent=1, default=str))
if failed:
    raise SystemExit(1)
