"""
Driver for the Makeblock mBot2 (CyberPi firmware 44.01.011) over USB.

    from weedbot.robot import MBot2
    with MBot2() as bot:
        bot.battery()                      # %
        bot.encoders()                     # (left_deg, right_deg), forward-positive
        r = bot.turn_wheels(20, 20)        # both wheels forward 20 deg; returns a MoveResult
        r = bot.drive(50)                  # mm forward (uses the calibration)
        r = bot.rotate(15)                 # degrees, counter-clockwise seen from above
        bot.stop()

Things this driver hides (all found the hard way, see HARDWARE_DESIGN_NOTES.md / the board):
  * Opening the USB port reboots the CyberPi; it starts in offline mode. We wait for the boot and
    switch it online before anything else.
  * Commands are Makeblock "script" packets: one Python expression, under about 250 characters,
    answered on a 50 ms tick.
  * Importing a module inside a command reboots the robot, and blocking a command too long trips a
    watchdog. Helper code is therefore defined from a background thread, and each wheel move runs as
    an encoder-position loop in its own thread on the robot while the Pi polls for the result.
  * The firmware's EM_turn is unreliable (once ran 152 deg when asked for 3). Not used.
  * The right motor is mirrored: EM2 counts backwards when the robot drives forward.
"""
from __future__ import annotations
import ast
import glob
import json
import re
import time
from dataclasses import dataclass
import serial
from .calibration import Calibration
from .kinematics import DiffDrive, Motion

ONLINE = bytes([0xf3, 0xf6, 0x03, 0x00, 0x0d, 0x00, 0x01, 0x0e, 0xf4])
REPLY = re.compile(rb'\xf3[\x00-\xff]{3}\x28[\x00-\xff]([\x00-\xff]{2})[\x00-\xff]{2}(\{"(?:ret|err)":.*?\})[\x00-\xff]\xf4', re.S)
MAX_SCRIPT = 240

# Runs on the robot. Defined from a thread (imports are only safe there).
HELPERS = (
    "import time, _thread\n"
    "_mv_res = None\n"
    # Each wheel drives toward its target and stops when it gets within tol or crosses it. No reversing to
    # correct a degree or two: that hunted back and forth until the timeout. The camera fixes small errors.
    "def _mvt(t1, t2, vmax, tol, tmo):\n"
    "    global _mv_res\n"
    "    g = mbot2.EM_get_angle\n"
    "    b = [g(1), g(2)]; a = [b[0] + t1, b[1] + t2]\n"
    "    done = [abs(t1) < tol, abs(t2) < tol]; sg = [1 if t1 > 0 else -1, 1 if t2 > 0 else -1]\n"
    "    t0 = time.ticks_ms()\n"
    "    while not (done[0] and done[1]) and time.ticks_diff(time.ticks_ms(), t0) < tmo:\n"
    "        v = [0, 0]\n"
    "        for i in (0, 1):\n"
    "            if done[i]: continue\n"
    "            e = a[i] - g(i + 1)\n"
    "            if abs(e) < tol or e * sg[i] < 0:\n"
    "                done[i] = True; continue\n"
    "            x = max(-vmax, min(vmax, 0.8 * e))\n"
    "            if abs(x) < 5: x = 5 if e > 0 else -5\n"
    "            v[i] = x\n"
    "        mbot2.drive_speed(v[0], v[1])\n"
    "        time.sleep_ms(10)\n"
    "    mbot2.EM_stop(\"all\")\n"
    "    time.sleep_ms(60)\n"
    "    _mv_res = (g(1) - b[0], g(2) - b[1])\n"
    "def mv(t1, t2, vmax=35, tol=1.0, tmo=4000):\n"
    "    global _mv_res\n"
    "    _mv_res = None\n"
    "    _thread.start_new_thread(_mvt, (t1, t2, vmax, tol, tmo))\n"
    "    return 1\n"
)


class RobotError(RuntimeError):
    pass


@dataclass
class MoveResult:
    asked_deg: tuple            # (left, right) forward-positive
    done_deg: tuple             # measured by the encoders
    seconds: float
    motion: Motion              # what the encoders say the robot did (forward mm, turn)

    def __str__(self):
        return ("wheels asked %+.0f/%+.0f deg, did %+.0f/%+.0f deg in %.2f s -> forward %+.1f mm, turn %+.2f deg"
                % (*self.asked_deg, *self.done_deg, self.seconds, self.motion.forward_mm, self.motion.turn_deg))


