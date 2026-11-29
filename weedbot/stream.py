"""
Streaming (continuous) visual servoing: vision and wheel control run side by side.

  LiveVision     one thread grabs camera frames continuously and keeps the newest position estimate
                 (tool point, robot pose, markers seen) and frame, about 7+ per second.
  StreamServo    steers the wheels continuously toward a floor target from the newest estimate:
                 speed proportional to the remaining distance, capped, with a minimum crawl speed,
                 and a short forward prediction to cover the frame's age. When it is inside the
                 tolerance it stops, waits for the camera post to settle, and confirms with fresh frames.

    vision = LiveVision(cal)
    with MBot2(cal=cal) as bot:
        StreamServo(bot, vision).run(target_xy)

LiveVision also offers capture() so the step-by-step PointServo can share the same camera.
"""
from __future__ import annotations
import math
import threading
import time
from dataclasses import dataclass, field
import cv2
import numpy as np
from .calibration import Calibration
from .kinematics import DiffDrive, Pose2D
from .vision import SheetLocator, View


@dataclass
class Estimate:
    t: float                         # capture time (time.time())
    seq: int
    view: View | None
    tool: np.ndarray | None          # floor point under the tool
    robot: Pose2D | None
    markers: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.view is not None


class LiveVision:
    def __init__(self, cal: Calibration, size=(1296, 972)):
        from picamera2 import Picamera2
        self.cal, self.size = cal, size
        self.loc, self.kin = SheetLocator(cal), DiffDrive(cal)
        self.cam = Picamera2()
        self.cam.configure(self.cam.create_video_configuration(main={"size": size, "format": "RGB888"}, buffer_count=4))
        self.cam.start()
        time.sleep(1.0)
        self.tool_px = cal.tool_px_for(size[0])
        self.lock, self.cond = threading.Lock(), threading.Condition()
        self.latest = Estimate(0.0, 0, None, None, None)
        self.frame = None
        self.fps = 0.0
        self.overlay_target = None
        self._run = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        seq, t_prev = 0, time.time()
        while self._run:
            frame = self.cam.capture_array()
            t = time.time()
            seq += 1
            try:
                view = self.loc.locate(frame)
                tool = view.floor_point(self.tool_px, self.cal.tool_height_mm)
                robot = self.kin.robot_pose(view.camera_xy, view.camera_heading)
                est = Estimate(t, seq, view, tool, robot, view.markers)
            except LookupError:
                est = Estimate(t, seq, None, None, None)
            with self.cond:
                self.latest, self.frame = est, frame
                self.fps = 0.8 * self.fps + 0.2 / max(t - t_prev, 1e-3)
                self.cond.notify_all()
            t_prev = t

    def wait_new(self, after_seq: int, timeout: float = 1.0) -> Estimate:
        """Block until an estimate newer than after_seq arrives (or timeout); return the newest."""
        with self.cond:
            self.cond.wait_for(lambda: self.latest.seq > after_seq, timeout)
            return self.latest

    def fresh_after(self, t: float, timeout: float = 1.5) -> Estimate:
        """First estimate from a frame captured after time t."""
        end = time.time() + timeout
        est = self.latest
        while time.time() < end:
            est = self.wait_new(est.seq, end - time.time())
            if est.t > t:
                return est
        return est

    # ---- compatibility with the step-by-step servo (Camera interface)
    def capture(self, path: str | None = None, settle: bool = True):
        t = time.time() + (0.3 if settle else 0.0)
        while time.time() < t:
            time.sleep(0.02)
        est = self.fresh_after(t)
        img = self.frame
        if path:
            cv2.imwrite(path, img)
        return img

    # ---- live view
    def jpeg(self, quality=70) -> bytes:
        with self.lock:
            img, est, target = self.frame, self.latest, self.overlay_target
        if img is None:
            return b""
        im = img.copy()
        if est.ok:
            if target is not None:
                t = est.view.pixel_of(target)
                cv2.circle(im, t, 14, (0, 0, 255), 3)
                cv2.line(im, (t[0] - 24, t[1]), (t[0] + 24, t[1]), (0, 0, 255), 2)
                cv2.line(im, (t[0], t[1] - 24), (t[0], t[1] + 24), (0, 0, 255), 2)
                d = float(np.linalg.norm(np.asarray(target) - est.tool))
                cv2.putText(im, "%.1f mm" % d, (t[0] + 20, t[1] - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
            cv2.circle(im, est.view.pixel_of(est.tool), 8, (255, 120, 0), -1)
        cv2.circle(im, (int(self.tool_px[0]), int(self.tool_px[1])), 10, (0, 220, 0), 2)
        cv2.putText(im, "%.1f fps  markers %s" % (self.fps, est.markers if est.ok else "none"), (12, 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        ok, buf = cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, quality])
        return buf.tobytes() if ok else b""

    def close(self):
        self._run = False
        self.thread.join(timeout=2)
        self.cam.stop(); self.cam.close()


@dataclass
class StreamResult:
    target_xy: tuple
    converged: bool
    final_error_mm: float
    seconds: float
    commands: int
    estimates: int
    trace: list = field(default_factory=list)     # (t, error_mm, left_rpm, right_rpm)
    lost_sheet: bool = False


def markers_visible_at(view: View, robot: Pose2D, tool_xy, target_xy, kin: DiffDrive, margin_px=40) -> list:
    """Markers the camera should still see once the tool is at target_xy. The robot gets there by driving
    and turning (from the motion model), and the camera turns with it, so a marker's position relative to the
    robot afterwards is mapped back into today's image to check it would be in frame."""
    from .vision import sheet_marker_corners, page_to_floor
    from .kinematics import Motion
    J = kin.point_jacobian(robot, np.asarray(tool_xy, float))
    u = np.linalg.solve(J, np.asarray(target_xy, float) - np.asarray(tool_xy, float))
    after = kin.apply(robot, Motion(float(u[0]), float(u[1])))
    def rot(a, v):
        c, s_ = math.cos(a), math.sin(a)
        return np.array([c * v[0] - s_ * v[1], s_ * v[0] + c * v[1]])
    h, w = view.image.shape[:2]
    seen = []
    for mid in range(6):
        ok = True
        for c in sheet_marker_corners(mid):
            local = rot(-after.heading, page_to_floor(c) - after.xy)       # corner relative to the robot afterwards
            equiv = robot.xy + rot(robot.heading, local)                     # same place relative to the robot now
            x, y = view.pixel_of(equiv)
            if not (margin_px <= x <= w - margin_px and margin_px <= y <= h - margin_px):
                ok = False; break
        if ok:
            seen.append(mid)
    return seen


class StreamServo:
    def __init__(self, bot, vision: LiveVision):
        self.bot, self.vision, self.kin, self.cal = bot, vision, bot.kin, bot.cal
        self.stop_requested = False

    def _wheel_rpm(self, v_mm_s: float, w_rad_s: float) -> tuple[float, float]:
        half = w_rad_s * self.cal.track_mm / 2
        k = self.cal.mm_per_wheel_deg * 6.0            # mm/s per rpm
        return (v_mm_s - half) / k, (v_mm_s + half) / k

    def back_out(self, start_enc, log=print):
        """Drive the wheels back to where they were at the start of the run (the sheet was in view there)."""
        now = self.bot.encoders()
        dl, dr = start_enc[0] - now[0], start_enc[1] - now[1]
        if max(abs(dl), abs(dr)) >= 2:
            log("backing out along the wheel path: %+.0f / %+.0f deg" % (dl, dr))
            self.bot.turn_wheels(dl, dr, max_rpm=20)

    def run(self, target_xy, tol_mm=1.5, gain=1.3, max_speed_mm_s=60.0, max_turn_deg_s=35.0,
            min_rpm=3.0, timeout_s=25.0, lost_s=1.0, log=print) -> StreamResult:
        target = np.asarray(target_xy, float)
        self.vision.overlay_target = target
        self.stop_requested = False
        t0 = time.time()
        res = StreamResult(tuple(target), False, float("nan"), 0.0, 0, 0)
        cmd = (0.0, 0.0)                               # last wheel rpm sent
        cmd_v = np.zeros(2)                            # last (mm/s forward, rad/s turn) sent
        est = self.vision.latest
        last_log = 0.0
        start_enc = self.bot.encoders()
        last_good = time.time()
        res.lost_sheet = False
        try:
            while time.time() - t0 < timeout_s and not self.stop_requested:
                est = self.vision.wait_new(est.seq, 0.6)
                res.estimates += 1
                if not est.ok or time.time() - est.t > 0.6:
                    if cmd != (0.0, 0.0):
                        self.bot.stop(); cmd = (0.0, 0.0); cmd_v[:] = 0
                        log("no sheet markers in view: stopped")
                    if time.time() - last_good > lost_s:
                        res.lost_sheet = True
                        self.back_out(start_enc, log)
                        break
                    continue
                last_good = time.time()
                J = self.kin.point_jacobian(est.robot, est.tool)
                age = (time.time() - est.t) + 0.05     # frame age plus one command delay
                tool = est.tool + J @ cmd_v * age      # where the tool is by the time this command lands
                e = target - tool
                dist = float(np.linalg.norm(e))
                res.trace.append((round(time.time() - t0, 3), round(dist, 2), round(cmd[0], 1), round(cmd[1], 1)))
                if dist < tol_mm:
                    if cmd != (0.0, 0.0):
                        self.bot.stop(); cmd = (0.0, 0.0); cmd_v[:] = 0
                    t_stop = time.time()
                    time.sleep(0.35)                   # let the camera post settle
                    a = self.vision.fresh_after(t_stop + 0.35); b = self.vision.fresh_after(a.t)
                    if a.ok and b.ok:
                        final = target - (a.tool + b.tool) / 2
                        res.final_error_mm = float(np.linalg.norm(final))
                        if res.final_error_mm < tol_mm:
                            res.converged = True
                            break
                        log("settled at %.2f mm, continuing" % res.final_error_mm)
                    est = b
                    continue
                u = np.linalg.solve(J, e)              # (forward mm, turn rad) still to go
                v, w = gain * u[0], gain * u[1]
                s = max(abs(v) / max_speed_mm_s, abs(w) / math.radians(max_turn_deg_s), 1.0)
                v, w = v / s, w / s
                l, r = self._wheel_rpm(v, w)
                big = max(abs(l), abs(r))
                if 0 < big < min_rpm:                  # crawl: the motors stall below a few rpm
                    l, r = l * min_rpm / big, r * min_rpm / big
                    v, w = v * min_rpm / big, w * min_rpm / big
                self.bot.set_speeds(l, r)
                cmd, cmd_v = (l, r), np.array([v, w])
                res.commands += 1
                if time.time() - last_log > 0.5:
                    log("  %.1f s: %.1f mm to go, wheels %+.1f / %+.1f rpm, markers %s" % (time.time() - t0, dist, l, r, est.markers))
                    last_log = time.time()
        finally:
            self.bot.stop()
        res.seconds = time.time() - t0
        if not res.converged:
            final = self.vision.fresh_after(time.time() + 0.35)
            if final.ok:
                res.final_error_mm = float(np.linalg.norm(target - final.tool))
        return res
