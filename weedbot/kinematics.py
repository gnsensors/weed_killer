"""
Pure geometry for a two-wheel (differential-drive) robot. No hardware, no OpenCV; unit-tested.

Floor frame: mm, right-handed (x right, y up seen from above), angles CCW-positive, radians inside.
"""
from __future__ import annotations
import math
from dataclasses import dataclass
import numpy as np
from .calibration import Calibration


@dataclass(frozen=True)
class Pose2D:
    x: float
    y: float
    heading: float                      # radians, CCW from +x

    @property
    def xy(self) -> np.ndarray:
        return np.array([self.x, self.y])

    @property
    def forward(self) -> np.ndarray:
        return np.array([math.cos(self.heading), math.sin(self.heading)])


@dataclass(frozen=True)
class Motion:
    forward_mm: float                   # along the robot's heading
    turn_rad: float                     # CCW-positive, about the axle centre

    @property
    def turn_deg(self) -> float:
        return math.degrees(self.turn_rad)


class DiffDrive:
    def __init__(self, cal: Calibration):
        self.cal = cal

    # ---- wheels <-> motion
    def wheels_to_motion(self, left_deg: float, right_deg: float) -> Motion:
        l, r = left_deg * self.cal.mm_per_wheel_deg, right_deg * self.cal.mm_per_wheel_deg
        return Motion((l + r) / 2, (r - l) / self.cal.track_mm)

    def motion_to_wheels(self, m: Motion) -> tuple[float, float]:
        half = m.turn_rad * self.cal.track_mm / 2
        k = self.cal.mm_per_wheel_deg
        return (m.forward_mm - half) / k, (m.forward_mm + half) / k

    # ---- camera pose -> robot pose
    def robot_pose(self, camera_xy: np.ndarray, camera_heading: float) -> Pose2D:
        """Axle-centre pose from the camera's floor position and heading (floor frame)."""
        h = camera_heading + math.radians(self.cal.camera_yaw_offset_deg)
        fwd = np.array([math.cos(h), math.sin(h)])
        axle = np.asarray(camera_xy) + self.cal.camera_to_axle_mm * fwd
        return Pose2D(float(axle[0]), float(axle[1]), h)

    # ---- a point fixed to the robot (e.g. the pencil tip)
    @staticmethod
    def point_jacobian(robot: Pose2D, point_xy: np.ndarray) -> np.ndarray:
        """d(point)/d(forward_mm, turn_rad): columns are 'drive forward' and 'turn about the axle'."""
        r = np.asarray(point_xy) - robot.xy
        f = robot.forward
        return np.array([[f[0], -r[1]], [f[1], r[0]]])

    @staticmethod
    def apply(robot: Pose2D, m: Motion) -> Pose2D:
        """Pose after a small motion (straight then turn, adequate for small steps)."""
        p = robot.xy + m.forward_mm * robot.forward
        return Pose2D(float(p[0]), float(p[1]), robot.heading + m.turn_rad)
