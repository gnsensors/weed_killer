"""
One calibration step on the mBot2 (runs on the Pi): photo, drive, photo, with encoder readings.

    python drive_step.py NAME LEFT_RPM RIGHT_RPM SECONDS
    -> NAME_a.jpg, NAME_b.jpg and NAME.json (encoder angles before/after, command)

Motors are always stopped at the end, even on error.
"""
import json, subprocess, sys, time
from cpi import CPi


def photo(path):
    subprocess.run(["rpicam-still", "-n", "-t", "1200", "--width", "2592", "--height", "1944", "-o", path],
                   check=True, capture_output=True)


def angles(c):
    r = c.eval("str((mbot2.EM_get_angle(1), mbot2.EM_get_angle(2)))")
    return list(eval(r)) if isinstance(r, str) else r


def main():
    name, l, r, t = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
    c = CPi()
    try:
        a0 = angles(c); photo(name + "_a.jpg")
        c.eval("mbot2.drive_speed(%g, %g)" % (l, r)); time.sleep(t)
        c.eval("mbot2.EM_stop('all')"); time.sleep(0.6)
        a1 = angles(c); photo(name + "_b.jpg")
    finally:
        c.eval("mbot2.EM_stop('all')"); c.close()
    out = {"cmd": {"left_rpm": l, "right_rpm": r, "seconds": t}, "angles_before": a0, "angles_after": a1,
           "delta_deg": [a1[0] - a0[0], a1[1] - a0[1]]}
    json.dump(out, open(name + ".json", "w")); print(json.dumps(out))


if __name__ == "__main__":
    main()
