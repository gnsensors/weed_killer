"""
Single-joint test rig = the shoulder of the SCARA (servo + ring bearing) with ONE perforated test arm.
Reuses every part from generate.py except the arm. Tool/camera bolts on at any radius (holes every 10 mm).
Outputs: laser/link_test.(dxf|svg), SCARA_test_rig_preview.stl
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import numpy as np, trimesh
import generate as g
from generate import *

ARM_LEN = 200.0
HOLE_X0, HOLE_PITCH = 60.0, 10.0

def link_test_shape():
    body = unary_union([stadium(ARM_LEN, LINK_W), Point(0, 0).buffer(45.0, 64)])
    holes = [circle(0, 0, 22.0)]
    holes += [circle(16*np.cos(np.radians(a)), 16*np.sin(np.radians(a)), 3.2) for a in (45, 135, 225, 315)]
    holes += [circle(x, y, 4.5) for x, y in ring_hole_pts(RING_INNER_PCD, (0, 90, 180, 270))]
    holes += [circle(x, 0, 3.4) for x in np.arange(HOLE_X0, ARM_LEN-4, HOLE_PITCH)]          # tool/camera holes
    holes += [circle(x, s*10, 3.4) for x in np.arange(HOLE_X0, ARM_LEN-4, 2*HOLE_PITCH) for s in (-1, 1)]
    return body.difference(unary_union(holes))

def main():
    base = np.array([0.0, BASE_Y]); PHI0 = np.pi/2
    ang = np.radians(75.0)                                    # arm pose for the picture
    shapes = {"base_plate": base_shape(), "servo_lid": lid_shape(), "ring_spacer": ring_spacer_shape(), "link_test": link_test_shape()}
    export_2d("link_test", shapes["link_test"])
    ZS = {"plate": (20.0, 20.0+PLATE_T)}
    ZS["rsp"] = (ZS["plate"][1], ZS["plate"][1]+RING_SPACER_T)
    ZS["ring"] = (ZS["rsp"][1], ZS["rsp"][1]+RING_H)
    ZS["hub"] = (ZS["ring"][1], ZS["ring"][1]+HUB_SPACER_T)
    ZS["link"] = (ZS["hub"][1], ZS["hub"][1]+PLATE_T)
    P = 120.0 + (ZS["link"][1]-20.0)                          # arm underside 120 mm above the soil
    zref = P + (20.0 - Z_BACK)
    zw = lambda a, b: (P-(b-20.0), P-(a-20.0))
    servo = trimesh.load(SERVO_STL); servo.apply_scale(1000)
    parts = {
     "base_plate": extrude_at(shapes["base_plate"], base, PHI0, *zw(*ZS["plate"])),
     "ring_spacer": extrude_at(shapes["ring_spacer"], base, PHI0, *zw(*ZS["rsp"])),
     "ring_outer": at(annulus(RING_GROOVE_R+0.2, RING_OD/2, *zw(*ZS["ring"])), base, 0),
     "ring_inner": at(annulus(RING_ID/2, RING_GROOVE_R-0.2, *zw(*ZS["ring"])), base, ang),
     "hub_spacer": at(make_hub_spacer(), base, ang, zw(*ZS["hub"])[0]),
     "link_test": extrude_at(shapes["link_test"], base, ang, *zw(*ZS["link"])),
     "holder_sh": place(make_holder(foot=True), base, PHI0, zref),
     "servo_sh": place(servo, base, PHI0, zref),
     "post": place(make_post(), base, ang, zref),
     "servo_lid": extrude_at(shapes["servo_lid"], base, PHI0, *zw(-27, -21)),
    }
    tip = base + 160.0*np.array([np.cos(ang), np.sin(ang)])
    parts["poker_placeholder"] = cyl(tip[0], tip[1], 8.0, 120.0+5, 1.5, 24)
    parts["tray"] = box(-TRAY[0]/2, TRAY[0]/2, 0, TRAY[1], -15, 0)
    pairs = [("link_test","ring_outer"),("link_test","ring_inner"),("link_test","base_plate"),("link_test","holder_sh"),
             ("post","link_test"),("post","servo_sh"),("post","base_plate"),("hub_spacer","link_test"),("hub_spacer","ring_outer"),
             ("link_test","tray"),("link_test","poker_placeholder")]
    worst = 0
    for a, b in pairs:
        v = parts[a].intersection(parts[b], engine=ENG).volume; worst = max(worst, abs(v))
        print(f"   {a:12s} x {b:18s} {v:8.1f}{'   <-- overlap (expected only for the poker placeholder)' if abs(v)>1e-3 else ''}")
    parts["servo_sh"] = parts["servo_sh"].simplify_quadric_decimation(face_count=len(parts["servo_sh"].faces)//3)
    allm = trimesh.util.concatenate(list(parts.values()))
    print("triangles", len(allm.faces)); allm.export(HERE/"SCARA_test_rig_preview.stl")
    b = shapes["link_test"].bounds; print(f"link_test: {b[2]-b[0]:.0f} x {b[3]-b[1]:.0f} mm")
    # arc covered by the tool at radius r: shown in the README
if __name__ == "__main__":
    main()
