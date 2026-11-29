"""
Closed-loop visual servoing for the 2-joint SCARA weed poker -- with a simulated arm and camera.

Loop:  look -> find the tool (ArUco marker on the stab head) -> compare its DROP POINT with the
       target (both in tray millimetres) -> move the joints a fraction of the way -> look again.

Everything that touches hardware sits behind two small interfaces so the same loop runs on the Pi:
    Camera.capture() -> BGR image                  (SimCamera now; Picamera2 later)
    Arm.read_q() / Arm.move_to(q_deg)              (SimArm now; Feetech STS3215 bus later)

The detection (cv2.aruco, colour blob), pose (solvePnP) and controller (Jacobian + Broyden update)
are the real code, not simulated.

Run:  python visual_servo_sim.py            (20 random targets, prints results, saves frames to ./frames)
"""
from __future__ import annotations
import argparse, math, pathlib
import numpy as np
import cv2

rng = np.random.default_rng(1)
ARUCO = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)

# --------------------------------------------------------------------------- shared geometry (mm, deg)
TRAY = (300.0, 200.0)                 # x from -150..150, y from 0..200
BASE = np.array([0.0, -70.0])         # shoulder axis in tray coordinates
L1, L2 = 160.0, 160.0                 # nominal link lengths (what the software believes)
MARKER_BACK = 30.0                    # tool marker sits 30 mm behind the drop axis, on link 2
MARKER_Z = 160.0                      # height of the tool marker above the soil
TOOL_MARKER = dict(id=10, size=25.0)
TRAY_MARKERS = {0: (-170.0, -25.0), 1: (170.0, -25.0), 2: (170.0, 225.0), 3: (-170.0, 225.0)}  # ids -> centre
TRAY_MARKER_SIZE = 30.0


def fk(q_deg, l1=L1, l2=L2, base=BASE):
    """Joint angles -> (elbow, drop point, link-2 heading) in tray mm."""
    a1, a2 = np.radians(q_deg[0]), np.radians(q_deg[0] + q_deg[1])
    elbow = base + l1 * np.array([math.cos(a1), math.sin(a1)])
    tip = elbow + l2 * np.array([math.cos(a2), math.sin(a2)])
    return elbow, tip, a2


def ik(p, l1=L1, l2=L2, base=BASE):
    """Tray point -> joint angles (elbow-left branch). None if out of reach."""
    d = np.asarray(p) - base
    c = (d @ d - l1 * l1 - l2 * l2) / (2 * l1 * l2)
    if abs(c) > 1:
        return None
    q2 = math.acos(c)
    q1 = math.atan2(d[1], d[0]) - math.atan2(l2 * math.sin(q2), l1 + l2 * math.cos(q2))
    return np.degrees([q1, q2])


# --------------------------------------------------------------------------- simulated hardware
class SimArm:
    """STS3215-like joints: 4096-tick resolution, backlash, zero offsets; true links differ from nominal."""
    def __init__(self, backlash_deg=0.6, zero_err_deg=3.0, link_err_mm=2.0, noise_deg=0.05):
        self.true_l1 = L1 + rng.uniform(-link_err_mm, link_err_mm)
        self.true_l2 = L2 + rng.uniform(-link_err_mm, link_err_mm)
        self.zero = rng.uniform(-zero_err_deg, zero_err_deg, 2)
        self.backlash, self.noise = backlash_deg, noise_deg
        self.cmd = np.array([90.0, 0.0]); self.last_dir = np.zeros(2)
        self.q_true = self.cmd.copy()

    def move_to(self, q_deg):
        q = np.round(np.asarray(q_deg, float) / (360 / 4096)) * (360 / 4096)    # encoder ticks
        direction = np.sign(q - self.cmd)
        self.last_dir = np.where(direction != 0, direction, self.last_dir)
        self.cmd = q
        self.q_true = q + self.zero - self.last_dir * self.backlash / 2 + rng.normal(0, self.noise, 2)

    def read_q(self):
        return self.cmd.copy()                     # the servo reports what it thinks it did

    def true_drop_point(self):
        return fk(self.q_true, self.true_l1, self.true_l2)[1]


