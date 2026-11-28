"""
Parametric SCARA weed-poker: 2 horizontal joints (STS3215 servos, shafts pointing DOWN)
+ a Z stage (added in a later step).  Everything in millimetres.

Outputs (relative to this file):
  laser/*.dxf, laser/*.svg      flat 2D parts for the laser cutter (6 mm plywood / acrylic)
  print/*.stl                   3D-printed parts (servo holder, horn spacer)
  SCARA_preview.stl             assembled model for viewing (single colour, < 300k triangles)
  workspace.png                 reach check against the tray

Servo geometry was MEASURED from the repo model Simulation/SO101/assets/sts3215_03a_v1.stl
"servo frame": shaft axis = +Z (output side), shaft at (12.5, 0), body x +-22.7, y +-12.4,
output face z ~ 17.0 (left) / 14.4 (right), horn disc top z = 18.7, connector bumps to z = -19.4.
"""
import itertools, pathlib, sys
import numpy as np
import trimesh
from shapely.geometry import Point, LineString, box as sbox, Polygon
from shapely.ops import unary_union
from trimesh.transformations import rotation_matrix as RM, translation_matrix as TM

HERE = pathlib.Path(__file__).resolve().parent
SERVO_STL = HERE.parent / "SO-ARM100/Simulation/SO101/assets/sts3215_03a_v1.stl"
ENG = "manifold"

# ------------------------------------------------------------------ design parameters
L1 = 160.0           # shoulder axis -> elbow axis
L2 = 160.0           # elbow axis    -> poker axis
PLATE_T = 6.0        # laser-cut sheet thickness (1/4" ~ 6.35: set to your real sheet)
LINK_W = 34.0
TRAY = (300.0, 200.0)            # x, y of the area to cover
BASE_Y = -70.0                   # shoulder axis, measured from the tray's near edge (tray centred on x=0)
ARM_HEIGHT = 150.0               # bottom of link 2 above the soil
SHAFT = np.array([12.5, 0.0])    # servo output shaft in servo frame
HORN_SQ = 4.9                    # horn screw holes at (+-4.9, +-4.9) around shaft (measured, dia 2.5 -> M3 tap)
# printed holder
CLR, WALL = 0.25, 2.4
Z_BACK, Z_LIP0, Z_LIP1 = -21.0, 17.1, 20.0   # holder top (parent side) / lip bottom / lip top, servo frame
SPACER_T = 2.5
Z_LINK0 = 18.7 + SPACER_T                    # link plates start here (servo frame z)
LUG_X = (-12.0, 12.0)
# lazy-Susan ring (ASSUMED from the product picture: 120 OD / 70 ID / 8 thick; hole circles are GUESSES)
RING_OD, RING_ID, RING_H = 120.0, 70.0, 8.0
RING_GROOVE_R = 42.0          # boundary between the narrow inner ring and the wide outer ring
RING_OUTER_PCD = 109.0        # 4 holes in the outer (fixed) ring, M4 (4.8 mm countersunk in the picture)
RING_INNER_PCD = 77.0         # 4 holes in the inner (turning) ring
RING_SPACER_T = PLATE_T       # laser ring between base plate and the fixed ring (clears the screw heads/domes)
HUB_SPACER_T = 3.0            # printed ring between the turning ring and link 1 (clears the fixed ring)
POST_R_OUT, POST_R_IN = 13.0, 10.0

# ------------------------------------------------------------------ helpers
def box(x0, x1, y0, y1, z0, z1):
    return trimesh.creation.box(extents=[x1-x0, y1-y0, z1-z0],
                                transform=TM([(x0+x1)/2, (y0+y1)/2, (z0+z1)/2]))

def cyl(x, y, z0, z1, r, n=48):
    return trimesh.creation.cylinder(radius=r, height=z1-z0, sections=n,
                                     transform=TM([x, y, (z0+z1)/2]))

def diff(a, *bs):
    for b in bs: a = a.difference(b, engine=ENG)
    return a

def union(*ms):
    out = ms[0]
    for m in ms[1:]: out = out.union(m, engine=ENG)
    return out

def circle(x, y, d): return Point(x, y).buffer(d/2, 48)

