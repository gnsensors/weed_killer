"""
Camera pose from the printed calibration sheet (calibration/aruco_markers_60mm_letter.pdf).

    python sheet_pose.py step01_a.jpg step01_b.jpg [step01.json]

For each image: camera position over the sheet (mm, page coordinates: x right, y down the page),
height, tilt and heading. For a pair: how far the camera moved across the floor and how much it
turned, and, with the step's JSON, mm per encoder degree.

In-plane movement is measured against the markers' own size, so it barely depends on the lens
focal length; height does depend on it (F below).
"""
import json, math, sys
import cv2
import numpy as np

F = 2544.0                      # px, OV5647 nominal (54 deg) -- refine with a proper intrinsic calibration
D = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
DET = cv2.aruco.ArucoDetector(D, cv2.aruco.DetectorParameters())


def sheet_points(ids, corners):
    obj, img = [], []
    for i, c in zip(ids.ravel(), corners):
        if i > 5:
            continue
        r, col = divmod(int(i), 2)
        x, y = 30 + col * 90, 28 + r * 78           # marker top-left on the page, mm (from the generator)
        obj += [(x, y, 0), (x + 60, y, 0), (x + 60, y + 60, 0), (x, y + 60, 0)]
        img += list(c.reshape(4, 2))
    return np.float32(obj), np.float32(img)


def pose(path):
    im = cv2.imread(path)
    h, w = im.shape[:2]
    K = np.array([[F, 0, w / 2], [0, F, h / 2], [0, 0, 1]])
    corners, ids, _ = DET.detectMarkers(im)
    if ids is None or len(ids) < 2:
        raise SystemExit("%s: fewer than 2 markers visible" % path)
    obj, img = sheet_points(ids, corners)
    ok, rv, tv = cv2.solvePnP(obj, img, K, np.zeros(5))
    R = cv2.Rodrigues(rv)[0]
    cam = (-R.T @ tv).ravel()                       # camera centre in page coords
    x_cam_on_page = R.T @ np.array([1.0, 0, 0])     # image +x direction, projected onto the page
    heading = math.degrees(math.atan2(x_cam_on_page[1], x_cam_on_page[0]))
    tilt = math.degrees(math.acos(abs((R.T @ np.array([0, 0, 1.0]))[2])))
    err = np.linalg.norm(cv2.projectPoints(obj, rv, tv, K, np.zeros(5))[0].reshape(-1, 2) - img, axis=1).mean()
    return dict(file=path, markers=sorted(int(i) for i in ids.ravel()), x=cam[0], y=cam[1], height=-cam[2],
                heading=heading, tilt=tilt, fit_px=err)


def main():
    a = pose(sys.argv[1])
    b = pose(sys.argv[2])
    for p in (a, b):
        print("%-34s markers %s  camera at (%.1f, %.1f) mm, height %.0f mm, tilt %.1f deg, heading %.2f deg, fit %.2f px"
              % (p["file"].split("/")[-1], p["markers"], p["x"], p["y"], p["height"], p["tilt"], p["heading"], p["fit_px"]))
    dx, dy = b["x"] - a["x"], b["y"] - a["y"]
    dist = math.hypot(dx, dy)
    turn = (b["heading"] - a["heading"] + 180) % 360 - 180
    print("camera moved %.1f mm across the floor (dx %.1f, dy %.1f), turned %.2f deg" % (dist, dx, dy, turn))
    if len(sys.argv) > 3:
        st = json.load(open(sys.argv[3]))
        dl, dr = st["delta_deg"]
        avg = (abs(dl) + abs(dr)) / 2
        print("encoders %+d / %+d deg -> %.3f mm per encoder degree (wheel diameter %.1f mm if no slip)"
              % (dl, dr, dist / avg, dist / avg * 360 / math.pi))


if __name__ == "__main__":
    main()
