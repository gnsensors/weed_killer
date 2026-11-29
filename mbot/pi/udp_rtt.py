"""
Measure the Wi-Fi round trip to the robot's UDP listener (no motion): python udp_rtt.py 192.168.86.42 [count]
"""
import json, socket, statistics, sys, time

ip = sys.argv[1]
n = int(sys.argv[2]) if len(sys.argv) > 2 else 30
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.settimeout(1.0)
rtts, lost = [], 0
for i in range(n):
    t = time.perf_counter()
    s.sendto(json.dumps({"op": sys.argv[3] if len(sys.argv) > 3 else "state", "seq": i}).encode(), (ip, 5005))
    try:
        reply = json.loads(s.recvfrom(1024)[0])
        if reply.get("seq") == i:
            rtts.append((time.perf_counter() - t) * 1000)
    except socket.timeout:
        lost += 1
    time.sleep(0.05)
if rtts:
    print("replies %d/%d | round trip ms: median %.1f, min %.1f, 90th %.1f, max %.1f" % (
        len(rtts), n, statistics.median(rtts), min(rtts), sorted(rtts)[int(0.9 * (len(rtts) - 1))], max(rtts)))
    print("last state:", reply)
else:
    print("no replies (%d lost)" % lost)