# ------------------------------------------------------------------ lug geometry (servo frame)
OX = 22.7 + CLR + WALL
OY = 12.4 + CLR + WALL
LUG_Y = OY + 3.5
# hole positions of the 4 holder screws, relative to the servo SHAFT (servo-x along link direction)
LUG_HOLES = [(lx - SHAFT[0], s * LUG_Y) for lx in LUG_X for s in (-1, 1)]
HORN_HOLES = [(sx*HORN_SQ, sy*HORN_SQ) for sx in (-1, 1) for sy in (-1, 1)]

# ------------------------------------------------------------------ printed parts
def make_holder(foot=False):
    sx0, sx1, sy = -22.7-CLR, 22.7+CLR, 12.4+CLR
    outer = box(-OX, OX, -OY, OY, Z_BACK, Z_LIP1)
    pocket = box(sx0, sx1, -sy, sy, Z_BACK-1, Z_LIP0)
    no_lip_right = box(7.5, OX+1, -OY-1, OY+1, Z_LIP0, Z_LIP1+1)
    disc_clear = cyl(SHAFT[0], 0, Z_LIP0-1, Z_LIP1+1, 11.5)
    cable = box(-OX-1, -22.4, -7, 7, Z_BACK-1, -10)
    lugs = [box(lx-4.5, lx+4.5, s*(OY-1) if s > 0 else -(OY+8), (OY+8) if s > 0 else -(OY-1), Z_BACK, Z_BACK+9)
            for lx in LUG_X for s in (-1, 1)]
    holes = [cyl(lx, s*LUG_Y, Z_BACK-1, Z_BACK+10, 1.35, 24) for lx in LUG_X for s in (-1, 1)]
    h = union(outer, *lugs)
    if foot:      # extra lugs at the lip end: the holder stands on the base plate and is screwed down from below
        flugs = [box(lx-4.5, lx+4.5, s*(OY-1) if s > 0 else -(OY+8), (OY+8) if s > 0 else -(OY-1), Z_LIP1-9, Z_LIP1)
                 for lx in LUG_X for s in (-1, 1)]
        fholes = [cyl(lx, s*LUG_Y, Z_LIP1-10, Z_LIP1+1, 1.35, 24) for lx in LUG_X for s in (-1, 1)]
        h = union(h, *flugs); holes = holes + fholes
    return diff(h, pocket, no_lip_right, disc_clear, cable, *holes)

def make_post():
    """Hollow drive post: bolts to the servo horn disc at the top, to link 1 at the bottom. Servo frame, shaft at SHAFT."""
    x0 = SHAFT[0]
    top = cyl(x0, 0, 18.7, 20.2, 11.0, 64)
    tube = cyl(x0, 0, 20.2, 43.0, POST_R_OUT, 64)
    bot = cyl(x0, 0, 38.0, 43.0, 20.0, 64)
    post = union(top, tube, bot)
    bore = cyl(x0, 0, 20.2, 44, POST_R_IN, 64)
    hh = [cyl(x0+hx, hy, 18, 21, 1.6, 24) for hx, hy in HORN_HOLES] + [cyl(x0, 0, 18, 21, 4.2, 32)]
    bh = [cyl(x0+16*np.cos(a), 16*np.sin(a), 37, 44, 1.35, 24) for a in np.radians([45, 135, 225, 315])]
    return diff(post, bore, *hh, *bh)

def make_hub_spacer():
    ring = cyl(0, 0, 0, HUB_SPACER_T, 41.0, 96)
    holes = [cyl(RING_INNER_PCD/2*np.cos(a), RING_INNER_PCD/2*np.sin(a), -1, HUB_SPACER_T+1, 2.2, 24)
             for a in np.radians([0, 90, 180, 270])]
    return diff(ring, cyl(0, 0, -1, HUB_SPACER_T+1, 35.6, 96), *holes)

def make_spacer():
    ring = cyl(SHAFT[0], 0, 18.7, 18.7+SPACER_T, 10.3, 64)
    holes = [cyl(SHAFT[0]+hx, hy, 17, 22, 1.6, 24) for hx, hy in HORN_HOLES]
    return diff(ring, cyl(SHAFT[0], 0, 17, 22, 4.2, 32), *holes)

