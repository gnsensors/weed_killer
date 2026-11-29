"""
Load weedbot_main.py onto the mBot2 over USB and start it, so the robot joins Wi-Fi and listens for
UDP commands. Run on the Pi from ~/mbot:   ../venv/bin/python deploy_wifi.py

Reads the Wi-Fi name and password from wifi.txt (two lines). Never prints the password.
The program and settings are kept in the robot's RAM only (writing files from this channel reboots
the CyberPi), so it runs until the robot is switched off.
"""
import json, sys, time
from cpi import CPi

MAX_SCRIPT = 240      # the CyberPi silently drops script packets longer than about 250 characters


def main():
    ssid, pw = [l.rstrip("\n") for l in open("wifi.txt")][:2]
    src = open("weedbot_main.py").read()
    if any(ord(ch) > 127 for ch in src):
        sys.exit("weedbot_main.py has non-ASCII characters; the robot's script channel may mangle them")
    c = CPi()
    print("robot battery:", c.eval("cyberpi.get_battery()"), "%", flush=True)

    # Writing files from this channel reboots the CyberPi, so everything stays in RAM:
    # the program text goes into a global string, the settings into a global dict.
    c.eval("str(globals().__setitem__('_wb_src', ''))")
    tpl = "str(globals().__setitem__('_wb_src', _wb_src + %r))"
    i, pieces = 0, 0
    while i < len(src):
        n = 1
        while i + n < len(src) and len(tpl % src[i:i + n + 1]) <= MAX_SCRIPT:
            n += 1
        r = c.eval(tpl % src[i:i + n])
        if isinstance(r, dict):
            sys.exit("sending the program failed at byte %d: %r" % (i, r))
        i += n; pieces += 1
    print("program in robot memory: %s bytes (sent %d in %d pieces)" % (c.eval("len(_wb_src)"), len(src), pieces), flush=True)
    c.eval("str(globals().__setitem__('_wb_cfg', {'transport': 'udp', 'udp_port': 5005}))")
    c.eval("str(_wb_cfg.__setitem__('ssid', %r))" % ssid)
    c.eval("str(_wb_cfg.__setitem__('password', %r))" % pw)
    print("settings in robot memory:", c.eval("str(sorted(_wb_cfg.keys()))"), flush=True)

    # start it in a background thread, with the robot's own globals (cyberpi, mbot2 already loaded)
    start = ("str((lambda g: (g.__setitem__('__name__', '__main__'), "
             "__import__('_thread').start_new_thread(exec, (_wb_src, g))))"
             "(dict(globals())))")
    print("start:", c.eval(start), flush=True)

    ip = None
    for _ in range(30):
        time.sleep(1)
        r = c.eval("__import__('network').WLAN(0).ifconfig()[0]", timeout=3)
        if isinstance(r, str) and r != "0.0.0.0":
            ip = r
            break
    print("robot Wi-Fi address:", ip or "not connected after 30 s", flush=True)

    # Wi-Fi power saving adds 100+ ms of delay. Try to switch it off while we still hold the port
    # (re-opening the USB port later reboots the robot and wipes the program from memory).
    print("WLAN attrs:", c.eval("str([n for n in dir(__import__('network').WLAN(0)) if not n.startswith('_')])"), flush=True)
    for code in ("str(__import__('network').WLAN(0).config(pm=0))",
                 "str(__import__('network').WLAN(0).config(ps_mode=0))",
                 "str(__import__('esp').sleep_type(0))"):
        print("power save off:", code[22:60], "->", c.eval(code, timeout=3), flush=True)
    print("leaving the USB port closed from now on; do not reopen it while the Wi-Fi program runs", flush=True)
    c.close()


if __name__ == "__main__":
    main()
