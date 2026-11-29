"""
weedbot: drivers for the weed-killer test robot.

  calibration.py  measured numbers (calibration/weedbot.json) and the frame conventions
  kinematics.py   pure geometry: wheels <-> motion, camera pose -> robot pose, tool-point model
  vision.py       camera capture, ArUco sheet localisation, pixel <-> floor point
  robot.py        mBot2 over USB: readings, wheel moves, drive/rotate (returns what really happened)
  servo.py        look-and-move loop that puts the tool over a floor target
  __main__.py     command line: python -m weedbot status | wheels | drive | rotate | look | servo

The SCARA arm will reuse calibration/vision/servo with its own robot driver and kinematics.
"""