# ------------------------------------------------------------------ laser-cut outlines (joint frame: shaft at origin, link along +X)
def horn_holes_poly():
    return [circle(hx, hy, 3.2) for hx, hy in HORN_HOLES] + [circle(0, 0, 8.4)]

def lug_holes_poly(at_x):
    return [circle(at_x + hx, hy, 3.2) for hx, hy in LUG_HOLES]

def stadium(length, w):
    return LineString([(0, 0), (length, 0)]).buffer(w/2, 48)

def lug_pad(at_x):
    xs = [at_x + h[0] for h in LUG_HOLES]
    ys = [h[1] for h in LUG_HOLES]
    return sbox(min(xs)-8, min(ys)-8, max(xs)+8, max(ys)+8).buffer(4, 24).buffer(-0.01)

def ring_hole_pts(pcd, angles):
    return [(pcd/2*np.cos(np.radians(a)), pcd/2*np.sin(np.radians(a))) for a in angles]

def link1_shape():
    shoulder_pad = Point(0, 0).buffer(45.0, 64)
    body = unary_union([stadium(L1, LINK_W), lug_pad(L1), shoulder_pad])
    holes = lug_holes_poly(L1)
    holes += [circle(0, 0, 22.0)]                                               # access to the horn screws
    holes += [circle(16*np.cos(np.radians(a)), 16*np.sin(np.radians(a)), 3.2) for a in (45, 135, 225, 315)]   # drive post
    holes += [circle(x, y, 4.5) for x, y in ring_hole_pts(RING_INNER_PCD, (0, 90, 180, 270))]                 # turning ring
    return body.difference(unary_union(holes))

def ring_spacer_shape():
    ring = Point(0, 0).buffer(RING_OD/2, 96).difference(Point(0, 0).buffer(43.0, 96))
    holes = [circle(x, y, 4.5) for x, y in ring_hole_pts(RING_OUTER_PCD, (45, 135, 225, 315))]
    return ring.difference(unary_union(holes))

def lid_shape():
    body = lug_pad(0)
    return body.difference(unary_union(lug_holes_poly(0) + [circle(-24.2, 0, 14.0)]))   # cable hole over the connector

def link2_shape():
    body = stadium(L2, LINK_W)
    marker = [circle(L2, 0, 6.4)]                # poker axis marker only; Z stage mounting added in next step
    return body.difference(unary_union(horn_holes_poly() + marker))

def base_shape():
    # joint frame of the shoulder: servo x along +X; plate extends behind the servo (toward -X)
    w, x0, x1 = 150.0, -110.0, 75.0
    body = sbox(x0, -w/2, x1, w/2).buffer(6, 24)
    holes = lug_holes_poly(0)
    holes.append(circle(0, 0, 30.0))                                   # drive post passes through
    holes += [circle(x, y, 4.5) for x, y in ring_hole_pts(RING_OUTER_PCD, (45, 135, 225, 315))]   # fixed ring
    for mx in (x0+12, x1-12):                    # M4 rover-mount holes
        for my in (-w/2+12, w/2-12):
            holes.append(circle(mx, my, 4.5))
    return body.difference(unary_union(holes))

def extrude(poly, z0, z1):
    parts = []
    for g in (poly.geoms if hasattr(poly, "geoms") else [poly]):
        m = trimesh.creation.extrude_polygon(g, z1 - z0)
        m.apply_translation([0, 0, z0]); parts.append(m)
    return trimesh.util.concatenate(parts)

def export_2d(name, poly):
    import ezdxf
    doc = ezdxf.new("R2010"); doc.units = 4         # mm
    msp = doc.modelspace()
    def ring(coords): msp.add_lwpolyline(list(coords)[:-1], close=True)
    for g in (poly.geoms if hasattr(poly, "geoms") else [poly]):
        ring(g.exterior.coords)
        for i in g.interiors: ring(i.coords)
    doc.saveas(HERE/"laser"/f"{name}.dxf")
    minx, miny, maxx, maxy = poly.bounds
    def path(coords):
        pts = [f"{x-minx:.3f},{maxy-y:.3f}" for x, y in coords]
        return "M" + " L".join(pts) + " Z"
    d = ""
    for g in (poly.geoms if hasattr(poly, "geoms") else [poly]):
        d += path(g.exterior.coords) + " " + " ".join(path(i.coords) for i in g.interiors)
    w, h = maxx-minx, maxy-miny
    (HERE/"laser"/f"{name}.svg").write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.2f}mm" height="{h:.2f}mm" viewBox="0 0 {w:.2f} {h:.2f}">'
        f'<path d="{d}" fill="none" stroke="#f00" stroke-width="0.1" fill-rule="evenodd"/></svg>')