class MBot2:
    def __init__(self, port: str | None = None, cal: Calibration | None = None, boot_wait: float = 7.0):
        self.cal = cal or Calibration.load()
        self.kin = DiffDrive(self.cal)
        self.port = port or self._find_port()
        self.boot_wait = boot_wait
        self.s = None
        self._idx = 0

    # ------------------------------------------------------------------ connection
    @staticmethod
    def _find_port() -> str:
        ports = sorted(glob.glob("/dev/ttyUSB*"))
        if not ports:
            raise RobotError("no /dev/ttyUSB* found: is the mBot2 plugged in and switched on?")
        return ports[0]

    def connect(self) -> "MBot2":
        s = serial.Serial()
        s.port, s.baudrate, s.timeout = self.port, 115200, 0.05
        s.dtr = False; s.rts = False                      # don't pulse the reset lines
        s.open(); self.s = s
        self._drain(self.boot_wait)                       # opening the port reboots it
        s.write(ONLINE); self._drain(1.0)
        for attempt in range(4):                          # the first reply after switching online is often lost
            try:
                self.eval("cyberpi.get_bri()", timeout=2.0)
                break
            except RobotError:
                if attempt == 3:
                    raise
        self._install_helpers()
        return self

    def close(self) -> None:
        if self.s:
            try:
                self.stop()
            finally:
                self.s.close(); self.s = None

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc):
        self.close()

    # ------------------------------------------------------------------ raw channel
    def _drain(self, sec: float) -> bytes:
        end, buf = time.time() + sec, b""
        while time.time() < end:
            buf += self.s.read(512)
        return buf

    def _packet(self, code: str, mode: int) -> bytes:
        if len(code) > MAX_SCRIPT + 10:
            raise RobotError("command too long for the CyberPi (%d chars)" % len(code))
        self._idx = (self._idx % 60000) + 1
        b = code.encode(); data = [len(b) & 0xff, len(b) >> 8] + list(b); n = len(data) + 4
        out = [0xf3, ((n >> 8) + (n & 0xff) + 0xf3) & 0xff, n & 0xff, n >> 8, 0x28, mode,
               self._idx & 0xff, (self._idx >> 8) & 0xff] + data
        return bytes(out + [(0x28 + mode + (self._idx & 0xff) + ((self._idx >> 8) & 0xff) + sum(data)) & 0xff, 0xf4])

    def eval(self, code: str, timeout: float = 5.0):
        """Evaluate one expression on the robot. Raises RobotError on a robot-side error or timeout."""
        self.s.write(self._packet(code, 1))
        end, buf = time.time() + timeout, b""
        while time.time() < end:
            buf += self.s.read(512)
            for m in REPLY.finditer(buf):
                if m.group(1)[0] + (m.group(1)[1] << 8) != self._idx:
                    continue
                raw = m.group(2).decode(errors="replace")
                try:
                    d = json.loads(raw)
                except ValueError:                        # the firmware writes Python literals, e.g. {"ret":None}
                    d = ast.literal_eval(raw)
                if "err" in d:
                    raise RobotError("robot error %s running %r" % (d["err"], code[:60]))
                return d["ret"]
        if b"firmware version is" in buf:
            raise RobotError("the CyberPi rebooted while running %r" % code[:60])
        raise RobotError("no reply within %.1f s to %r" % (timeout, code[:60]))

    def _send_text(self, name: str, text: str) -> None:
        """Put a long string into a global on the robot, in pieces under the size limit."""
        self.eval("str(globals().__setitem__(%r, ''))" % name)
        tpl = "str(globals().__setitem__(%r, %s + %%r))" % (name, name)
        i = 0
        while i < len(text):
            n = 1
            while i + n < len(text) and len(tpl % text[i:i + n + 1]) <= MAX_SCRIPT:
                n += 1
            self.eval(tpl % text[i:i + n]); i += n

    def _install_helpers(self) -> None:
        self._send_text("_src", HELPERS)
        self.eval("str(__import__('_thread').start_new_thread(exec, (_src, globals())))")
        for _ in range(50):
            if self.eval("str('mv' in globals())") == "True":
                return
            time.sleep(0.1)
        raise RobotError("helper code did not load on the robot")

    # ------------------------------------------------------------------ readings
    def battery(self) -> int:
        return int(self.eval("cyberpi.get_battery()"))

    def encoders(self) -> tuple[float, float]:
        """(left, right) wheel angles in degrees, forward-positive."""
        a = self.eval("str((mbot2.EM_get_angle(1), mbot2.EM_get_angle(2)))")
        em1, em2 = (float(v) for v in a.strip("()").split(","))
        return em1, -em2

    def say(self, text: str) -> None:
        self.eval("cyberpi.console.println(%r)" % str(text)[:60])

    # ------------------------------------------------------------------ motion
    def stop(self) -> None:
        self.eval("mbot2.EM_stop('all')")

    def set_speeds(self, left_rpm: float, right_rpm: float) -> None:
        """Run the wheels continuously (forward-positive rpm). Call stop() yourself."""
        self.eval("mbot2.drive_speed(%.2f, %.2f)" % (left_rpm, -right_rpm))

    def turn_wheels(self, left_deg: float, right_deg: float, max_rpm: float = 35, timeout: float = 6.0) -> MoveResult:
        """Turn each wheel by a set angle (forward-positive degrees), using the on-robot position loop.
        The robot measures and reports what the wheels actually did."""
        t0 = time.time()
        self.eval("mv(%d, %d, %g)" % (round(left_deg), round(-right_deg), max_rpm))
        res = "None"
        while time.time() - t0 < timeout:
            res = self.eval("str(_mv_res)")
            if res != "None":
                break
            time.sleep(0.03)
        else:
            self.stop()
            raise RobotError("wheel move did not finish within %.1f s" % timeout)
        em1, em2 = (float(v) for v in res.strip("()").split(","))
        done = (em1, -em2)
        return MoveResult((left_deg, right_deg), done, time.time() - t0, self.kin.wheels_to_motion(*done))

    def move(self, motion: Motion, **kw) -> MoveResult:
        return self.turn_wheels(*self.kin.motion_to_wheels(motion), **kw)

    def drive(self, mm: float, **kw) -> MoveResult:
        return self.move(Motion(mm, 0.0), **kw)

    def rotate(self, degrees: float, **kw) -> MoveResult:
        import math
        return self.move(Motion(0.0, math.radians(degrees)), **kw)
