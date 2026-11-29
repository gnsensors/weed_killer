"""
Camera capture and floor localisation from the printed ArUco sheet (calibration/aruco_markers_60mm_letter.pdf).

    cam = Camera()                       # rpicam-still on the Pi
    loc = SheetLocator(cal)
    view = loc.locate(cam.capture("look.jpg"))
    view.camera_xy, view.camera_heading  # floor frame (mm, CCW radians)
    view.floor_point(cal.tool_px_for(w), cal.tool_height_mm)   # floor point below an image pixel at a given height
    view.pixel_of(floor_xy)              # where a floor point appears in the image

Floor frame = sheet page coordinates with y flipped (x right, y up, origin at the page's top-left corner).
"""
from __future__ import annotations
import math
import subprocess
import time
from dataclasses import dataclass
import cv2
import numpy as np
from .calibration import Calibration

DICT = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
MARKER_MM = 60.0


def sheet_marker_corners(marker_id: int) -> list[tuple[float, float]]:
    """Page coordinates (mm, y down) of a sheet marker's corners in ArUco order (TL, TR, BR, BL)."""
    r, c = divmod(int(marker_id), 2)
    x, y = 30 + c * 90, 28 + r * 78
    return [(x, y), (x + MARKER_MM, y), (x + MARKER_MM, y + MARKER_MM), (x, y + MARKER_MM)]


def page_to_floor(p) -> np.ndarray:
    return np.array([p[0], -p[1]], float)


def floor_to_page(p) -> np.ndarray:
    return np.array([p[0], -p[1]], float)


class Camera:
    """Keeps the camera running (Picamera2) so a photo takes about 0.12 s instead of 1.7 s with rpicam-still.
    1296x972 is the sensor's full-view binned mode; marker positions agree with 5 MP to 0.1 mm."""

    def __init__(self, size=(1296, 972), settle_s=0.3):
        self.size, self.settle_s = size, settle_s
        self.cam = None
        try:
            from picamera2 import Picamera2
            self.cam = Picamera2()
            self.cam.configure(self.cam.create_still_configuration(main={"size": size, "format": "RGB888"}))
            self.cam.start()
            time.sleep(1.0)                                  # let exposure and white balance settle once
        except Exception as e:                               # no picamera2 (e.g. off the Pi): use rpicam-still
            self.cam = None
            self.fallback_reason = str(e)

    def capture(self, path: str | None = None, settle: bool = True) -> np.ndarray:
        if self.cam is not None:
            if settle:
                time.sleep(self.settle_s)                    # let the camera post stop swaying after a move
            self.cam.capture_array()                         # drop a frame that may predate the move
            img = self.cam.capture_array()                   # "RGB888" is BGR byte order, as OpenCV expects
            if path:
                cv2.imwrite(path, img)
            return img
        path = path or "/tmp/weedbot_capture.jpg"
        subprocess.run(["rpicam-still", "-n", "-t", "800", "--width", str(self.size[0]),
                        "--height", str(self.size[1]), "-o", path], check=True, capture_output=True)
        img = cv2.imread(path)
        if img is None:
            raise RuntimeError("camera capture failed: " + path)
        return img

    def close(self):
        if self.cam is not None:
            self.cam.stop(); self.cam.close(); self.cam = None


@dataclass
class View:
    image: np.ndarray
    markers: list
    rvec: np.ndarray
    tvec: np.ndarray
    K: np.ndarray
    fit_px: float

    @property
    def _R(self):
        return cv2.Rodrigues(self.rvec)[0]

    @property
    def _cam_page(self) -> np.ndarray:
        return (-self._R.T @ self.tvec).ravel()

    @property
    def camera_xy(self) -> np.ndarray:
        return page_to_floor(self._cam_page[:2])

    @property
    def camera_height_mm(self) -> float:
        return float(-self._cam_page[2])

    @property
    def camera_heading(self) -> float:
        """Direction of the image's +x axis on the floor (floor frame, CCW radians)."""
        xa = self._R.T @ np.array([1.0, 0, 0])
        return math.atan2(-xa[1], xa[0])

    @property
    def tilt_deg(self) -> float:
        return math.degrees(math.acos(abs((self._R.T @ np.array([0, 0, 1.0]))[2])))

    def floor_point(self, pixel, height_mm: float = 0.0) -> np.ndarray:
        """Floor point directly below the object seen at `pixel`, if that object is `height_mm` above the floor."""
        ray = self._R.T @ np.linalg.inv(self.K) @ np.array([pixel[0], pixel[1], 1.0])
        cam = self._cam_page
        s = (-height_mm - cam[2]) / ray[2]
        return page_to_floor((cam + s * ray)[:2])

    def pixel_of(self, floor_xy) -> tuple[int, int]:
        p = floor_to_page(floor_xy)
        uv = cv2.projectPoints(np.float32([[p[0], p[1], 0]]), self.rvec, self.tvec, self.K, np.zeros(5))[0].ravel()
        return int(round(uv[0])), int(round(uv[1]))

    def annotate(self, path: str, target_xy=None, tool_xy=None, tool_px=None, scale=0.5) -> None:
        im = self.image.copy()
        if target_xy is not None:
            t = self.pixel_of(target_xy)
            cv2.circle(im, t, 22, (0, 0, 255), 4)
            cv2.line(im, (t[0] - 40, t[1]), (t[0] + 40, t[1]), (0, 0, 255), 3)
            cv2.line(im, (t[0], t[1] - 40), (t[0], t[1] + 40), (0, 0, 255), 3)
        if tool_xy is not None:
            cv2.circle(im, self.pixel_of(tool_xy), 12, (255, 120, 0), -1)
        if tool_px is not None:
            cv2.circle(im, (int(tool_px[0]), int(tool_px[1])), 16, (0, 220, 0), 3)
        cv2.imwrite(path, cv2.resize(im, None, fx=scale, fy=scale))


class SheetLocator:
    def __init__(self, cal: Calibration):
        self.cal = cal
        self.det = cv2.aruco.ArucoDetector(DICT, cv2.aruco.DetectorParameters())

    def locate(self, image: np.ndarray, min_markers: int = 1) -> View:
        h, w = image.shape[:2]
        f = self.cal.focal_px * w / self.cal.image_size[0]
        K = np.array([[f, 0, w / 2], [0, f, h / 2], [0, 0, 1]])
        corners, ids, _ = self.det.detectMarkers(image)
        obj, img, seen = [], [], []
        for i, c in zip([] if ids is None else ids.ravel(), corners):
            if 0 <= i <= 5:
                obj += [(x, y, 0.0) for x, y in sheet_marker_corners(i)]
                img += list(c.reshape(4, 2)); seen.append(int(i))
        if len(seen) < min_markers:
            raise LookupError("only %d sheet markers visible (%s)" % (len(seen), seen))
        obj, img = np.float32(obj), np.float32(img)
        # one marker: IPPE (general planar; IPPE_SQUARE assumes a y-up corner order and returns a mirror image here)
        flags = cv2.SOLVEPNP_IPPE if len(seen) == 1 else cv2.SOLVEPNP_ITERATIVE
        _, rv, tv = cv2.solvePnP(obj, img, K, np.zeros(5), flags=flags)
        err = np.linalg.norm(cv2.projectPoints(obj, rv, tv, K, np.zeros(5))[0].reshape(-1, 2) - img, axis=1).mean()
        return View(image, sorted(seen), rv, tv, K, float(err))
