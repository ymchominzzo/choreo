"""Reverse extraction: other people's video frames -> Choreo vectors.

Forward Choreo declares skeleton/deformation/face as vector sums and
judges before generation. This module runs the other way: given frames
from an existing video it extracts measurable vectors so the structure
can be analysed with the same vocabulary (steel_parallel / detail_fields
/ framecheck-style proxies).

Input contract (standard library only, deterministic):
- A frame is a list of rows; a pixel is an (r, g, b) tuple 0..255 or a
  single grayscale number. ``read_ppm``/``read_pgm`` load binary P6/P5
  stills (e.g. frames dumped by ffmpeg outside this module).
- Entities are declared colour masks, same convention as framecheck:
  ``{"name": ..., "color": (r, g, b), "tolerance": int}``. The module
  does not recognise people, swords or faces semantically; it measures
  where the declared colour is. A mask that is absent or ambiguous is
  reported as such, never guessed.

Extracted per entity per frame:
- centroid, bbox, pixel count, principal axis (PCA of mask points:
  direction vector + eigenvalues -> elongation; this is the skeleton
  proxy: a limb/blade-like mask gives one dominant axis, a torso-like
  blob gives two comparable axes)
- face quad from bbox corners with u/v vectors, normal, area
  (steel_parallel.face_from_vectors convention, z=0 plane)
- deformation: bbox size / axis length change versus a reference frame,
  expressed as scale vectors (squash/stretch proxy)

Extracted over time:
- trajectory: centroid series, velocity and acceleration vectors
  (px/s, px/s^2 at a declared fps), path length, direction changes
- block-matching motion vectors on a grid between consecutive frames
  (integer px displacement per block, SAD score; the classic codec
  motion-vector proxy, not dense optical flow)
- pairwise mask contact: minimum point distance between two masks and
  overlap pixel count (contact/penetration proxy, same limits as
  framecheck: colour identity is declared, not recognised)

Limits, stated plainly: 2D image plane only, no depth, no identity
tracking across occlusion (same colour = same entity by declaration),
block matching is integer-pixel and texture-dependent (flat regions
match anywhere -> low SAD confidence is reported, not hidden), PCA
axis sign is arbitrary (normalised to +x half-plane), thresholds are
assumptions. Extraction measures; whether the measured motion is good
directing remains a human judgement.
"""

import math

# Assumption thresholds (not measured): a mask below MIN_MASK_PIXELS is
# treated as absent; block matches with mean SAD above this are flagged
# low-confidence instead of being silently trusted.
MIN_MASK_PIXELS = 4
BLOCK_SAD_WARN = 24.0


# ------------------------------------------------------------------ input

def read_ppm(path):
    """Read binary PPM (P6) or PGM (P5) into rows of (r, g, b)."""
    with open(path, "rb") as fh:
        data = fh.read()
    tokens, idx = [], 0
    while len(tokens) < 4:
        while idx < len(data) and chr(data[idx]) in " \t\r\n":
            idx += 1
        if data[idx:idx + 1] == b"#":
            while idx < len(data) and data[idx] != 0x0A:
                idx += 1
            continue
        start = idx
        while idx < len(data) and chr(data[idx]) not in " \t\r\n":
            idx += 1
        tokens.append(data[start:idx].decode("ascii"))
    idx += 1  # single whitespace after maxval
    magic, width, height, maxval = tokens[0], int(tokens[1]), int(tokens[2]), int(tokens[3])
    if magic not in ("P6", "P5") or maxval != 255:
        raise ValueError("only binary P6/P5 with maxval 255 supported")
    channels = 3 if magic == "P6" else 1
    raw = data[idx:idx + width * height * channels]
    if len(raw) < width * height * channels:
        raise ValueError("truncated image data")
    frame, pos = [], 0
    for _y in range(height):
        row = []
        for _x in range(width):
            if channels == 3:
                row.append((raw[pos], raw[pos + 1], raw[pos + 2]))
                pos += 3
            else:
                row.append((raw[pos], raw[pos], raw[pos]))
                pos += 1
        frame.append(row)
    return frame


def _rgb(pixel):
    if isinstance(pixel, (int, float)):
        return (pixel, pixel, pixel)
    return pixel


def mask_points(frame, color, tolerance=24):
    """Points whose colour is within tolerance (per-channel) of color."""
    points = []
    for y, row in enumerate(frame):
        for x, pixel in enumerate(row):
            r, g, b = _rgb(pixel)
            if (abs(r - color[0]) <= tolerance and abs(g - color[1]) <= tolerance
                    and abs(b - color[2]) <= tolerance):
                points.append((x, y))
    return points


