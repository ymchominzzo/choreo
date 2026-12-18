"""Tests for video_extract: synthetic frames with known motion."""
import math
import os
import tempfile

import video_extract as ve

W, H = 64, 48
RED, BLUE, BG = (220, 30, 30), (30, 30, 220), (10, 10, 10)


def frame(rects):
    f = [[BG] * W for _ in range(H)]
    for color, x0, y0, x1, y1 in rects:
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                f[y][x] = color
    return f


def main():
    # Red bar (blade-like, elongated) moves +4px/frame in x; blue blob static.
    frames = [frame([(RED, 4 + 4 * i, 20, 19 + 4 * i, 22),
                     (BLUE, 44, 30, 53, 39)]) for i in range(5)]
    specs = [{"name": "blade", "color": RED}, {"name": "body", "color": BLUE},
             {"name": "ghost", "color": (30, 220, 30)}]
    out = ve.extract_video(frames, specs, fps=24.0, trace_id="beat:1>frame:1")
    assert out["schema"] == "video-extract/1" and out["trace_id"]

    blade = out["entities"]["blade"]
    first = blade["frames"][0]
    assert first["present"] and first["pixel_count"] == 16 * 3
    assert abs(first["centroid"][0] - 11.5) < 1e-9
    axis = first["skeleton_proxy"]
    assert axis["direction"][0] > 0.99 and axis["elongation"] > 3
    assert first["face"]["area_px2"] == 16 * 3
    body_axis = out["entities"]["body"]["frames"][0]["skeleton_proxy"]
    assert body_axis["elongation"] < 1.1  # square blob: no dominant axis

    traj = blade["trajectory"]
    assert traj["path_length_px"] == 16.0
    assert all(abs(v["velocity_px_s"][0] - 96.0) < 1e-9
               for v in traj["velocities"])  # 4px/frame * 24fps
    assert all(abs(a["acceleration_px_s2"][0]) < 1e-9
               for a in traj["accelerations"])
    assert out["entities"]["ghost"]["trajectory"]["present_frames"] == 0
    assert not out["entities"]["ghost"]["frames"][0]["present"]

    # Deformation: squash the bar to half width, double height.
    squashed = ve.extract_entity(frame([(RED, 4, 20, 11, 25)]), specs[0])
    ref = ve.extract_entity(frames[0], specs[0])
    deform = ve.deformation(squashed, ref)
    assert deform["scale_vector"] == (0.5, 2.0) and deform["area_ratio"] == 1.0

    # Contact: blade reaches body in later frames (x up to 19+16=35, body 44:
    # still apart); construct a touching pair directly.
    touch = ve.extract_video(
        [frame([(RED, 30, 20, 45, 22), (BLUE, 44, 30, 53, 39)]),
         frame([(RED, 30, 28, 45, 30), (BLUE, 44, 30, 53, 39)])],
        specs[:2], fps=24.0)
    contacts = touch["contacts"]["blade|body"]
    assert contacts[0]["min_distance_px"] > 1 and not contacts[0]["touching"]
    # Overlap region is drawn over by the later rect (occlusion), so the
    # masks end up adjacent: distance 1, touching, zero shared pixels.
    assert contacts[1]["min_distance_px"] == 1.0 and contacts[1]["touching"]

    # Block motion: textured patch translating +3px in x.
    import random
    rng = random.Random(42)
    fa = [[rng.randrange(256) for _ in range(32)] for _ in range(24)]
    fb = [[fa[y][x - 3] if x >= 3 else 0 for x in range(32)] for y in range(24)]
    motion = ve.block_motion_vectors(fa, fb, block=8, search=4)
    interior = [v for v in motion["vectors"] if v["block"][0] >= 8]
    assert interior and all(v["vector_px"] == (3, 0) for v in interior)
    assert all(v["mean_sad"] == 0 for v in interior)
    flat = ve.block_motion_vectors([[7] * 16 for _ in range(16)],
                                   [[200] * 16 for _ in range(16)],
                                   block=8, search=2)
    assert all(v["low_confidence"] for v in flat["vectors"])

    # PPM round-trip.
    with tempfile.NamedTemporaryFile(suffix=".ppm", delete=False) as fh:
        fh.write(b"P6\n2 1\n255\n" + bytes([255, 0, 0, 0, 0, 255]))
        path = fh.name
    try:
        assert ve.read_ppm(path) == [[(255, 0, 0), (0, 0, 255)]]
    finally:
        os.unlink(path)

    print("test_video_extract: ALL PASS")


if __name__ == "__main__":
    main()
