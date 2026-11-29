"""
All measured numbers for the test robot in one place, loaded from calibration/weedbot.json.

Conventions used everywhere in weedbot:
  * Floor frame: millimetres, right-handed, x right / y up as seen from above, angles counter-clockwise
    positive. (The printed sheet's page coordinates have y pointing down the page; vision.py flips it.)
  * Wheels: degrees, forward-positive for BOTH wheels (robot.py hides that the right motor is mirrored).
"""
from __future__ import annotations
import json
from dataclasses import dataclass, asdict, field
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "calibration" / "weedbot.json"


@dataclass
class Calibration:
    # drive (measured 2026-11-29 with the camera over the ArUco sheet)
    mm_per_wheel_deg: float = 0.5416          # travel per encoder degree (62.1 mm wheels)
    track_mm: float = 111.0                   # distance between the wheels' contact points
    # camera on its bracket
    focal_px: float = 2544.0                  # nominal OV5647; height estimates depend on it, floor distances barely
    image_size: tuple = (2592, 1944)
    camera_to_axle_mm: float = 190.7          # camera centre to axle centre, along the robot's forward direction
    camera_yaw_offset_deg: float = -97.26     # robot forward heading = camera heading + this (floor frame)
    # tool (pencil tip): where it appears in the image, and how high it is above the floor
    tool_px: tuple = (750.0, 1475.0)
    tool_height_mm: float = 0.0
    notes: dict = field(default_factory=dict)

    def tool_px_for(self, image_width: int) -> tuple:
        """tool_px is stored at full sensor resolution; scale it to the image actually used."""
        k = image_width / self.image_size[0]
        return (self.tool_px[0] * k, self.tool_px[1] * k)

    @classmethod
    def load(cls, path: str | Path = DEFAULT_PATH) -> "Calibration":
        p = Path(path)
        if not p.exists():
            return cls()
        d = json.loads(p.read_text())
        for k in ("image_size", "tool_px"):
            if k in d:
                d[k] = tuple(d[k])
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def save(self, path: str | Path = DEFAULT_PATH) -> None:
        Path(path).write_text(json.dumps(asdict(self), indent=2) + "\n")