# ------------------------------------------------------------- per-frame

def _pca_axis(points, centroid):
    """Principal axis of a point set: direction, eigenvalues, elongation."""
    n = len(points)
    sxx = sum((x - centroid[0]) ** 2 for x, _ in points) / n
    syy = sum((y - centroid[1]) ** 2 for _, y in points) / n
    sxy = sum((x - centroid[0]) * (y - centroid[1]) for x, y in points) / n
    trace, det = sxx + syy, sxx * syy - sxy * sxy
    disc = math.sqrt(max(0.0, (trace / 2) ** 2 - det))
    lam1, lam2 = trace / 2 + disc, trace / 2 - disc
    if abs(sxy) > 1e-12:
        vx, vy = lam1 - syy, sxy
    elif sxx >= syy:
        vx, vy = 1.0, 0.0
    else:
        vx, vy = 0.0, 1.0
    norm = math.hypot(vx, vy) or 1.0
    vx, vy = vx / norm, vy / norm
    if vx < 0 or (vx == 0 and vy < 0):  # sign is arbitrary; fix half-plane
        vx, vy = -vx, -vy
    return {
        "direction": (vx, vy),
        "eigenvalues": (lam1, lam2),
        "axis_lengths_px": (4 * math.sqrt(max(lam1, 0.0)),
                            4 * math.sqrt(max(lam2, 0.0))),
        "elongation": (math.sqrt(lam1 / lam2) if lam2 > 1e-12 else None),
    }


def extract_entity(frame, spec):
    """Measure one declared colour mask in one frame."""
    points = mask_points(frame, spec["color"], spec.get("tolerance", 24))
    if len(points) < MIN_MASK_PIXELS:
        return {"name": spec["name"], "present": False,
                "pixel_count": len(points),
                "reason": "mask absent or below minimum; not guessed"}
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    centroid = (sum(xs) / len(xs), sum(ys) / len(ys))
    bbox = (min(xs), min(ys), max(xs), max(ys))
    width, height = bbox[2] - bbox[0] + 1, bbox[3] - bbox[1] + 1
    # Face quad: origin + u (width) + v (height) in the z=0 plane;
    # normal = cross(u, v), area = |cross| (steel_parallel convention).
    u, v = (float(width), 0.0, 0.0), (0.0, float(height), 0.0)
    normal = (0.0, 0.0, u[0] * v[1])
    return {
        "name": spec["name"], "present": True, "pixel_count": len(points),
        "centroid": centroid, "bbox": bbox, "size_px": (width, height),
        "fill_ratio": len(points) / float(width * height),
        "skeleton_proxy": _pca_axis(points, centroid),
        "face": {"origin": (float(bbox[0]), float(bbox[1]), 0.0),
                 "u": u, "v": v, "normal": normal,
                 "area_px2": abs(normal[2])},
        "_points": points,
    }


def deformation(entity, reference):
    """Squash/stretch proxy: size and axis scale versus a reference."""
    if not entity["present"] or not reference["present"]:
        return {"available": False, "reason": "entity absent in a frame"}
    sx = entity["size_px"][0] / reference["size_px"][0]
    sy = entity["size_px"][1] / reference["size_px"][1]
    return {"available": True, "scale_vector": (sx, sy),
            "area_ratio": sx * sy,
            "squash": (sx / sy if sy else None)}


def mask_contact(a, b):
    """Minimum mask-point distance and overlap count (contact proxy)."""
    if not a["present"] or not b["present"]:
        return {"available": False, "reason": "entity absent"}
    set_b = set(b["_points"])
    overlap = sum(1 for p in a["_points"] if p in set_b)
    best = None
    for x1, y1 in a["_points"]:
        for x2, y2 in b["_points"]:
            d = math.hypot(x1 - x2, y1 - y2)
            if best is None or d < best:
                best = d
    return {"available": True, "min_distance_px": best,
            "overlap_px": overlap, "touching": best <= 1.0}


# --------------------------------------------------------------- temporal

