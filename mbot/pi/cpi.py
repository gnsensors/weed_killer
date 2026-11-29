"""
Minimal link to the mBot2's CyberPi over USB, using Makeblock's script packets.
This is the method that works on firmware 44.01.011 (the MicroPython prompt ignores typed input,
and Makeblock's own library hangs before switching the robot to online mode).

    from cpi import CPi
    c = CPi()                          # waits for boot, switches to online mode
    c.eval("cyberpi.get_battery()")    # -> 100
    c.run("mbot2.drive_speed(0, 0)")   # fire and forget
"""
import glob, json, re, time
import serial

ONLINE = bytes([0xf3, 0xf6, 0x03, 0x00, 0x0d, 0x00, 0x01, 0x0e, 0xf4])
# reply: f3 hdr len_lo len_hi 28 mode idx_lo idx_hi dlen_lo dlen_hi {json} checksum f4
REPLY = re.compile(rb'\xf3[\x00-\xff]{3}\x28[\x00-\xff]([\x00-\xff]{2})[\x00-\xff]{2}(\{"(?:ret|err)":.*?\})[\x00-\xff]\xf4', re.S)


def script_pkt(code, mode, idx):
    b = code.encode()
    data = [len(b) & 0xff, len(b) >> 8] + list(b)
    n = len(data) + 4
    out = [0xf3, ((n >> 8) + (n & 0xff) + 0xf3) & 0xff, n & 0xff, n >> 8, 0x28, mode, idx & 0xff, (idx >> 8) & 0xff] + data
    return bytes(out + [(0x28 + mode + (idx & 0xff) + ((idx >> 8) & 0xff) + sum(data)) & 0xff, 0xf4])


class CPi:
    def __init__(self, port=None, boot_wait=7.0):
        s = serial.Serial()
        s.port = port or sorted(glob.glob("/dev/ttyUSB*"))[0]
        s.baudrate, s.timeout = 115200, 0.05
        s.dtr = False; s.rts = False                 # don't pulse the reset lines
        s.open(); self.s, self.idx = s, 0
        self._drain(boot_wait)                       # opening the port may reboot it
        s.write(ONLINE); self._drain(1.0)
        self.eval("cyberpi.get_bri()")               # first call flushes the mode-change chatter

    def _drain(self, sec):
        end, buf = time.time() + sec, b""
        while time.time() < end:
            buf += self.s.read(512)
        return buf

    def eval(self, code, timeout=5.0):
        """Run an expression on the robot and return its value (or a dict describing the failure)."""
        self.idx = (self.idx % 60000) + 1
        self.s.write(script_pkt(code, 1, self.idx))
        end, buf = time.time() + timeout, b""
        while time.time() < end:
            buf += self.s.read(512)
            for m in REPLY.finditer(buf):              # only accept the reply to *this* request
                if m.group(1)[0] + (m.group(1)[1] << 8) != self.idx:
                    continue
                try:
                    d = json.loads(m.group(2))
                    return d["ret"] if "ret" in d else {"error": d["err"], "detail": buf[-300:]}
                except Exception:
                    return m.group(2).decode(errors="replace")
        return {"timeout": buf[-200:]}

    def run(self, code):
        """Send code without waiting for a reply."""
        self.idx = (self.idx % 60000) + 1
        self.s.write(script_pkt(code, 0, self.idx))

    # On-robot wheel position control. The Pi's 50 ms request tick is too slow to stop a wheel
    # precisely, and the firmware's EM_turn is unreliable (it once ran 152 deg when asked for 3),
    # so this loop runs on the robot itself, reading its encoders directly.
    MV_SRC = (
        "def mv(t1, t2, vmax=15, tol=1.5, tmo=4000):\n"
        "    import time\n"
        "    g = mbot2.EM_get_angle\n"
        "    a1 = g(1) + t1; a2 = g(2) + t2; t0 = time.ticks_ms()\n"
        "    while time.ticks_diff(time.ticks_ms(), t0) < tmo:\n"
        "        e1 = a1 - g(1); e2 = a2 - g(2)\n"
        "        if abs(e1) < tol and abs(e2) < tol: break\n"
        "        s = []\n"
        "        for e in (e1, e2):\n"
        "            v = max(-vmax, min(vmax, 0.6 * e))\n"
        "            if abs(e) < tol: v = 0\n"
        "            elif abs(v) < 4: v = 4 if e > 0 else -4\n"
        "            s.append(v)\n"
        "        mbot2.drive_speed(s[0], s[1])\n"
        "    mbot2.EM_stop('all')\n"
        "    return str((round(a1 - g(1)), round(a2 - g(2))))\n")

    def install_mv(self):
        """Define mv(t1, t2) on the robot: turn EM1/EM2 by t1/t2 encoder degrees, then stop."""
        self.eval("str(globals().__setitem__('_mv_src', ''))")
        src, i = self.MV_SRC, 0
        tpl = "str(globals().__setitem__('_mv_src', _mv_src + %r))"
        while i < len(src):
            n = 1
            while i + n < len(src) and len(tpl % src[i:i + n + 1]) <= 240:
                n += 1
            self.eval(tpl % src[i:i + n]); i += n
        return self.eval("str(exec(_mv_src, globals()))")

    def mv(self, t1, t2, timeout=8.0):
        """Turn the wheels by t1/t2 encoder degrees using the on-robot loop. Returns the leftover error."""
        return self.eval("mv(%d, %d)" % (round(t1), round(t2)), timeout=timeout)

    def close(self):
        self.s.close()


if __name__ == "__main__":
    c = CPi()
    for code in ["cyberpi.get_battery()",
                 'str([n for n in dir() if not n.startswith("_")])',
                 'str([n for n in dir(mbot2) if not n.startswith("_")])',
                 "str(mbot2.EM_get_angle(1))",
                 "str(cyberpi.get_firmware_version())"]:
        print(code[:45].ljust(46), "->", c.eval(code), flush=True)
