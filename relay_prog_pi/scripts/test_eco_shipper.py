"""eco_shipper.py 시험: 채움 단계 읽기, 본문이 서버 검사(dashboard/server/eco.py)를 통과하는지, 예전 서버면 v2로 다시 보내는지.

사용 (저장소 맨 위에서): dashboard/.venv/bin/python relay_prog_pi/scripts/test_eco_shipper.py
"""
import json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent / "dashboard"))   # 서버 검사(server/eco.py)로 본문 확인
import eco_shipper as E
from server.eco import validate, EcoError

d = Path(tempfile.mkdtemp())
st = d / "fill_state.json"
assert E.bin_fill(st) is None                                  # 파일 없음
st.write_text('{"level": "filling", "smooth": 38.1}')
f = E.bin_fill(st)
assert f["level"] == "filling" and f["smooth"] == 38.1 and f["measured_at"][-6] in "+-", f
st.write_text('{"level": "half", "smooth": 38.1}'); assert E.bin_fill(st) is None
st.write_text('{"level": "empty", "smooth": true}'); assert E.bin_fill(st)["smooth"] is None
st.write_text("garbage"); assert E.bin_fill(st) is None

cfg = {"robot_id": "LIMBO-01", "window_start": "2026-12-05T17:08:18+09:00", "token": "t" * 20}
now = E.datetime.now().astimezone().isoformat(timespec="seconds")
st.write_text('{"level": "near_full", "smooth": 71.2}')
v3 = E.build_body(cfg, 51, 30, now, "ok", E.bin_fill(st))
assert validate(v3)["fill"]["level"] == "near_full"
assert validate(E.build_body(cfg, 51, 30, now, "ok", None))["fill"] is None
v2 = E.build_body(cfg, 51, 30, now, "ok")
assert v2["schema_version"] == 2 and "bin_fill" not in v2 and validate(v2)["fill"] is None

# 예전 서버(v3 거부)와 새 서버를 흉내: 실제 validate로 검사
mode = {"old": True}; got = []
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        got.append(body["schema_version"])
        if mode["old"] and body["schema_version"] == 3:
            code, out = 422, b'{"error":{"message":"schema_version must be 1 or 2"}}'
        else:
            try: validate(body); code, out = 200, b'{"accepted":true}'
            except EcoError as e: code, out = 422, str(e).encode()
        self.send_response(code); self.end_headers(); self.wfile.write(out)
    def log_message(self, *a): pass
srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}/api/v1/eco"
c = dict(cfg, endpoint=url)
s, r = E.send(c, v3); assert s == 422 and E.contract_rejected(s, r)
assert not E.contract_rejected(422, "Counts went backwards from the last accepted counts")
s, r = E.send(c, v2); assert s == 200
mode["old"] = False
s, r = E.send(c, v3); assert s == 200, r

# main 루프 한 번 (--once): 예전 서버 → v3 거부 후 같은 주기에 v2
(d / "outbox").mkdir(); (d / "outbox" / "fill_state.json").write_text('{"level": "filling", "smooth": 40}')
conf = d / "eco_config.json"
conf.write_text(json.dumps({"endpoint": url, "token": "t" * 20, "robot_id": "LIMBO-01",
    "outbox_dir": str(d / "outbox"), "state_path": str(d / "eco_state.json"), "camera_status": str(d / "none.json")}))
for old, want in ((True, [3, 2]), (False, [3])):
    mode["old"] = old; got.clear()
    sys.argv = ["x", "--config", str(conf), "--once"]; E.main()
    assert got == want, (old, got)
print("SHIPPER_FILL_OK")
