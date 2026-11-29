"""
Click-to-go page for the test robot, with live video. Run on the Pi:

    python -m weedbot.web            # listens on 127.0.0.1:8090 only

and open it from another computer through an SSH tunnel (nothing is exposed on the network):

    ssh -N -L 8090:127.0.0.1:8090 meta      then browse to http://localhost:8090

Left: a reference photo. Click a point on it and the robot steers the pencil tip over it.
Right: live video with the target (red), the point under the tip (blue) and the tip as seen (green).
Mode "streaming" steers continuously from the live estimates; "step" does stop / look / move.
Floor positions come from the printed ArUco sheet, so the clicked point keeps its meaning as the robot moves.
"""
from __future__ import annotations
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import numpy as np
from .calibration import Calibration
from .robot import MBot2
from .servo import PointServo
from .stream import LiveVision, StreamServo, markers_visible_at
from .vision import SheetLocator, floor_to_page

WORK = os.path.abspath("runs/web")
PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Weedbot click-to-go</title>
<style>
:root{--bg:#f2f4f1;--panel:#fff;--fg:#1b231e;--muted:#5c6a61;--line:#d3dad3;--accent:#2f7d4f;--target:#d2452f;--tip:#1e6fd9}
@media (prefers-color-scheme:dark){:root{--bg:#121714;--panel:#1a211d;--fg:#e5ebe6;--muted:#98a59c;--line:#2c3630;--accent:#6cc28f;--target:#ff7a63;--tip:#6aa8ff}}
body{margin:0;background:var(--bg);color:var(--fg);font:14.5px/1.5 system-ui,sans-serif}
.wrap{max-width:1300px;margin:0 auto;padding:18px 16px 40px;display:grid;gap:14px}
h1{font-size:22px;margin:0}.muted{color:var(--muted)}
.row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:14px}@media(max-width:860px){.row{grid-template-columns:minmax(0,1fr)}}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:10px;display:grid;gap:8px;min-width:0}
.imgbox{position:relative}.imgbox img{width:100%;display:block;border-radius:4px}
#ref{cursor:crosshair}#mark{position:absolute;width:26px;height:26px;margin:-13px 0 0 -13px;border:3px solid var(--target);border-radius:50%;pointer-events:none;display:none}
button,select{font:500 14px system-ui;padding:8px 12px;border-radius:6px;border:1px solid var(--line);background:var(--panel);color:var(--fg);cursor:pointer}
button:disabled{opacity:.45}
.bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.pill{font:12.5px ui-monospace,monospace;padding:2px 9px;border-radius:999px;background:color-mix(in srgb,var(--accent) 15%,transparent);color:var(--accent)}
.pill.busy{background:color-mix(in srgb,var(--tip) 16%,transparent);color:var(--tip)}
#log{font:12px ui-monospace,monospace;color:var(--muted);max-height:260px;overflow:auto;white-space:pre-wrap;margin:0}
</style></head><body><div class="wrap">
<div><h1>Weedbot click-to-go</h1><div class="muted">Click a point on the reference photo. The robot moves the pencil tip over it, watching the live camera as it goes.</div></div>
<div class="bar"><span class="pill" id="state">connecting</span><span id="err" class="muted"></span>
<label for="mode" class="muted">Mode</label><select id="mode"><option value="stream">Streaming (continuous)</option><option value="step">Step (stop, look, move)</option></select>
<button id="newref">Take new reference photo</button><button id="stop">Stop</button></div>
<div class="row">
 <div class="panel"><b>Reference photo (click a target)</b><div class="imgbox"><img id="ref" alt="reference photo"><div id="mark"></div></div></div>
 <div class="panel"><b>Live camera</b><div class="imgbox"><img id="live" src="/stream.mjpg" alt="live camera"></div>
 <div class="muted">Red cross: target, with the distance left. Blue dot: point under the tip. Green ring: the tip as the camera sees it.</div></div>
</div>
<div class="panel"><b>Log</b><pre id="log"></pre></div>
</div><script>
let refv=-1;const $=id=>document.getElementById(id);
async function post(url,body){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});return r.json()}
$('ref').addEventListener('click',async e=>{const r=e.target.getBoundingClientRect();const fx=(e.clientX-r.left)/r.width,fy=(e.clientY-r.top)/r.height;
 const m=$('mark');m.style.left=(fx*100)+'%';m.style.top=(fy*100)+'%';m.style.display='block';const res=await post('/goto',{fx,fy,mode:$('mode').value});if(res.error)alert(res.error)});
