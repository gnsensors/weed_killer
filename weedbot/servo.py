"""
Look-and-move loop: put a point fixed to the robot (the tool, e.g. the pencil tip) over a floor target.

    with MBot2() as bot:
        result = PointServo(bot, Camera(), SheetLocator(bot.cal)).run(target_xy=(90, -244))

Each step: photo -> where is the tool over the floor -> error -> robot motion from the calibrated
model (forward + turn about the axle) -> wheel move -> photo again. The model's Jacobian is refined
from each real move (Broyden), but only from moves big enough to measure.
"""
from __future__ import annotations
import math
from dataclasses import dataclass, field
import numpy as np
from .kinematics import Motion
from .vision import Camera, SheetLocator


@dataclass
class ServoStep:
    look: int
    tool_xy: tuple
    error_mm: float
    move: str = ""


@dataclass
class ServoResult:
    target_xy: tuple
    converged: bool
    final_error_mm: float
    steps: list = field(default_factory=list)


class PointServo:
    def __init__(self, bot, camera: Camera, locator: SheetLocator, workdir: str = ".", on_look=None):
        self.bot, self.cam, self.loc, self.kin, self.cal = bot, camera, locator, bot.kin, bot.cal
        self.workdir = workdir
        self.last_view = None
        self.on_look = on_look              # callback(view, tool_xy, target_xy, look_number) for live displays
        self.stop_requested = False

    def look(self, n: int):
        view = self.loc.locate(self.cam.capture("%s/look_%02d.jpg" % (self.workdir, n)))
        tool = view.floor_point(self.cal.tool_px_for(view.image.shape[1]), self.cal.tool_height_mm)
        robot = self.kin.robot_pose(view.camera_xy, view.camera_heading)
        self.last_view = view
        return view, tool, robot

    MIN_WHEEL_DEG = 2.0      # the wheel loop treats anything within 1 deg as done; smaller requests don't happen

    def plan(self, robot, tool, target, gain, max_step_mm, max_turn_deg):
        """Motion that moves the tool toward the target, from the calibrated model (no learning: the
        model is accurate, and learning from tiny noisy moves caused the overshoots)."""
        J = self.kin.point_jacobian(robot, tool)
        u = gain * np.linalg.solve(J, target - tool)
        u[0] = float(np.clip(u[0], -max_step_mm, max_step_mm))
        u[1] = float(np.clip(u[1], -math.radians(max_turn_deg), math.radians(max_turn_deg)))
        wl, wr = self.kin.motion_to_wheels(Motion(u[0], u[1]))
        big = max(abs(wl), abs(wr))
        if 0 < big < self.MIN_WHEEL_DEG:                    # round tiny moves up to the smallest real one
            k = self.MIN_WHEEL_DEG / big
            u = u * k
        return Motion(float(u[0]), float(u[1]))

    def run(self, target_xy, tol_mm=1.5, gain=0.9, max_looks=12, max_step_mm=120.0, max_turn_deg=25.0, log=print):
        target = np.asarray(target_xy, float)
        self.stop_requested = False
        view, tool, robot = self.look(0)
        view.annotate("%s/servo_start.jpg" % self.workdir, target, tool, self.cal.tool_px_for(view.image.shape[1]), scale=1.0)
        if self.on_look:
            self.on_look(view, tool, target, 0)
        res = ServoResult(tuple(target), False, float("nan"))
        for n in range(1, max_looks + 1):
            e = target - tool
            step = ServoStep(n, tuple(np.round(tool, 2)), float(np.linalg.norm(e)))
            res.steps.append(step)
            log("look %2d: tool at (%.1f, %.1f) mm, error %.2f mm, markers %s" % (n, tool[0], tool[1], step.error_mm, view.markers))
            if step.error_mm < tol_mm:
                res.converged = True
                break
            if self.stop_requested:
                log("stopped on request")
                break
            mr = self.bot.move(self.plan(robot, tool, target, gain, max_step_mm, max_turn_deg))
            step.move = str(mr)
            log("         " + step.move)
            view, tool, robot = self.look(n)
            if self.on_look:
                self.on_look(view, tool, target, n)
        res.final_error_mm = res.steps[-1].error_mm
        view.annotate("%s/servo_final.jpg" % self.workdir, target, tool, self.cal.tool_px_for(view.image.shape[1]), scale=1.0)
        return res
