"""
USB helper for the mBot2's CyberPi (runs on the Pi). Uses MicroPython's raw REPL, like mpremote.

    python cyberpi_usb.py inspect                     # files, firmware modules, mbot2 API names
    python cyberpi_usb.py put ../robot/weedbot_main.py
    python cyberpi_usb.py exec "print(1+1)"
    python cyberpi_usb.py run weedbot_main.py         # start it now (does NOT change what runs at boot)

Opening the port can reboot the CyberPi, so every command waits for it to boot first.
The robot must be on its own battery/charger, not powered by the Pi.
"""
import glob, sys, time
import serial

BOOT_WAIT = 7.0


class CyberPi:
    def __init__(self, port=None):
        port = port or sorted(glob.glob("/dev/ttyUSB*"))[0]
        s = serial.Serial(); s.port, s.baudrate, s.timeout = port, 115200, 0.2
        s.dtr = False; s.rts = False             # don't pulse the reset lines
        s.open(); self.s = s
        self._read_for(BOOT_WAIT)                # let it finish booting if it reset
        self._raw_enter()

    def _read_for(self, sec):
        end, buf = time.time() + sec, b""
        while time.time() < end:
            buf += self.s.read(512)
        return buf

    def _read_until(self, token, sec=10.0):
        end, buf = time.time() + sec, b""
        while time.time() < end:
            buf += self.s.read(1)
            if buf.endswith(token):
                return buf
        raise TimeoutError("waiting for %r, got %r" % (token, buf[-200:]))

    def _raw_enter(self):
        # Ctrl-C switches the CyberPi from Makeblock's protocol to the MicroPython prompt;
        # wait for ">>> " before asking for raw mode, or the Ctrl-A gets lost.
        for attempt in range(3):
            self.s.write(b"\r\x03\x03")
            try:
                self._read_until(b">>> ", 4.0)
            except TimeoutError:
                continue
            time.sleep(0.2); self.s.reset_input_buffer()
            self.s.write(b"\x01")                 # Ctrl-A: raw REPL
            try:
                self._read_until(b"raw REPL; CTRL-B to exit\r\n>", 4.0)
                return
            except TimeoutError:
                pass
        raise TimeoutError("could not enter raw REPL")

    def exec(self, code, timeout=15.0):
        self.s.write(code.encode())
        self.s.write(b"\x04")
        self._read_until(b"OK", timeout)
        out = self._read_until(b"\x04", timeout)[:-1]
        err = self._read_until(b"\x04", timeout)[:-1]
        self._read_until(b">", timeout)
        if err.strip():
            raise RuntimeError(err.decode(errors="replace"))
        return out.decode(errors="replace")

    def put(self, local, remote=None):
        remote = remote or local.rsplit("/", 1)[-1]
        data = open(local, "rb").read()
        self.exec("f=open(%r,'wb')" % remote)
        for i in range(0, len(data), 256):
            self.exec("f.write(%r)" % data[i:i + 256])
        self.exec("f.close()")
        return len(data)

    def close(self):
        self.s.write(b"\x02"); self.s.close()        # Ctrl-B: back to the normal prompt


INSPECT = r"""
import os, sys
print('platform', sys.platform, sys.version)
try: print('files /', os.listdir('/'))
except Exception as e: print('listdir /', e)
try: print('files cwd', os.getcwd(), os.listdir())
except Exception as e: print('listdir', e)
for m in ('network','socket','usocket','json','ujson','umqtt.simple','cyberpi','mbot2'):
    try: __import__(m); print('module', m, 'OK')
    except Exception as e: print('module', m, 'MISSING', e)
try:
    import mbot2; print('mbot2 api', [n for n in dir(mbot2) if not n.startswith('_')])
except Exception as e: print('mbot2 api', e)
try:
    import network; w=network.WLAN(network.STA_IF); print('wifi active', w.active(), 'connected', w.isconnected(), w.ifconfig())
except Exception as e: print('wifi', e)
try:
    import cyberpi; print('battery', cyberpi.get_battery())
except Exception as e: print('battery', e)
"""


def main():
    op, args = sys.argv[1], sys.argv[2:]
    cp = CyberPi()
    try:
        if op == "inspect":
            print(cp.exec(INSPECT, 30))
        elif op == "put":
            print("wrote", cp.put(args[0], args[1] if len(args) > 1 else None), "bytes")
        elif op == "exec":
            print(cp.exec(args[0]))
        elif op == "run":                        # start it and leave it running; we detach
            cp.s.write(("exec(open(%r).read())" % args[0]).encode() + b"\x04")
            print(cp._read_for(8.0).decode(errors="replace"))
    finally:
        try: cp.s.close()
        except Exception: pass


if __name__ == "__main__":
    main()
