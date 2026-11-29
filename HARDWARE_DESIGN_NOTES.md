# Weed Killer Robot: Hardware Design Notes

Summary of the hardware design work so far (Nov 2026). Design files are in `scara/` (current design) and `poker_arm/` (earlier SO-101 idea, set aside).
Session records: `docs/2026-11-29_vision_guided_mbot2.md` (vision-guided positioning on an mBot2 test robot).

## Key direction: let the camera close the loop (2026-11-29)
Tested on an mBot2 with the Pi and camera on board: the camera measures where the tool really is and the controller corrects, reaching about 1 mm in 3-5 s. So the arm doesn't need precise mechanics. Link lengths, backlash, servo slop and wobble get calibrated out or corrected on the next look. What must stay fixed is the camera-to-tool relationship. This allows a simpler, cheaper arm. In the field there are no markers, so the next big step is matching a reference image to new images by the ground's texture (visual odometry) to measure moves and locate targets. Code: `weedbot/` (see `weedbot/README.md`).

## Goal
A robot that photographs a garden bed, finds young weeds with the camera software in this repo, and kills them by stabbing the base of each seedling. It runs every day, so any weed missed today gets another try tomorrow. Prototype on a 300 x 200 mm tray of soil first; mount on a rover by spring.

## Decisions so far
| Topic | Decision | Why |
|---|---|---|
| Arm type | **2-joint SCARA**: two horizontal rotating joints give XY; a separate up/down stab | Gravity doesn't load the joints; simple 2-link math; only 2 motors for XY |
| Earlier idea | SO-ARM100/SO-101 6-servo arm with a poker cap: **set aside** | More motors than needed; the tilted tip complicates the math |
| Servos | Feetech **STS3215, 7.4 V, 1:345 (C001)**; 1:191 (C044) acceptable at the elbow | Position feedback (12-bit encoder), load readback, cheap; same servo the SO-101 uses |
| Cheap servos (FS90MR etc.) | **Rejected** | Continuous rotation, no position feedback, about 1/10 the torque |
| Shoulder bearing | **Lazy Susan ring** (aluminium, 120 OD / 70 ID / 8 mm thick, about $12, Amazon) | Takes the weight and tilt off the servo shaft; the servo only turns it |
| Elbow | Plain servo for now; add a ring later if testing shows wobble | |
| Stab mechanism | **Gravity drop**: weight + poker fall down a tube, reset by a servo-driven **wiper finger and tab (tappet)** | The soil takes the impact, not the arm; no Z servo pushing |
| Laser weeding | **Deferred** (not rejected) | Energy is small (about 0.004–0.03 Wh per weed) but a 5 W laser is Class 4: eye and fire hazard needing a full shroud |
| XY gantry in a shrouded box | **Deferred**, would make sense with a laser | Cheap diode laser engraver kits are a ready-made XY gantry |
| Controller | **Arduino UNO Q** (Debian Linux + STM32), Wi-Fi to a remote server later | |
| Fabrication | Laser-cut flat parts (6 mm plywood/acrylic), 3D print the shaped parts (Bambu H2S/P2S) | Plywood links are stiff and flat; printing suits servo pockets |
| Control approach | **Camera-in-the-loop (visual servoing)**; streaming mode: vision 19 estimates/s, wheel/joint speeds about 10/s | Corrects mechanical error; 1 mm accuracy shown on the mBot2 |
| Test robot | Makeblock mBot2 with Pi 4 + camera on board, pencil as the tool | Cheap way to develop the vision loop before the arm exists |
| Robot link | USB serial (Makeblock script packets), not Wi-Fi | Steady 50 ms vs jittery 70+ ms; Pi rides on the robot |
| Field localisation | Reference-image matching on ground texture (planned) | No markers outdoors |

