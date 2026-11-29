"""
Command line for the test robot (run on the Pi, from the project folder):

    python -m weedbot status                 battery and wheel encoders
    python -m weedbot wheels 20 20           turn left/right wheels by degrees (forward-positive)
    python -m weedbot drive 50               drive forward 50 mm (negative = back)
    python -m weedbot rotate 15              turn 15 deg counter-clockwise (seen from above)
    python -m weedbot look                   photo + camera/robot/tool position over the sheet
    python -m weedbot servo X Y              put the tool over page point (X, Y) mm (as printed: y down the page)
"""
import argparse, math, os
from .calibration import Calibration
from .vision import Camera, SheetLocator, page_to_floor


def main():
    ap = argparse.ArgumentParser(prog="weedbot")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("wheels"); p.add_argument("left", type=float); p.add_argument("right", type=float)
    p = sub.add_parser("drive"); p.add_argument("mm", type=float)
    p = sub.add_parser("rotate"); p.add_argument("deg", type=float)
    sub.add_parser("look")
    p = sub.add_parser("servo"); p.add_argument("x", type=float); p.add_argument("y", type=float)
    p.add_argument("--tol", type=float, default=1.0)
    ap.add_argument("--workdir", default="runs")
    a = ap.parse_args()
    os.makedirs(a.workdir, exist_ok=True)
    cal = Calibration.load()

    if a.cmd == "look":                                   # no robot connection needed
        view = SheetLocator(cal).locate(Camera().capture(os.path.join(a.workdir, "look.jpg")))
        from .kinematics import DiffDrive
        robot = DiffDrive(cal).robot_pose(view.camera_xy, view.camera_heading)
        tpx = cal.tool_px_for(view.image.shape[1])
        tool = view.floor_point(tpx, cal.tool_height_mm)
        print("markers %s, fit %.2f px" % (view.markers, view.fit_px))
        print("camera at (%.1f, %.1f) mm, height %.0f mm, tilt %.1f deg" % (*view.camera_xy, view.camera_height_mm, view.tilt_deg))
        print("robot axle at (%.1f, %.1f) mm, heading %.1f deg" % (robot.x, robot.y, math.degrees(robot.heading)))
        print("tool over (%.1f, %.1f) mm  [page coords (%.1f, %.1f)]" % (tool[0], tool[1], tool[0], -tool[1]))
        view.annotate(os.path.join(a.workdir, "look_annotated.jpg"), tool_xy=tool, tool_px=tpx, scale=1.0)
        return

    from .robot import MBot2
    with MBot2(cal=cal) as bot:
        if a.cmd == "status":
            print("battery %d%%, encoders (left, right) %s deg" % (bot.battery(), bot.encoders()))
        elif a.cmd == "wheels":
            print(bot.turn_wheels(a.left, a.right))
        elif a.cmd == "drive":
            print(bot.drive(a.mm))
        elif a.cmd == "rotate":
            print(bot.rotate(a.deg))
        elif a.cmd == "servo":
            from .servo import PointServo
            r = PointServo(bot, Camera(), SheetLocator(cal), a.workdir).run(page_to_floor((a.x, a.y)), tol_mm=a.tol)
            print("%s: final error %.2f mm after %d looks" % ("converged" if r.converged else "stopped", r.final_error_mm, len(r.steps)))


if __name__ == "__main__":
    main()
