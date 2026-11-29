# 2026-11-29: Vision-guided positioning on an mBot2 test robot

Session record: what we built, what we measured, what we learned, and where to pick up.

## Why this matters (the design insight)

Closing the loop through the camera means the mechanism doesn't have to be precise. The camera
measures where the tool actually is and the controller corrects, so wheel size, track width, link
lengths, servo backlash, gear slop and joint zero errors are calibrated out or simply corrected on the
next look. What has to stay constant is the **relationship between the camera and the tool** (here: the
pencil tip sits at a fixed pixel in the robot camera's image). That keeps the eventual SCARA arm cheap
and simple: plywood links, hobby-grade servos and loose tolerances are fine as long as the camera sees
the tool and the target.

In the field there are no marker sheets. The plan there: take a reference image, move, take a new image,
match the two by the ground's own texture (soil, plants) to measure the move, and steer from that
(visual odometry / reference-image matching). Logged as the next big step, not started.

## The test setup

* Robot: Makeblock mBot2 (CyberPi controller, firmware 44.01.011, MicroPython 44.01.008). Two driven
  wheels, caster at the front. USB-C to the Pi.
* Computer: Raspberry Pi 4 1 GB "meta" (192.168.86.41, `ssh meta`), Debian 13, riding on the robot with
  a 2 lb counterweight.
* Camera: Pi camera (OV5647) on a tall post with a clear-ruler arm off the back of the robot, about
  16.5-18 in up, looking down and back. 1296x972 used for control.
* Tool: a pencil rubber-banded to the chassis, tip about 1/4 in above the floor, about 5.5-6.4 in behind
  the axle and offset about 39 mm to one side.
* Floor reference: `calibration/aruco_markers_60mm_letter.pdf` (six 60 mm ArUco 4x4_50 markers on US
  Letter, with a 100 mm check bar), taped flat.
* Photo of the setup: `camera_tests/mbot_setup_photo.jpg`.

## Talking to the mBot2: what works and what doesn't

| Finding | Detail |
|---|---|
| USB serial | CH340, `/dev/ttyUSB*`, 115200 baud. |
| Opening the port reboots the CyberPi | Wait about 7 s for boot. Use `dtr=False, rts=False`. |
| It boots in offline mode | Send the online packet `f3 f6 03 00 0d 00 01 0e f4` first. Makeblock's `cyberpi` desktop library hangs because it waits for a reply before sending this. |
| Commands are Makeblock "script" packets | One Python expression per packet, answered as `{"ret": ...}` or `{"err": ...}` on a 50 ms tick. Replies must be matched to requests by id (otherwise answers arrive one behind). Replies are Python literals (`None`), not always JSON. |
| Script size limit | About 250 characters; longer packets are silently dropped. Long code is sent in pieces into a global string. |
| Importing a module inside a command reboots the robot | So does blocking the command handler too long. Code started in a background thread (`_thread.start_new_thread(exec, (src, globals()))`) can import and loop freely. |
| Writing files from the script channel reboots it | Everything is kept in RAM. |
| `mbot2.EM_turn` is unreliable | Moved 2 deg when asked 6; once ran 152 deg when asked 3. Not used. |
| Right motor is mirrored | `drive_speed(+v, -v)` drives forward; `(+v, +v)` spins clockwise seen from above. The driver hides this: forward-positive for both wheels. |
| Power | A weak battery made the robot draw from the Pi's USB: 216 over-current events, resets, one Pi under-voltage. Charged from a wall charger: fine. |
| MicroPython `>>>` prompt | Printed, but ignores typed input on this firmware. Raw REPL not available. |
| No `umqtt` | Importing it reboots the robot. |
| Wi-Fi | Works: `mbot/pi/deploy_wifi.py` loads a UDP listener into RAM (credentials from `~/mbot/wifi.txt` on the Pi, never in the repo). About 70 ms round trip but jittery (power save can't be disabled). Lost on power-off or USB reopen. **Chosen: USB**, because the Pi rides on the robot. USB round trip is a steady 50 ms. |

## Calibration (camera over the ArUco sheet)

Method: photo, move, photo; `calibration/sheet_pose.py` gets the camera's pose over the sheet from each
photo and compares it with the wheel encoders. Raw runs: `camera_tests/calib/`.

| Quantity | Value |
|---|---|
| Travel per encoder degree | 0.5416 mm (sd 0.0064, 6 runs) -> 62.1 mm wheels |
| Track width | about 111 mm (two 48 deg spins) |
| Drift | about 0.5 deg per 67 mm, consistent |
| Repeatability | 2.3 mm / 0.19 deg after 3 forward/back pairs |
| Camera to axle centre | 190.7 mm (from the spin pivot) |
| Robot forward heading | camera heading - 97.26 deg (floor frame) |
| Camera tilt | 9.6 deg from vertical |
| Camera height | 456 mm with nominal lens focal length vs about 419 mm by tape: **unresolved**; floor distances barely depend on it |
| Pencil tip | pixel (861, 1446) at full resolution, 6.35 mm above the floor, 162.9 mm from the axle |

All numbers live in `calibration/weedbot.json`.

## Software built: the `weedbot` package

See `weedbot/README.md` for how to run it. Layers:

* `calibration.py` - numbers and frame conventions (floor frame: mm, x right, y up, CCW angles;
  wheels: forward-positive degrees).
* `kinematics.py` - pure geometry (wheels <-> motion, camera pose -> robot pose, tool-point Jacobian).
  Unit-tested: `tests/test_kinematics.py`.
* `vision.py` - Picamera2 camera (0.12 s per photo vs 1.7 s with `rpicam-still`), ArUco sheet
  localisation (works from one marker at 1-4 mm, sub-mm with several), pixel <-> floor point.
* `robot.py` - mBot2 driver (all the quirks above), `turn_wheels / drive / rotate / set_speeds`, each
  move returns what actually happened. Wheel moves use an on-robot encoder loop running in a thread.
* `servo.py` - step mode: stop, look, move.
* `stream.py` - streaming mode: a vision thread at about 19 estimates/s and continuous wheel-speed
  control (proportional, capped at 60 mm/s, crawl floor, frame-age prediction, settle-and-confirm).
  Also the reachability check (refuse targets where the camera would see < 2 markers) and back-out
  recovery when the sheet is lost.
* `web.py` - click-to-go page with live video (Pi-local, reached through an SSH tunnel).

Earlier experiments kept for reference: `mbot/` (USB/Wi-Fi probes, first drivers), `servo_loop/`
(simulated arm + camera loop, OpenCV), `scara/` (arm CAD), and the web simulator artifact.

## Results

Pencil tip to a clicked point on the sheet (final errors are camera-measured):

| Version | Typical time | Looks | Final error | Notes |
|---|---|---|---|---|
| First loop (rpicam-still, per-move learning, 40 mm caps) | 18-45 s | 5-12 | 1.3-2.6 mm | Overshoots from learning on noise; stalls on sub-deadband moves |
| Step mode, tuned | 2.2-7.5 s | 2-5 | 0.2-1.3 mm | Persistent camera, model-only steps, deadband rounding |
| **Streaming** | **3.4-5.5 s** | continuous | **0.9-1.4 mm** | Vision 19/s, speed commands about 10/s |

Your from-above check of an early run: the tip sat on the target corner. Log analysis:
`runs_analysis/server_log_2026-11-29.txt`.

## What went wrong and how it was fixed

* Model "learning" (Broyden) from 1 mm moves flipped the turn direction -> removed; the calibrated model
  is recomputed from every photo instead.
* Wheel requests under the motor deadband did nothing -> rounded up to the smallest real move.
* Fast wheel loop hunted around its target until a 4 s timeout -> each wheel stops when it reaches or
  crosses its target; the camera fixes the last degree.
* A click near the sheet corner turned the camera off the sheet; the loop sat for 25 s logging ~500 lines
  -> targets are checked for reachability first, lost-sheet stops within 1 s and backs out along the
  wheel path, a new click replaces a move in progress.

## Open items / next steps

1. **Marker-free reference matching** (field mode): feature matching (ORB/AKAZE) between a reference and
   the live image on the ground's texture to measure motion and locate the clicked point. Key for weeds.
2. Record frames per run (annotated JPEGs or a short video) for later analysis; currently only numeric
   traces (`runs/web/trace_*.json` on the Pi) and the log are saved.
3. Wheel coasting at speed (asked 179 deg, did 207 deg in step mode): taper speed earlier.
4. Settle check sometimes lands at 2-3 mm and crawls again: loosen final tolerance or settle longer.
5. Lens calibration (hold the sheet at 10-15 angles) to resolve the camera-height discrepancy.
6. Re-find the tool pixel automatically before each session (rubber bands slip).
7. Camera-post sway: a brace from post to chassis if jitter appears.
8. More sheets around the first, to widen the reachable area until marker-free mode exists.
9. Carry the same architecture to the SCARA arm: swap `robot.py` and `kinematics.py`, keep vision and the
   loop. The arm's camera-to-tool relation must stay fixed.