# ------------------------------------------------------------------ placement
def place(mesh, shaft_xy, phi, z_ref):
    """servo-frame mesh -> world.  Servo x-axis along direction phi, shaft pointing DOWN,
    servo z=Z_BACK sits at world z=z_ref (parent plate bottom)."""
    T = TM([shaft_xy[0], shaft_xy[1], z_ref]) @ RM(phi, [0, 0, 1]) @ RM(np.pi, [1, 0, 0]) \
        @ TM([-SHAFT[0], 0, -Z_BACK])
    m = mesh.copy(); m.apply_transform(T); return m

def place_flat(poly, shaft_xy, phi, z_ref, zs0, zs1):
    """flat plate defined in joint frame (shaft at origin), occupying servo-frame z in [zs0, zs1]."""
    m = extrude(poly, 0, 1)              # unit slab, then re-scale into place
    zw0, zw1 = z_ref - (zs1 - Z_BACK), z_ref - (zs0 - Z_BACK)
    m = extrude(poly, zw0, zw1)
    m.apply_transform(TM([shaft_xy[0], shaft_xy[1], 0]) @ RM(phi, [0, 0, 1]))
    return m

# ------------------------------------------------------------------ kinematics / workspace
def ik(x, y, base):
    dx, dy = x-base[0], y-base[1]
    r2 = dx*dx + dy*dy
    c = (r2 - L1*L1 - L2*L2) / (2*L1*L2)
    if abs(c) > 1: return None
    out = []
    for sgn in (1, -1):
        d = sgn*np.arccos(c)
        phi1 = np.arctan2(dy, dx) - np.arctan2(L2*np.sin(d), L1 + L2*np.cos(d))
        out.append((phi1, d))
    return out

def workspace_report(elbow_min_deg=25.0):
    base = np.array([0.0, BASE_Y])
    ok, bad = 0, []
    jmax = [0, 0]
    for x in np.arange(-TRAY[0]/2, TRAY[0]/2+1, 10):
        for y in np.arange(0, TRAY[1]+1, 10):
            sol = ik(x, y, base)
            good = None
            if sol:
                for p1, d in sol:
                    if abs(np.degrees(d)) <= 180-elbow_min_deg and d > 0:   # elbow-left solution only
                        good = (p1, d); break
            if good: ok += 1; jmax = [max(jmax[0], abs(np.degrees(good[0]))), max(jmax[1], abs(np.degrees(good[1])))]
            else: bad.append((x, y))
    return ok, bad, jmax

def plot_workspace(path):
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    base = np.array([0.0, BASE_Y])
    fig, ax = plt.subplots(figsize=(7, 6))
    ax.add_patch(plt.Rectangle((-TRAY[0]/2, 0), TRAY[0], TRAY[1], fc="#c9a46b", alpha=.5, label="tray"))
    th = np.linspace(0, 2*np.pi, 400)
    ax.plot(base[0]+(L1+L2)*np.cos(th), base[1]+(L1+L2)*np.sin(th), "g--", lw=1, label="max reach")
    rmin = 2*L1*np.sin(np.radians(25)/2)
    ax.plot(base[0]+rmin*np.cos(th), base[1]+rmin*np.sin(th), "r--", lw=1, label="min reach (elbow >=25 deg)")
    ax.plot(*base, "ks", label="shoulder axis")
    ok, bad, _ = workspace_report()
    if bad: ax.plot(*zip(*bad), "rx", label="unreachable tray points")
    # example pose: tip at tray centre
    sol = ik(0, TRAY[1]/2, base); p1, d = [s for s in sol if s[1] > 0][0]
    e = base + L1*np.array([np.cos(p1), np.sin(p1)]); t = e + L2*np.array([np.cos(p1+d), np.sin(p1+d)])
    ax.plot([base[0], e[0], t[0]], [base[1], e[1], t[1]], "b-o", lw=3, label="example pose")
    ax.set_aspect("equal"); ax.set_xlim(-340, 340); ax.set_ylim(-260, 380); ax.grid(True); ax.legend(loc="upper right", fontsize=7)
    ax.set_title("Top view, mm"); fig.savefig(path, dpi=80)

