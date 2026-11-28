# SCARA weed poker, ring-bearing version (work in progress)

Shoulder = servo above the base plate, driving link 1 through a hollow post; the weight and tilt
go through a lazy-Susan ring. Elbow = plain servo hanging under link 1 (ring can be added later).
Z stage not designed yet. `python generate.py` rebuilds everything (parameters at the top).

## Files
| File | What |
|---|---|
| `SCARA_preview.stl` | Whole arm + tray, for viewing (58k triangles). Do not print. |
| `laser/base_plate` | 6 mm sheet. Cut after the ring arrives (ring hole circle is a guess). |
| `laser/ring_spacer` | 6 mm sheet. Same caveat. |
| `laser/servo_lid` | 6 mm sheet. Closes the back of the shoulder holder. |
| `laser/link1` | 6 mm sheet. Ring hole circle is a guess. |
| `laser/link2` | Preliminary: Z-stage mounting not added yet. |
| `print/servo_holder_shoulder.stl` | x1. Foot lugs, stands on the base plate. |
| `print/servo_holder.stl` | x1 now (elbow), x2 with the Z stage. |
| `print/drive_post.stl` | x1. Print with the big flange on the bed. |
| `print/hub_spacer.stl` | x1. |
| `print/horn_spacer.stl` | x1 (elbow). |

## Assumed ring (CHANGE THESE once the part arrives): 120 OD, 70 ID, 8 thick
- Outer ring fixed, inner ring turns (picture does not say which). Track radius 42 mm.
- 4 outer holes on a 109 mm circle, 4 inner holes on a 77 mm circle (estimated from the photo).
- Hardware guesses: M4 for the ring, M3 for holders, post and horn.

## Not verified
- Servo/horn dimensions are from the repo CAD model, not calipers.
- Nothing has been printed, cut or assembled.
