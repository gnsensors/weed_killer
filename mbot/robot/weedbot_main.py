# weedbot_main.py -- runs ON the mBot2's CyberPi (MicroPython).
# Wi-Fi command listener for the weed-killer test robot.
#
# Commands are small JSON objects sent as UDP packets to port <udp_port> (default),
# or over MQTT (topic <topic>/cmd) if weedbot.json sets "transport": "mqtt".
#   {"op":"drive","l":30,"r":30,"t":1.0}   wheel speeds (-100..100), for t seconds (capped)
#   {"op":"stop"}
#   {"op":"turn","deg":90,"speed":40}       uses mbot2.turn (blocking)
#   {"op":"straight","cm":10,"speed":40}    uses mbot2.straight (blocking)
#   {"op":"state"}                         reply with battery and wheel angles
#   {"op":"say","text":"hello"}             print on the CyberPi screen
# Every command can carry "seq"; the reply echoes it.
# Safety: wheels stop when a drive's time runs out, and if no command arrives
# for watchdog_ms while driving.
#
# Python here is MicroPython on an old firmware: no f-strings, keep it simple.

import time
import json

# When started by the Pi over USB, cyberpi and mbot2 already exist in the namespace we
# are run in; only import them if they are missing.
try:
    cyberpi
except NameError:
    try:
        import cyberpi
    except ImportError:
        cyberpi = None
try:
    mbot2
except NameError:
    try:
        import mbot2
    except ImportError:
        mbot2 = getattr(cyberpi, "mbot2", None)
import network
try:
    import usocket as socket
except ImportError:
    import socket

CFG = {"transport": "udp", "broker": "192.168.86.41", "port": 1883, "topic": "weedbot", "udp_port": 5005,
       "max_speed": 80, "max_time": 5.0, "watchdog_ms": 1000, "state_ms": 1000}
try:
    with open("weedbot.json") as f:
        CFG.update(json.load(f))
except Exception:
    pass
try:
    CFG.update(_wb_cfg)      # settings passed in memory by the Pi's loader (nothing written to flash)
except NameError:
    pass


def say(msg):
    try:
        cyberpi.console.println(str(msg))
    except Exception:
        print(msg)


def clamp(v):
    m = CFG["max_speed"]
    v = float(v)
    return max(-m, min(m, v))


# ------------------------------------------------------------------ motors
def motors(l, r):
    mbot2.drive_speed(clamp(l), clamp(r))


def stop():
    try:
        mbot2.EM_stop("all")
    except Exception:
        mbot2.drive_speed(0, 0)


def angles():
    out = []
    for port in (1, 2):
        try:
            out.append(mbot2.EM_get_angle(port))
        except Exception:
            out.append(None)
    return out


def battery():
    try:
        return cyberpi.get_battery()
    except Exception:
        return None


# ------------------------------------------------------------------ Wi-Fi
def wifi_up():
    w = network.WLAN(network.STA_IF)
    w.active(True)
    if not w.isconnected() and CFG.get("ssid"):
        w.connect(CFG["ssid"], CFG.get("password", ""))
    t0 = time.ticks_ms()
    while not w.isconnected() and time.ticks_diff(time.ticks_ms(), t0) < 20000:
        time.sleep(0.5)
    return w.ifconfig()[0] if w.isconnected() else None


# ------------------------------------------------------------------ command handling
state = {"deadline": None, "last_cmd": time.ticks_ms(), "driving": False}


def status(seq=None, extra=None):
    d = {"battery": battery(), "angles": angles(), "driving": state["driving"], "ms": time.ticks_ms()}
    if seq is not None:
        d["seq"] = seq
    if extra:
        d.update(extra)
    return d


def handle(raw):
    try:
        c = json.loads(raw)
    except Exception:
        return {"error": "bad json"}
    state["last_cmd"] = time.ticks_ms()
    op = c.get("op")
    seq = c.get("seq")
    if op == "ping":                      # no sensor reads: measures the network alone
        return {"seq": seq, "ok": "ping"}
    try:
        if op == "drive":
            t = min(float(c.get("t", 0.5)), CFG["max_time"])
            motors(c.get("l", 0), c.get("r", 0))
            state["deadline"] = time.ticks_add(time.ticks_ms(), int(t * 1000))
            state["driving"] = True
        elif op == "stop":
            stop()
            state["driving"] = False
        elif op == "turn":
            mbot2.turn(float(c.get("deg", 90)), clamp(c.get("speed", 40)))
        elif op == "straight":
            mbot2.straight(float(c.get("cm", 5)), clamp(c.get("speed", 40)))
        elif op == "say":
            say(c.get("text", ""))
        elif op not in ("state", None):
            return status(seq, {"error": "unknown op " + str(op)})
    except Exception as e:
        stop()
        state["driving"] = False
        return status(seq, {"error": str(e)})
    return status(seq, {"ok": op})


def watchdog():
    if not state["driving"]:
        return
    now = time.ticks_ms()
    late = time.ticks_diff(now, state["last_cmd"]) > CFG["watchdog_ms"]
    done = state["deadline"] is not None and time.ticks_diff(now, state["deadline"]) >= 0
    if late or done:
        stop()
        state["driving"] = False


# ------------------------------------------------------------------ transports
def run_mqtt(ip):
    from umqtt.simple import MQTTClient   # raises ImportError if the firmware lacks it
    topic = CFG["topic"]
    cli = MQTTClient("weedbot-" + ip.replace(".", "-"), CFG["broker"], port=CFG["port"], keepalive=30)

    def on_msg(t, m):
        cli.publish(topic + "/state", json.dumps(handle(m)))

    cli.set_callback(on_msg)
    cli.connect()
    cli.subscribe(topic + "/cmd")
    cli.publish(topic + "/state", json.dumps(status(extra={"hello": ip, "via": "mqtt"})))
    say("weedbot MQTT " + CFG["broker"])
    last = time.ticks_ms()
    while True:
        cli.check_msg()
        watchdog()
        if time.ticks_diff(time.ticks_ms(), last) > CFG["state_ms"]:
            cli.publish(topic + "/state", json.dumps(status()))
            last = time.ticks_ms()
        time.sleep_ms(20)


def run_udp(ip):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", CFG["udp_port"]))
    s.settimeout(0.05)
    say("weedbot UDP %s:%d" % (ip, CFG["udp_port"]))
    while True:
        try:
            data, addr = s.recvfrom(512)
            s.sendto(json.dumps(handle(data)).encode(), addr)
        except OSError:
            pass
        watchdog()


def main():
    stop()
    say("weedbot starting")
    ip = wifi_up()
    if not ip:
        say("no Wi-Fi")
        return
    say("IP " + ip)
    while True:
        try:
            # firmware 44.01.011 has no umqtt, and importing it reboots the robot,
            # so MQTT is only tried when weedbot.json asks for it
            if CFG["transport"] == "mqtt":
                run_mqtt(ip)
            else:
                run_udp(ip)      # default: direct UDP, no broker needed
        except Exception as e:  # broker down or Wi-Fi blip: stop, wait, retry
            stop()
            say("retry: " + str(e))
            time.sleep(3)


if __name__ == "__main__":
    main()