def trajectory(entities_over_time, fps):
    """Centroid trajectory with velocity/acceleration vectors."""
    if fps <= 0:
        raise ValueError("fps must be positive")
    series, velocities, accelerations = [], [], []
    prev_v = None
    present = [e for e in entities_over_time if e["present"]]
    for i, entity in enumerate(entities_over_time):
        if not entity["present"]:
            series.append(None)
            continue
        series.append(entity["centroid"])
    points = [(i, e["centroid"]) for i, e in enumerate(entities_over_time)
              if e["present"]]
    for (i1, p1), (i2, p2) in zip(points, points[1:]):
        dt = (i2 - i1) / fps
        vel = ((p2[0] - p1[0]) / dt, (p2[1] - p1[1]) / dt)
        velocities.append({"frame": i2, "velocity_px_s": vel,
                           "speed_px_s": math.hypot(*vel),
                           "gap_frames": i2 - i1 - 1})
        if prev_v is not None:
            accelerations.append({
                "frame": i2,
                "acceleration_px_s2": ((vel[0] - prev_v[0]) * fps / (i2 - i1),
                                       (vel[1] - prev_v[1]) * fps / (i2 - i1))})
        prev_v = vel
    path = sum(math.hypot(p2[0] - p1[0], p2[1] - p1[1])
               for (_, p1), (_, p2) in zip(points, points[1:]))
    return {"centroids": series, "velocities": velocities,
            "accelerations": accelerations, "path_length_px": path,
            "present_frames": len(present),
            "total_frames": len(entities_over_time)}


def _gray(frame):
    return [[sum(_rgb(p)) / 3.0 for p in row] for row in frame]


def block_motion_vectors(frame_a, frame_b, block=8, search=4):
    """Integer block-matching motion vectors between two frames.

    Each block of frame_b is matched in frame_a within +-search px;
    the vector points from the block's position in a to its position
    in b. Flat/textureless blocks match anywhere: their mean SAD is
    reported and flagged, not hidden.
    """
    height, width = len(frame_b), len(frame_b[0])
    if len(frame_a) != height or len(frame_a[0]) != width:
        raise ValueError("frame size mismatch")
    ga, gb = _gray(frame_a), _gray(frame_b)
    vectors = []
    for by in range(0, height - block + 1, block):
        for bx in range(0, width - block + 1, block):
            best = None
            for dy in range(-search, search + 1):
                for dx in range(-search, search + 1):
                    ax, ay = bx - dx, by - dy
                    if ax < 0 or ay < 0 or ax + block > width or ay + block > height:
                        continue
                    sad = 0.0
                    for y in range(block):
                        row_a, row_b = ga[ay + y], gb[by + y]
                        for x in range(block):
                            sad += abs(row_b[bx + x] - row_a[ax + x])
                    mean_sad = sad / (block * block)
                    if best is None or mean_sad < best[0]:
                        best = (mean_sad, dx, dy)
            mean_sad, dx, dy = best
            vectors.append({"block": (bx, by), "vector_px": (dx, dy),
                            "mean_sad": mean_sad,
                            "low_confidence": mean_sad > BLOCK_SAD_WARN})
    moving = [v for v in vectors if v["vector_px"] != (0, 0)]
    return {"vectors": vectors, "moving_blocks": len(moving),
            "total_blocks": len(vectors)}


def extract_video(frames, specs, fps=24.0, trace_id=None):
    """Full extraction: per-entity structure + trajectory + contacts."""
    per_entity = {spec["name"]: [] for spec in specs}
    for frame in frames:
        for spec in specs:
            per_entity[spec["name"]].append(extract_entity(frame, spec))
    entities = {}
    for name, series in per_entity.items():
        reference = next((e for e in series if e["present"]), None)
        entities[name] = {
            "frames": [{k: v for k, v in e.items() if k != "_points"}
                       for e in series],
            "deformation_vs_first": [
                deformation(e, reference) if reference else
                {"available": False, "reason": "never present"}
                for e in series],
            "trajectory": trajectory(series, fps),
        }
    contacts = {}
    names = [spec["name"] for spec in specs]
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            contacts["%s|%s" % (a, b)] = [
                mask_contact(ea, eb)
                for ea, eb in zip(per_entity[a], per_entity[b])]
    motion = [block_motion_vectors(frames[i], frames[i + 1])
              for i in range(len(frames) - 1)]
    result = {
        "schema": "video-extract/1",
        "fps": fps, "frame_count": len(frames),
        "entities": entities, "contacts": contacts,
        "block_motion": motion,
        "limits": [
            "colour-mask proxy: no semantic recognition of people/objects",
            "2D image plane only; no depth, no occlusion identity tracking",
            "block matching is integer-pixel and texture-dependent",
            "PCA axis sign normalised; elongation is shape, not anatomy",
        ],
    }
    if trace_id is not None:
        result["trace_id"] = trace_id
    return result