# ------------------------------------------------------------------ main
def annulus(r_in, r_out, z0, z1):
    return diff(cyl(0, 0, z0, z1, r_out, 128), cyl(0, 0, z0-1, z1+1, r_in, 128))

def at(mesh, xy, phi, z=0.0):
    m = mesh.copy(); m.apply_transform(TM([xy[0], xy[1], z]) @ RM(phi, [0, 0, 1])); return m

def main():
    holder, holder_sh = make_holder(), make_holder(foot=True)
    spacer, post, hub = make_spacer(), make_post(), make_hub_spacer()
    for n, m in (("holder", holder), ("holder_shoulder", holder_sh), ("spacer", spacer), ("post", post), ("hub", hub)):
        print(f"{n:16s} watertight {m.is_watertight}")

    def flat(m, name):                           # lay on bed, min corner at origin
        m = m.copy(); m.apply_translation(-m.bounds[0]); m.export(HERE/"print"/name)
    hp = holder.copy(); hp.apply_transform(RM(np.pi, [1, 0, 0])); flat(hp, "servo_holder.stl")
    hs = holder_sh.copy(); hs.apply_transform(RM(np.pi, [1, 0, 0])); flat(hs, "servo_holder_shoulder.stl")
    flat(spacer, "horn_spacer.stl"); flat(hub, "hub_spacer.stl")
    pp = post.copy(); pp.apply_transform(RM(np.pi, [1, 0, 0])); flat(pp, "drive_post.stl")   # big flange on the bed

    shapes = {"base_plate": base_shape(), "servo_lid": lid_shape(), "ring_spacer": ring_spacer_shape(),
              "link1": link1_shape(), "link2": link2_shape()}
    for n, p in shapes.items():
        export_2d(n, p); b = p.bounds; print(f"{n:12s}: {b[2]-b[0]:.0f} x {b[3]-b[1]:.0f} mm")

    # ---- preview pose: tip at tray centre
    base = np.array([0.0, BASE_Y]); PHI0 = np.pi/2
    p1, d = [q for q in ik(0, TRAY[1]/2, base) if q[1] > 0][0]
    elbow = base + L1*np.array([np.cos(p1), np.sin(p1)])
    tip = elbow + L2*np.array([np.cos(p1+d), np.sin(p1+d)])
    # stack, in servo-frame z of the shoulder (down is +): lip bottom 20.0 = top of base plate = world P
    ZS = {"plate": (20.0, 20.0+PLATE_T)}
    ZS["rsp"] = (ZS["plate"][1], ZS["plate"][1]+RING_SPACER_T)
    ZS["ring"] = (ZS["rsp"][1], ZS["rsp"][1]+RING_H)
    ZS["hub"] = (ZS["ring"][1], ZS["ring"][1]+HUB_SPACER_T)
    ZS["link1"] = (ZS["hub"][1], ZS["hub"][1]+PLATE_T)
    assert abs(ZS["link1"][0] - 43.0) < 1e-6, "drive post length no longer matches stack"
    link2_bottom = ARM_HEIGHT
    stack_el = Z_LINK0 + PLATE_T - Z_BACK
    P = link2_bottom + stack_el + (ZS["link1"][1] - 20.0)      # world z of base-plate top
    z_ref_sh = P + (20.0 - Z_BACK)                              # world z of servo z=Z_BACK (shoulder)
    z_el = P - (ZS["link1"][1] - 20.0)                          # elbow holder top = link1 underside
    print(f"base plate top z = {P:.1f}, link 1 underside z = {z_el:.1f}, link 2 underside z = {link2_bottom:.1f}")

    def zw(a, b): return P - (b - 20.0), P - (a - 20.0)       # servo-z range -> world z range
    servo = trimesh.load(SERVO_STL); servo.apply_scale(1000)
    parts = {}
    parts["base_plate"] = extrude_at(shapes["base_plate"], base, PHI0, *zw(*ZS["plate"]))
    parts["ring_spacer"] = extrude_at(shapes["ring_spacer_t"] if False else shapes["ring_spacer"], base, PHI0, *zw(*ZS["rsp"]))
    z0, z1 = zw(*ZS["ring"])
    parts["ring_outer"] = at(annulus(RING_GROOVE_R+0.2, RING_OD/2, z0, z1), base, 0)
    parts["ring_inner"] = at(annulus(RING_ID/2, RING_GROOVE_R-0.2, z0, z1), base, p1)
    z0, z1 = zw(*ZS["hub"])
    parts["hub_spacer"] = at(make_hub_spacer(), base, p1, z0)
    parts["link1"] = extrude_at(shapes["link1"], base, p1, *zw(*ZS["link1"]))
    parts["holder_sh"] = place(holder_sh, base, PHI0, z_ref_sh)
    parts["servo_sh"] = place(servo, base, PHI0, z_ref_sh)
    parts["post"] = place(post, base, p1, z_ref_sh)
    lid_z = zw(Z_BACK-PLATE_T, Z_BACK)
    parts["servo_lid"] = extrude_at(shapes["servo_lid"], base, PHI0, *lid_z)
    parts["holder_el"] = place(holder, elbow, p1, z_el)
    parts["servo_el"] = place(servo, elbow, p1, z_el)
    parts["spacer_el"] = place(spacer, elbow, p1+d, z_el)
    parts["link2"] = place_flat(shapes["link2"], elbow, p1+d, z_el, Z_LINK0, Z_LINK0+PLATE_T)
    parts["poker_placeholder"] = cyl(tip[0], tip[1], 8.0, link2_bottom+5, 1.5, 24)
    parts["tray"] = box(-TRAY[0]/2, TRAY[0]/2, 0, TRAY[1], -15, 0)

    pairs = [("holder_sh", "servo_sh"), ("holder_el", "servo_el"), ("post", "holder_sh"), ("post", "servo_sh"),
             ("post", "base_plate"), ("post", "ring_inner"), ("post", "ring_outer"), ("post", "link1"),
             ("post", "servo_lid"), ("hub_spacer", "ring_outer"), ("hub_spacer", "ring_inner"), ("hub_spacer", "link1"),
             ("link1", "ring_outer"), ("link1", "ring_inner"), ("link1", "holder_sh"), ("link1", "base_plate"),
             ("base_plate", "holder_sh"), ("servo_lid", "holder_sh"), ("servo_lid", "servo_sh"),
             ("ring_spacer", "base_plate"), ("ring_spacer", "ring_outer"), ("ring_spacer", "ring_inner"),
             ("ring_inner", "ring_outer"), ("ring_inner", "base_plate"), ("link1", "holder_el"), ("link1", "servo_el"),
             ("link2", "holder_el"), ("link2", "servo_el"), ("link2", "link1"), ("holder_el", "spacer_el")]
    print("overlap volumes, mm^3 (0 = no collision):")
    worst = 0
    for a, b in pairs:
        v = parts[a].intersection(parts[b], engine=ENG).volume
        worst = max(worst, abs(v))
        flag = "" if abs(v) < 1e-3 else "   <-- COLLISION"
        print(f"   {a:12s} x {b:12s} {v:9.1f}{flag}")
    print("worst overlap:", round(worst, 2))

    for k in ("servo_sh", "servo_el"):
        parts[k] = parts[k].simplify_quadric_decimation(face_count=len(parts[k].faces)//3)
    allm = trimesh.util.concatenate(list(parts.values()))
    print("preview triangles:", len(allm.faces))
    allm.export(HERE/"SCARA_preview.stl")
    plot_workspace(HERE/"workspace.png")
    ok, bad, jmax = workspace_report()
    print(f"tray coverage: {ok} reachable, {len(bad)} not; max |shoulder| {jmax[0]:.0f} deg, max |elbow| {jmax[1]:.0f} deg")

def extrude_at(poly, xy, phi, z0, z1):
    m = extrude(poly, z0, z1); m.apply_transform(TM([xy[0], xy[1], 0]) @ RM(phi, [0, 0, 1])); return m

if __name__ == "__main__":
    main()
