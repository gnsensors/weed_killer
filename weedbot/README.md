# weedbot: vision-guided positioning (mBot2 test robot)

Moves a tool (a pencil tip) on the robot over a floor point chosen on a camera image, using the camera
as the feedback sensor. Background, measurements and history: `docs/2026-11-29_vision_guided_mbot2.md`.

## Layout

| File | Job |
|---|---|
| `calibration.py` | Measured numbers, loaded from `calibration/weedbot.json`; frame conventions |
| `kinematics.py` | Pure geometry (unit tests in `tests/test_kinematics.py`) |
| `vision.py` | Camera, ArUco sheet localisation, pixel <-> floor point |
| `robot.py` | mBot2 USB driver (firmware quirks documented at the top) |
| `servo.py` | Step mode: stop, look, move |
| `stream.py` | Streaming mode: live vision thread + continuous wheel control; reachability check |
| `web.py` | Click-to-go page with live video |
| `__main__.py` | Command line |

Conventions: floor frame in mm, x right / y up seen from above, angles counter-clockwise; sheet "page"
coordinates (as printed, y down the page) are converted at the vision boundary. Wheel angles and speeds are
forward-positive for both wheels.

## Setting up the Pi ("meta")

```
ssh meta                                   # 192.168.86.41, user meta (key ~/.ssh/id_ed25519)
mkdir -p ~/mbot/calibration
# from the repo on another machine:
scp -r weedbot meta:~/mbot/ && scp calibration/weedbot.json meta:~/mbot/calibration/
# on the Pi: a venv that can see the system Picamera2
cd ~/mbot && python3 -m venv --system-site-packages venv2 && ./venv2/bin/pip install pyserial opencv-python-headless
```

The old tripod camera-stream service on the Pi was disabled (`sudo systemctl enable --now camera-stream`
to restore it). Keep the robot charged from a wall charger; a weak battery draws from the Pi's USB.

## Running

Command line (on the Pi, in `~/mbot`):

```
./venv2/bin/python -m weedbot status          # battery and encoders
./venv2/bin/python -m weedbot wheels 20 20    # degrees per wheel, forward-positive
./venv2/bin/python -m weedbot drive 50        # mm
./venv2/bin/python -m weedbot rotate 15       # deg, counter-clockwise
./venv2/bin/python -m weedbot look            # where are camera, robot, tool over the sheet
./venv2/bin/python -m weedbot servo 90 244    # step mode to page point (90, 244) mm
```

Click-to-go page:

```
# on the Pi
cd ~/mbot && setsid nohup ./venv2/bin/python -u -m weedbot.web > runs/web/server.log 2>&1 < /dev/null & echo $! > runs/web/server.pid
# on your computer (the page listens on the Pi only)
ssh -N -L 8090:127.0.0.1:8090 meta          # then open http://localhost:8090
# stop it
ssh meta 'kill $(cat ~/mbot/runs/web/server.pid)'
```

Take the reference photo with the whole sheet in view; click points inside the sheet. Streaming mode
saves a trace per run in `runs/web/trace_*.json`.

## Re-measuring the tool

If the pencil or camera moves: take a photo (`look`), find the tip pixel at full resolution (2592 wide),
set `tool_px` and `tool_height_mm` in `calibration/weedbot.json`. The drive numbers only change if the
wheels or camera mount change; re-run the drive calibration with `calibration/sheet_pose.py` (see the docs).
