"""Unit tests for weedbot.kinematics (no hardware). Run: python -m pytest tests/ or python tests/test_kinematics.py"""
import math, sys, pathlib
import numpy as np
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from weedbot.calibration import Calibration
from weedbot.kinematics import DiffDrive, Motion, Pose2D

cal = Calibration(mm_per_wheel_deg=0.5, track_mm=100.0, camera_to_axle_mm=200.0, camera_yaw_offset_deg=-90.0)
k = DiffDrive(cal)

def test_straight():
    m = k.wheels_to_motion(100, 100)
    assert math.isclose(m.forward_mm, 50) and math.isclose(m.turn_rad, 0)

def test_spin_ccw_when_right_wheel_forward():
    m = k.wheels_to_motion(-100, 100)
    assert math.isclose(m.forward_mm, 0) and m.turn_rad > 0
    assert math.isclose(m.turn_rad, 100 * 0.5 * 2 / 100)

def test_round_trip():
    for m in (Motion(37.0, 0.2), Motion(-12.0, -0.4), Motion(0, 1.0)):
        back = k.wheels_to_motion(*k.motion_to_wheels(m))
        assert math.isclose(back.forward_mm, m.forward_mm, abs_tol=1e-9) and math.isclose(back.turn_rad, m.turn_rad, abs_tol=1e-12)

def test_robot_pose_from_camera():
    # camera image +x points along floor +x; robot forward is 90 deg clockwise of that (offset -90) -> facing -y
    p = k.robot_pose(np.array([0.0, 0.0]), 0.0)
    assert math.isclose(p.heading, -math.pi / 2)
    assert np.allclose(p.xy, [0, -200])

def test_point_jacobian_matches_finite_difference():
    robot = Pose2D(10.0, 20.0, 0.7)
    point = np.array([-120.0, 45.0])          # a point fixed to the robot
    J = k.point_jacobian(robot, point)
    rel = point - robot.xy
    def moved(fwd, turn):
        r2 = k.apply(robot, Motion(fwd, turn))
        c, s = math.cos(turn), math.sin(turn)
        return r2.xy + np.array([c * rel[0] - s * rel[1], s * rel[0] + c * rel[1]])
    h = 1e-6
    num = np.column_stack([(moved(h, 0) - point) / h, (moved(0, h) - point) / h])
    assert np.allclose(J, num, atol=1e-4)

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