$('newref').onclick=()=>post('/reference');$('stop').onclick=()=>post('/stop');
$('live').onerror=()=>setTimeout(()=>{$('live').src='/stream.mjpg?'+Date.now()},1500);
async function poll(){try{const s=await (await fetch('/status')).json();
 $('state').textContent=s.busy?s.busy:'ready';$('state').className='pill'+(s.busy?' busy':'');
 $('err').textContent=s.last_result||'';
 $('log').textContent=s.log.slice().reverse().join('\n');$('newref').disabled=!!s.busy;
 if(s.ref_version!==refv){refv=s.ref_version;$('ref').src='/ref.jpg?v='+s.ref_version}
}catch(e){$('state').textContent='offline'}setTimeout(poll,1000)}poll();
</script></body></html>"""


class App:
    def __init__(self):
        os.makedirs(WORK, exist_ok=True)
        self.cal = Calibration.load()
        self.vision = LiveVision(self.cal)
        self.loc = SheetLocator(self.cal)
        self.bot = None
        self.lock = threading.Lock()
        self.busy, self.log = "connecting to robot", []
        self.ref_view, self.ref_version = None, 0
        self.last_result = ""
        self.runner = None
        threading.Thread(target=self._startup, daemon=True).start()

    def say(self, msg):
        line = time.strftime("%H:%M:%S ") + msg
        self.log.append(line); self.log = self.log[-300:]
        print(line, flush=True)

    def _startup(self):
        try:
            self.bot = MBot2(cal=self.cal).connect()
            self.say("robot connected, battery %d%%; camera streaming" % self.bot.battery())
            self.busy = None
            self.take_reference()
        except Exception as e:
            self.busy = "error: %s" % e; self.say(self.busy)

    def take_reference(self):
        with self.lock:
            self.busy = "taking reference photo"
            try:
                est = self.vision.fresh_after(time.time())
                if not est.ok:
                    raise LookupError("no sheet markers in view")
                tpx = self.cal.tool_px_for(est.view.image.shape[1])
                est.view.annotate(os.path.join(WORK, "ref_small.jpg"), tool_xy=est.tool, tool_px=tpx, scale=1.0)
                self.ref_view = est.view; self.ref_version += 1
                self.say("reference photo: markers %s" % est.markers)
            except Exception as e:
                self.say("reference photo failed: %s" % e)
            finally:
                self.busy = None

    def goto(self, fx, fy, mode="stream"):
        if self.busy and self.busy.startswith("moving") and self.runner:
            self.runner.stop_requested = True                 # a new click replaces the move in progress
            self.say("new target: stopping the current move")
            for _ in range(60):
                if not self.busy:
                    break
                time.sleep(0.05)
        if self.busy:
            return {"error": "busy: " + self.busy}
        if self.ref_view is None:
            return {"error": "no reference photo yet"}
        h, w = self.ref_view.image.shape[:2]
        target = self.ref_view.floor_point((fx * w, fy * h), 0.0)
        now = self.vision.latest
        if now.ok:
            seen = markers_visible_at(now.view, now.robot, now.tool, target, self.vision.kin)
            if len(seen) < 2:                                  # one marker at the frame edge is not enough to steer
                p = floor_to_page(target)
                self.say("refused target page (%.0f, %.0f) mm: the camera would lose the sheet there; pick a point further inside" % (p[0], p[1]))
                return {"error": "That point is too close to the edge: with the pencil there, the camera would see fewer than 2 markers (%s). Pick a point further inside the sheet." % (seen or "none")}
        else:
            return {"error": "the camera can't see the sheet right now; move the robot back over it"}
        threading.Thread(target=self._run, args=(target, mode), daemon=True).start()
        return {"ok": True, "target_page": floor_to_page(target).round(1).tolist()}

    def _run(self, target, mode):
        with self.lock:
            self.busy = "moving (%s)" % mode
            try:
                p = floor_to_page(target)
                self.say("target: page (%.1f, %.1f) mm, %s mode" % (p[0], p[1], mode))
                t0 = time.time()
                if mode == "step":
                    self.runner = PointServo(self.bot, self.vision, self.loc, WORK)
                    r = self.runner.run(target, tol_mm=1.5, log=self.say)
                    summary = "%s: %.1f mm after %d looks, %.1f s" % ("arrived" if r.converged else "stopped", r.final_error_mm, len(r.steps), time.time() - t0)
                else:
                    self.runner = StreamServo(self.bot, self.vision)
                    r = self.runner.run(target, tol_mm=1.5, log=self.say)
                    outcome = "arrived" if r.converged else ("lost the sheet, backed out" if r.lost_sheet else "stopped")
                    summary = "%s: %.1f mm in %.1f s (%d speed commands, %d camera estimates)" % (
                        outcome, r.final_error_mm, r.seconds, r.commands, r.estimates)
                    with open(os.path.join(WORK, "trace_%d.json" % int(t0)), "w") as f:
                        json.dump({"target_page": p.tolist(), "converged": r.converged, "final_error_mm": r.final_error_mm,
                                   "seconds": r.seconds, "trace": r.trace}, f)
                self.last_result = summary
                self.say(summary)
            except Exception as e:
                self.say("move failed: %s" % e)
                try:
                    self.bot.stop()
                except Exception:
                    pass
            finally:
                self.busy = None

    def stop(self):
        if self.runner:
            self.runner.stop_requested = True
        self.say("stop requested")
        return {"ok": True}

    def status(self):
        return {"busy": self.busy, "log": self.log[-60:], "ref_version": self.ref_version,
                "last_result": self.last_result, "fps": round(self.vision.fps, 1)}


APP = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def _json(self, obj):
        self._send(200, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/":
            self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        elif path == "/status":
            self._json(APP.status())
        elif path == "/ref.jpg":
            f = os.path.join(WORK, "ref_small.jpg")
            self._send(200, open(f, "rb").read(), "image/jpeg") if os.path.exists(f) else self._send(404, b"", "text/plain")
        elif path == "/stream.mjpg":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store"); self.end_headers()
            try:
                while True:
                    jpg = APP.vision.jpeg()
                    if jpg:
                        self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpg))
                        self.wfile.write(jpg); self.wfile.write(b"\r\n")
                    time.sleep(0.15)
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/goto":
            self._json(APP.goto(float(body["fx"]), float(body["fy"]), body.get("mode", "stream")))
        elif self.path == "/reference":
            if APP.busy:
                self._json({"error": "busy"})
            else:
                threading.Thread(target=APP.take_reference, daemon=True).start(); self._json({"ok": True})
        elif self.path == "/stop":
            self._json(APP.stop())
        else:
            self._send(404, b"not found", "text/plain")


def main(host="127.0.0.1", port=8090):
    global APP
    APP = App()
    print("weedbot web on http://%s:%d (use an SSH tunnel to reach it)" % (host, port), flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