class SimCamera:
    """Pinhole camera looking down at the tray, with slight tilt and lens distortion.
    Renders the floor, tray, tray markers, a yellow target and the tool marker on link 2."""
    W, H = 1296, 972

    def __init__(self, arm: SimArm, height=600.0, hfov_deg=54.0, tilt_deg=(1.5, -1.0, 0.8)):
        self.arm = arm
        f = (self.W / 2) / math.tan(math.radians(hfov_deg / 2))
        self.K = np.array([[f, 0, self.W / 2], [0, f, self.H / 2], [0, 0, 1]], float)
        self.dist = np.array([-0.08, 0.02, 0, 0, 0], float)
        # camera above tray centre, looking down (camera z = world -z), small tilts
        R_down = np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1]], float)
        rx, ry, rz = np.radians(tilt_deg)
        Rt = cv2.Rodrigues(np.array([rx, ry, rz]))[0]
        self.R = Rt @ R_down                                     # world -> camera rotation
        cam_pos = np.array([0.0, 100.0, height])
        self.t = -self.R @ cam_pos
        self.rvec = cv2.Rodrigues(self.R)[0]
        self.targets: list[np.ndarray] = []
        self.marker_tex = {i: cv2.aruco.generateImageMarker(ARUCO, i, 200, borderBits=1) for i in list(TRAY_MARKERS) + [TOOL_MARKER["id"]]}

    def project(self, pts_w):
        p, _ = cv2.projectPoints(np.asarray(pts_w, float).reshape(-1, 3), self.rvec, self.t, self.K, self.dist)
        return p.reshape(-1, 2)

    def _paste_marker(self, img, mid, corners_w):
        tex = self.marker_tex[mid]; s = tex.shape[0]
        quiet = cv2.copyMakeBorder(tex, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255)   # white margin
        src = np.float32([[0, 0], [s + 60, 0], [s + 60, s + 60], [0, s + 60]])
        c = np.asarray(corners_w); ctr = c.mean(0); grow = (s + 60) / s
        dst = np.float32(self.project(ctr + (c - ctr) * grow))
        Hm = cv2.getPerspectiveTransform(src, dst)
        warped = cv2.warpPerspective(cv2.cvtColor(quiet, cv2.COLOR_GRAY2BGR), Hm, (self.W, self.H), borderValue=(0, 0, 0))
        mask = cv2.warpPerspective(np.full((s + 60, s + 60), 255, np.uint8), Hm, (self.W, self.H))
        img[mask > 0] = warped[mask > 0]

    @staticmethod
    def square(cx, cy, z, size, heading=0.0):
        h = size / 2; ca, sa = math.cos(heading), math.sin(heading)
        pts = [(-h, h), (h, h), (h, -h), (-h, -h)]       # TL, TR, BR, BL seen from above (+y up)
        return [(cx + ca * x - sa * y, cy + sa * x + ca * y, z) for x, y in pts]

    def capture(self):
        img = np.full((self.H, self.W, 3), (118, 124, 128), np.uint8)
        img = cv2.add(img, rng.integers(0, 12, img.shape, dtype=np.uint8))
        tray = self.project([(-150, 0, 0), (150, 0, 0), (150, 200, 0), (-150, 200, 0)])
        cv2.fillPoly(img, [tray.astype(np.int32)], (52, 74, 96))           # soil
        for t in self.targets:                                              # yellow "weeds"
            c = self.project([(t[0], t[1], 0)])[0]; r = self.project([(t[0] + 5, t[1], 0)])[0]
            cv2.circle(img, tuple(np.int32(c)), max(3, int(np.linalg.norm(r - c))), (40, 220, 240), -1, cv2.LINE_AA)
        for mid, (x, y) in TRAY_MARKERS.items():
            self._paste_marker(img, mid, self.square(x, y, 0, TRAY_MARKER_SIZE))
        # the arm (drawn for realism) and the tool marker on top of link 2
        el, tip, head = fk(self.arm.q_true, self.arm.true_l1, self.arm.true_l2)
        pts = self.project([(*BASE, MARKER_Z), (*el, MARKER_Z), (*tip, MARKER_Z)]).astype(np.int32)
        cv2.polylines(img, [pts], False, (200, 200, 205), 26, cv2.LINE_AA)
        m = tip - MARKER_BACK * np.array([math.cos(head), math.sin(head)])
        self._paste_marker(img, TOOL_MARKER["id"], self.square(m[0], m[1], MARKER_Z, TOOL_MARKER["size"], head))
        return img