## Current geometry (`scara/generate.py`, all parameters at the top)
- Link 1 = 160 mm, link 2 = 160 mm, shoulder 70 mm outside the tray's near edge (centred). Reaches 100% of a 300 x 200 mm tray with the elbow at least 25 deg from folded.
- Servos hang shaft-down. Shoulder servo stands **on top** of the base plate and drives link 1 through a hollow **drive post** passing through the plate and the ring's 70 mm hole (the servo body can't fit inside the ring because its shaft is off-centre).
- Stack (shoulder): servo holder + lid / base plate / ring spacer / ring (outer fixed, inner turns) / hub spacer / link 1. Elbow servo hangs under link 1; link 2 hangs from its horn. Link 2 underside is 150 mm above the soil.
- Servo dimensions measured from the repo model `SO-ARM100/Simulation/SO101/assets/sts3215_03a_v1.stl`: body 45.4 x 24.8 mm, shaft 12.5 mm off-centre, horn disc holes on a 9.8 mm square (M3).
- Collision-checked in the script (zero overlaps). **Nothing printed or test-fitted yet.**

### Files
- View: `scara/SCARA_preview.stl` (full arm, Tinkercad-safe), `scara/SCARA_test_rig_preview.stl` (single-joint rig), `scara/workspace.png` (reach).
- Laser (DXF + SVG): `base_plate`, `ring_spacer`, `servo_lid`, `link1`, `link2`, `link_test`.
- Print: `servo_holder_shoulder`, `servo_holder`, `drive_post`, `hub_spacer`, `horn_spacer`.

### Assumptions to confirm when parts arrive
- Ring: which ring turns (assumed inner), hole circles (assumed 4 on 109 mm outer, 4 on 77 mm inner), screw size (assumed M4). Estimated from the product photo. **Don't cut the plates until the ring is measured.**
- Plate thickness is set to 6.0 mm; 1/4" is 6.35 mm. Change `PLATE_T`.
- Fit of the servo holder and drive post: print and test one first.

## Bill of materials (2-joint test arm, pointer only, no Z yet)
- 2 x STS3215 servos (+1 spare)
- Waveshare Bus Servo Adapter (A): USB-C (CH343 serial) to the computer, DC jack for servo power, no regulator
- 5 V 4 A supply, 5.5 x 2.1 mm barrel
- Lazy Susan ring 120/70/8
- USB-C hub with Power Delivery pass-through (the UNO Q has one USB-C port; it takes 5 V/3 A over PD, or 7–24 V DC)
- UVC webcam, fixed focus or lockable focus, about 78 deg field of view, **no AI auto-framing**; mount about 35–40 cm above the tray (about 4 px/mm)
- Screws (estimates): M3 x 14 (holders, lid, elbow horn), M3 x 8 (shoulder horn to post), M3 x 10 (post to link), M4 countersunk x 25 + nuts (fixed ring), M4 x 16 (turning ring)

## Stab head concept (not designed yet)
- Vertical tube on the end of link 2 = guide **and** aim line. Weight slides inside; a tab sticks out through a vertical slot (also stops it spinning).
- A third STS3215 (horizontal shaft, motor mode) turns a **wiper finger** that lifts the tab and lets it slip off the end, so the weight free-falls. One revolution = one stab; it rests lifted during travel. Load readback confirms the drop.
- Sizing: tab 25 mm from the shaft → about 60 mm lift; finger length sets the trip angle (39 mm → about 50 deg). Torque needed about 0.07 N·m for 300 g (the servo has about 1.6 N·m).
- Impact energy = weight x gap above the soil (only the free fall before contact counts): 300 g with a 40 mm gap ≈ 0.12 J. Add mass rather than height.
- A bumper (spring/O-rings) in the last 5–10 mm only stops the weight hitting the tube on a miss.
- Head mass about 0.4–0.5 kg at the end of link 2: watch elbow tilt.
- **Next: hand drop test** (tube + weight + nail on seedlings) to pick the weight and gap, then design the head.

## Open questions / next steps
(See also the open items in `docs/2026-11-29_vision_guided_mbot2.md`: marker-free matching, frame recording, wheel coasting, lens calibration.)

1. Measure the ring; update `generate.py`; cut the plates.
2. Print the holder and post; test-fit on a servo.
3. Software: servo IDs and control from the UNO Q, ArUco camera calibration (pixels → tray mm), arm inverse kinematics (already in `generate.py: ik`).
4. Tests: tilt under a 300 g tip load, repeatability (10 visits to one point), pointer accuracy vs camera targets.
5. Hand drop test → stab head design.
6. Grow a weed tray now so seedlings are ready.
