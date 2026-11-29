"""
Steer the mBot2 so the pencil tip on its back sits over a chosen point of the printed ArUco sheet.
Runs on the Pi (needs the robot on USB and the sheet in the camera's view).

    python pencil_servo.py --target 90 244 --tip-px 750 1475 --tip-height 0

Loop: photo -> camera pose from the sheet -> point on the paper below the pencil tip -> error to the
target -> wheel moves (forward/back + turn about the axle) -> repeat until within tolerance.
The model below comes from the camera-checked drive calibration; each move refines it (Broyden).
"""
import argparse, json, math, subprocess, time
import cv2
import numpy as np
from cpi import CPi

F = 2544.0              # px, nominal OV5647 focal length (in-plane results barely depend on it)
K_MM = 0.5416           # mm of travel per encoder degree
TRACK = 111.0           # mm between wheel contact points
CAM_AXLE = 190.7        # mm from the camera to the axle centre
FWD_OFF = 97.26         # robot forward direction = camera heading + this (deg, page coordinates)
DET = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), cv2.aruco.DetectorParameters())


def sheet_obj(i):
    r, col = divmod(int(i), 2)
    x, y = 30 + col * 90, 28 + r * 78
    return [(x, y, 0), (x + 60, y, 0), (x + 60, y + 60, 0), (x, y + 60, 0)]


class Look:
    def __init__(self, path, tip_px, tip_h):
        subprocess.run(["rpicam-still", "-n", "-t", "800", "--width", "2592", "--height", "1944", "-o", path],
                       check=True, capture_output=True)
        self.img = cv2.imread(path)
        h, w = self.img.shape[:2]
        self.K = np.array([[F, 0, w / 2], [0, F, h / 2], [0, 0, 1]])
        corners, ids, _ = DET.detectMarkers(self.img)
        ids = [] if ids is None else ids.ravel()
        obj, imp = [], []
        for i, c in zip(ids, corners):
            if i <= 5:
                obj += sheet_obj(i); imp += list(c.reshape(4, 2))
        self.markers = len(obj) // 4
        if self.markers < 2:
            raise RuntimeError("only %d sheet markers visible" % self.markers)
        _, self.rv, self.tv = cv2.solvePnP(np.float32(obj), np.float32(imp), self.K, np.zeros(5))
        R = cv2.Rodrigues(self.rv)[0]
        self.cam = (-R.T @ self.tv).ravel()
        xa = R.T @ np.array([1.0, 0, 0])
        self.heading = math.atan2(xa[1], xa[0])
        ray = R.T @ np.linalg.inv(self.K) @ np.array([tip_px[0], tip_px[1], 1.0])
        s = (-tip_h - self.cam[2]) / ray[2]                  # tip is tip_h above the paper
        self.tip = (self.cam + s * ray)[:2]                  # the point on the paper directly below it
        self.tip_px = tip_px

    def jacobian(self):
        """d(tip on paper)/d(forward mm, turn rad), from the calibrated geometry."""
        fa = self.heading + math.radians(FWD_OFF)
        f = np.array([math.cos(fa), math.sin(fa)])
        axle = self.cam[:2] + CAM_AXLE * f
        r = self.tip - axle
        return np.array([[f[0], -r[1]], [f[1], r[0]]])

    def save_annotated(self, path, target):
        im = self.img.copy()
        proj = lambda p: tuple(int(v) for v in cv2.projectPoints(np.float32([[p[0], p[1], 0]]), self.rv, self.tv, self.K, np.zeros(5))[0].ravel())
        t = proj(target); g = proj(self.tip)
        cv2.circle(im, t, 22, (0, 0, 255), 4); cv2.line(im, (t[0] - 40, t[1]), (t[0] + 40, t[1]), (0, 0, 255), 3); cv2.line(im, (t[0], t[1] - 40), (t[0], t[1] + 40), (0, 0, 255), 3)
        cv2.circle(im, g, 12, (255, 120, 0), -1)
        cv2.circle(im, tuple(int(v) for v in self.tip_px), 16, (0, 220, 0), 3)
        cv2.imwrite(path, cv2.resize(im, (1296, 972)))


def angles(c):
    r = c.eval("str((mbot2.EM_get_angle(1), mbot2.EM_get_angle(2)))")
    return np.array(eval(r), float)


def execute(c, s_mm, dth):
    """Move forward s_mm and turn dth (rad, page sense) with both wheels at once. Returns what the encoders say happened."""
    w = dth * TRACK / 2
    d = np.array([(s_mm + w) / K_MM, (-s_mm + w) / K_MM])     # EM1, EM2 encoder degrees
    big = np.abs(d).max()
    if big < 1.0:
        return 0.0, 0.0
    rpm = 12.0 if big > 25 else 5.0
    t = big / (rpm * 6.0)
    a0 = angles(c)
    c.eval("mbot2.drive_speed(%.2f, %.2f)" % tuple(d / (t * 6.0)))
    time.sleep(t)
    c.eval("mbot2.EM_stop('all')"); time.sleep(0.35)
    dd = angles(c) - a0
    return K_MM * (dd[0] - dd[1]) / 2, (K_MM * (dd[0] + dd[1]) / 2) * 2 / TRACK


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", nargs=2, type=float, required=True, help="page mm")
    ap.add_argument("--tip-px", nargs=2, type=float, required=True)
    ap.add_argument("--tip-height", type=float, default=0.0, help="mm above the paper")
    ap.add_argument("--tol", type=float, default=1.5)
    ap.add_argument("--gain", type=float, default=0.8)
    ap.add_argument("--max-iter", type=int, default=12)
    ap.add_argument("--out", default="servo")
    a = ap.parse_args()
    target = np.array(a.target)
    log = []
    c = CPi()
    try:
        L = Look(a.out + "_00.jpg", a.tip_px, a.tip_height)
        L.save_annotated(a.out + "_start.jpg", target)
        J = L.jacobian()
        for it in range(1, a.max_iter + 1):
            e = target - L.tip
            log.append(dict(iter=it, tip=L.tip.round(2).tolist(), error_mm=round(float(np.linalg.norm(e)), 2), markers=L.markers))
            print("look %2d: tip over (%.1f, %.1f) mm, error %.2f mm, %d markers" % (it, L.tip[0], L.tip[1], np.linalg.norm(e), L.markers), flush=True)
            if np.linalg.norm(e) < a.tol:
                break
            u = a.gain * np.linalg.solve(J, e)
            u[0] = float(np.clip(u[0], -40, 40)); u[1] = float(np.clip(u[1], -math.radians(8), math.radians(8)))
            s_done, th_done = execute(c, u[0], u[1])
            print("        move: forward %+.1f mm, turn %+.2f deg (asked %+.1f mm, %+.2f deg)" % (s_done, math.degrees(th_done), u[0], math.degrees(u[1])), flush=True)
            Ln = Look(a.out + "_%02d.jpg" % it, a.tip_px, a.tip_height)
            du = np.array([s_done, th_done])
            if du @ du > 1e-6:                                   # Broyden: learn what the move really did
                J += np.outer((Ln.tip - L.tip) - J @ du, du) / (du @ du)
            L = Ln
        L.save_annotated(a.out + "_final.jpg", target)
    finally:
        c.eval("mbot2.EM_stop('all')"); c.close()
        json.dump(log, open(a.out + "_log.json", "w"))
    print("final error %.2f mm after %d looks" % (log[-1]["error_mm"], len(log)), flush=True)


if __name__ == "__main__":
    main()