# --------------------------------------------------------------------------- vision (real code)
class Vision:
    def __init__(self, K, dist):
        self.K, self.dist = K, dist
        self.det = cv2.aruco.ArucoDetector(ARUCO, cv2.aruco.DetectorParameters())
        self.R_cw = self.t_cw = None             # tray -> camera pose, from the tray markers

    def _markers(self, img):
        corners, ids, _ = self.det.detectMarkers(img)
        return {} if ids is None else {int(i): c.reshape(4, 2) for i, c in zip(ids.ravel(), corners)}

    def locate_tray(self, img):
        found = self._markers(img)
        obj, imgp = [], []
        for mid, (x, y) in TRAY_MARKERS.items():
            if mid in found:
                obj += SimCamera.square(x, y, 0, TRAY_MARKER_SIZE); imgp += list(found[mid])
        if len(obj) < 8:
            raise RuntimeError(f"need >= 2 tray markers, saw {sorted(found)}")
        ok, rvec, tvec = cv2.solvePnP(np.float32(obj), np.float32(imgp), self.K, self.dist, flags=cv2.SOLVEPNP_ITERATIVE)
        self.R_cw, self.t_cw = cv2.Rodrigues(rvec)[0], tvec.reshape(3)
        return len(obj) // 4

    def pixel_to_tray(self, uv, z=0.0):
        """Undistort a pixel and intersect its ray with the plane at height z (tray coordinates)."""
        n = cv2.undistortPoints(np.float32([[uv]]), self.K, self.dist).reshape(2)
        ray_c = np.array([n[0], n[1], 1.0])
        R_wc = self.R_cw.T; origin = -R_wc @ self.t_cw; ray = R_wc @ ray_c
        s = (z - origin[2]) / ray[2]
        return (origin + s * ray)[:2]

    def find_targets(self, img):
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, (20, 120, 150), (35, 255, 255))
        n, _, stats, cents = cv2.connectedComponentsWithStats(mask)
        return [self.pixel_to_tray(cents[i]) for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] > 15]

    def drop_point(self, img):
        """Tool marker -> 3D pose (solvePnP) -> drop point on the soil, in tray mm. None if not seen."""
        found = self._markers(img)
        if TOOL_MARKER["id"] not in found:
            return None
        h = TOOL_MARKER["size"] / 2
        obj = np.float32([(-h, h, 0), (h, h, 0), (h, -h, 0), (-h, -h, 0)])
        ok, rvec, tvec = cv2.solvePnP(obj, np.float32(found[TOOL_MARKER["id"]]), self.K, self.dist, flags=cv2.SOLVEPNP_IPPE_SQUARE)
        R_mc = cv2.Rodrigues(rvec)[0]
        R_wc = self.R_cw.T
        centre_w = R_wc @ (tvec.reshape(3) - self.t_cw)
        x_axis_w = R_wc @ R_mc[:, 0]                       # marker +x = along link 2 toward the tip
        heading = math.atan2(x_axis_w[1], x_axis_w[0])
        return centre_w[:2] + MARKER_BACK * np.array([math.cos(heading), math.sin(heading)])


# --------------------------------------------------------------------------- controller (real code)
def nominal_jacobian(q_deg):
    """d(drop point)/d(q) in mm per degree, from the nominal model (only a starting guess)."""
    J = np.zeros((2, 2)); e = 0.05
    for i in range(2):
        dq = np.zeros(2); dq[i] = e
        J[:, i] = (fk(q_deg + dq)[1] - fk(q_deg - dq)[1]) / (2 * e)
    return J


def look(cam, vision, frames=3):
    """Average the drop point over a few frames (cuts detection noise). None if never seen."""
    pts = [p for p in (vision.drop_point(cam.capture()) for _ in range(frames)) if p is not None]
    return np.mean(pts, axis=0) if pts else None


