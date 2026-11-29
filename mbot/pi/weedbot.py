"""
Pi-side driver for the mBot2 test robot (runs on the Raspberry Pi "meta").

Talks to weedbot_main.py on the robot over MQTT (broker on the Pi) or UDP (straight to the robot).

    python weedbot.py state
    python weedbot.py drive 30 30 1.0        # left, right speed (-100..100), seconds
    python weedbot.py stop
    python weedbot.py turn 90
    python weedbot.py straight 10
    python weedbot.py --udp 192.168.86.42 state

In code:
    from weedbot import WeedBot
    bot = WeedBot()               # MQTT on localhost
    bot.drive(30, 30, 1.0); print(bot.state())
"""
import argparse, itertools, json, socket, threading, time

TOPIC = "weedbot"


class WeedBot:
    def __init__(self, broker="127.0.0.1", udp=None, udp_port=5005, timeout=3.0):
        self.timeout, self._seq = timeout, itertools.count(1)
        self.udp = (udp, udp_port) if udp else None
        self.latest = None
        if self.udp:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.sock.settimeout(timeout)
        else:
            import paho.mqtt.client as mqtt
            self._replies, self._cv = {}, threading.Condition()
            self.cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="weedbot-pi")
            self.cli.on_message = self._on_msg
            self.cli.connect(broker, 1883, 30)
            self.cli.subscribe(TOPIC + "/state")
            self.cli.loop_start()

    def _on_msg(self, cli, userdata, msg):
        d = json.loads(msg.payload)
        self.latest = d
        if "seq" in d:
            with self._cv:
                self._replies[d["seq"]] = d
                self._cv.notify_all()

    def send(self, **cmd):
        seq = cmd.setdefault("seq", next(self._seq))
        data = json.dumps(cmd).encode()
        if self.udp:
            self.sock.sendto(data, self.udp)
            reply, _ = self.sock.recvfrom(1024)
            return json.loads(reply)
        self.cli.publish(TOPIC + "/cmd", data)
        with self._cv:
            self._cv.wait_for(lambda: seq in self._replies, self.timeout)
            return self._replies.pop(seq, {"error": "no reply within %.1fs" % self.timeout})

    def drive(self, l, r, t=0.5):
        return self.send(op="drive", l=l, r=r, t=t)

    def stop(self):
        return self.send(op="stop")

    def turn(self, deg, speed=40):
        return self.send(op="turn", deg=deg, speed=speed)

    def straight(self, cm, speed=40):
        return self.send(op="straight", cm=cm, speed=speed)

    def state(self):
        return self.send(op="state")

    def say(self, text):
        return self.send(op="say", text=text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--udp", help="robot IP to use UDP instead of MQTT")
    ap.add_argument("--broker", default="127.0.0.1")
    ap.add_argument("op", choices=["state", "drive", "stop", "turn", "straight", "say"])
    ap.add_argument("args", nargs="*")
    a = ap.parse_args()
    bot = WeedBot(broker=a.broker, udp=a.udp)
    if a.op == "drive":
        l, r = float(a.args[0]), float(a.args[1]); t = float(a.args[2]) if len(a.args) > 2 else 0.5
        print(bot.drive(l, r, t)); time.sleep(t + 0.3); print(bot.state())
    elif a.op in ("turn", "straight"):
        print(getattr(bot, a.op)(float(a.args[0])))
    elif a.op == "say":
        print(bot.say(" ".join(a.args)))
    else:
        print(getattr(bot, a.op)())


if __name__ == "__main__":
    main()