def servo_to(target, arm, cam, vision, tol_mm=1.0, gain=0.7, max_step_deg=5.0, max_iter=12, log=None):
    q = ik(target)
    if q is None:
        return dict(ok=False, reason="out of reach")
    arm.move_to(q)                                          # coarse, open-loop move
    p = look(cam, vision)
    open_loop_err = None if p is None else float(np.linalg.norm(target - p))
    J = nominal_jacobian(arm.read_q())
    for it in range(1, max_iter + 1):
        if p is None:
            return dict(ok=False, reason="tool marker not visible", iters=it, open_loop_err=open_loop_err)
        e = target - p
        if log is not None:
            log.append((it, float(np.linalg.norm(e))))
        if np.linalg.norm(e) < tol_mm:
            return dict(ok=True, iters=it - 1, open_loop_err=open_loop_err, err=float(np.linalg.norm(e)), q=arm.read_q())
        dq = gain * np.linalg.pinv(J) @ e
        dq *= min(1.0, max_step_deg / max(np.abs(dq).max(), 1e-9))
        q0 = arm.read_q(); arm.move_to(q0 + dq); dq_real = arm.read_q() - q0
        p_new = look(cam, vision)
        if p_new is not None and np.linalg.norm(dq_real) > 1e-6:   # Broyden: learn what the move really did
            dp = p_new - p
            J += np.outer(dp - J @ dq_real, dq_real) / (dq_real @ dq_real)
        p = p_new
    return dict(ok=False, reason="did not converge", iters=max_iter, open_loop_err=open_loop_err,
                err=None if p is None else float(np.linalg.norm(target - p)))


# --------------------------------------------------------------------------- demo
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=20)
    ap.add_argument("--save", default="frames")
    a = ap.parse_args()
    arm = SimArm(); cam = SimCamera(arm); vis = Vision(cam.K, cam.dist)   # K/dist = "already calibrated"
    out = pathlib.Path(__file__).resolve().parent / a.save; out.mkdir(exist_ok=True)

    arm.move_to([200.0, -120.0])                         # park the arm out of the way (it would hide weeds)
    cam.targets = [np.array([rng.uniform(-135, 135), rng.uniform(15, 185)]) for _ in range(a.trials)]
    frame = cam.capture()
    print(f"tray markers used: {vis.locate_tray(frame)}  |  true arm errors: links {arm.true_l1-L1:+.1f}/{arm.true_l2-L2:+.1f} mm, "
          f"zero offsets {arm.zero[0]:+.1f}/{arm.zero[1]:+.1f} deg, backlash {arm.backlash} deg")
    seen = vis.find_targets(frame)
    print(f"targets detected from the overhead view: {len(seen)} of {len(cam.targets)}")
    cv2.imwrite(str(out / "overview.png"), frame)

    rows = []
    for k, tgt in enumerate(sorted(seen, key=lambda p: (p[1], p[0]))):
        log = []
        r = servo_to(tgt, arm, cam, vis, log=log)
        truth = float(np.linalg.norm(arm.true_drop_point() - tgt))
        true_target = min(cam.targets, key=lambda t: np.linalg.norm(t - tgt))
        rows.append((k, tgt, r, truth, float(np.linalg.norm(arm.true_drop_point() - true_target))))
        if k < 3:
            cv2.imwrite(str(out / f"target{k}_final.png"), cam.capture())
    print("\n  #   target (mm)        open-loop err   iters   vision err   TRUE err to weed")
    for k, tgt, r, truth, true_err in rows:
        ol = f"{r.get('open_loop_err', float('nan')):6.1f} mm"
        if r["ok"]:
            print(f"{k:3d}  ({tgt[0]:6.1f},{tgt[1]:6.1f})   {ol}      {r['iters']:3d}     {r['err']:5.2f} mm    {true_err:5.2f} mm")
        else:
            print(f"{k:3d}  ({tgt[0]:6.1f},{tgt[1]:6.1f})   {ol}      FAILED: {r['reason']}")
    ok = [x for x in rows if x[2]["ok"]]
    if ok:
        te = np.array([x[4] for x in ok]); ol = np.array([x[2]["open_loop_err"] for x in ok])
        it = np.array([x[2]["iters"] for x in ok])
        print(f"\nconverged {len(ok)}/{len(rows)} | open-loop error mean {ol.mean():.1f} mm (max {ol.max():.1f}) | "
              f"closed-loop TRUE error mean {te.mean():.2f} mm (max {te.max():.2f}) | iterations mean {it.mean():.1f} (max {it.max()})")


if __name__ == "__main__":
    main()
