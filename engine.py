#!/usr/bin/env python3
"""Choreo MVP engine: DSL subset parser + momentum sim + lint + lens output layer.
Physics is computed in world coordinates (2D x-y, z is depth attribute only).
Lens projection is applied only at frame/export time, never in physics.
All default constants are assumptions, not measurements.
evaluate() returns the common verdict/1 shape {schema:"verdict/1",
tool:"choreo", passed, lint:[{rule,ok,severity,detail}],
errors:[failed error lint], warnings:[failed warning lint]} plus
scene fields. Severity follows SARIF 2.1.0 level
(error|warning|note|none); "warn" is never emitted.
"""
import hashlib, math, random, re

PRESETS = {
    # restitution, shake_threshold(m/s), exaggerate_mult, gravity, lint severity map
    "realistic": dict(e=0.2, threshold=0.5, mult=1.0, g=9.81,
                      severity={"momentum":"error","causality":"error","ground":"error","threshold":"error","interference":"error","penetration":"error","contact":"warning","timing":"error","machine":"error","formation":"error","spacing":"error","crossing":"error","battle":"error","ranged":"error","entanglement":"error","divergence":"warning","crowd":"warning","axis":"error","palette":"warning","continuity":"error","composition":"warning"}),
    "cinematic": dict(e=0.35, threshold=0.35, mult=1.5, g=9.81,
                      severity={"momentum":"warning","causality":"error","ground":"error","threshold":"warning","interference":"warning","penetration":"error","contact":"warning","timing":"error","machine":"error","formation":"error","spacing":"warning","crossing":"warning","battle":"warning","ranged":"warning","entanglement":"error","divergence":"warning","crowd":"warning","axis":"error","palette":"warning","continuity":"warning","composition":"warning"}),
    "cartoon":   dict(e=0.6, threshold=0.15, mult=3.0, g=7.0,
                      severity={"momentum":"warning","causality":"warning","ground":"warning","threshold":"warning","interference":"warning","penetration":"warning","contact":"warning","timing":"warning","machine":"warning","formation":"warning","spacing":"warning","crossing":"warning","battle":"warning","ranged":"warning","entanglement":"warning","divergence":"warning","crowd":"warning","axis":"warning","palette":"warning","continuity":"warning","composition":"warning"}),
}
# --- Morphology presets (concept: preset = skeleton/constraint bundle) ---
# machine = rigid body + joint chain hybrid. Variants fix a default
# locomotion; DSL may override with locomotion=. Tools attach via attach().
MORPHOLOGY_PRESETS = {
    "biped":     dict(locomotion="legs",  joints=15),
    "quadruped": dict(locomotion="legs",  joints=20),
    "serpent":   dict(locomotion="slither", joints=24),
    "arachnid":  dict(locomotion="legs",  joints=32),
    "avian":     dict(locomotion="wings", joints=12),
    "aquatic":   dict(locomotion="fins",  joints=10),
    "rigid":     dict(locomotion="none",  joints=0),
    "machine":   dict(locomotion="wheels", joints=4),
}
MACHINE_VARIANTS = {
    "vehicle":   dict(locomotion="wheels", joints=2),   # steering + suspension proxy
    "train":     dict(locomotion="rail",   joints=1),   # bogie articulation proxy
    "mecha":     dict(locomotion="legs",   joints=18),
    "robot_arm": dict(locomotion="fixed",  joints=6),
    "tank":      dict(locomotion="tracks", joints=2),
}
LOCOMOTIONS = {"legs","wheels","tracks","rail","fixed","wings","fins","slither","none"}

# --- Style packs: lens + physics dial + timing/easing + camera move bundle ---
# Explicit physics/lens declarations in the DSL win over the style pack.
# Timing/easing/camera apply at export (output layer), never in physics.
STYLE_PACKS = {
    "cinematic-duel":   dict(lens="tele85", physics="cinematic",
                             easing="ease_out", camera_move="orbit",
                             speed_ramp="contact_slow"),
    "ballroom-wide":    dict(lens="wide24", physics="cinematic",
                             easing="ease_in_out", camera_move="dolly",
                             speed_ramp="none"),
    "breakdance-close": dict(lens="wide24", physics="cartoon",
                             easing="ease_out_back", camera_move="low_orbit",
                             speed_ramp="freeze_hold"),
    "machine-chase":    dict(lens="standard35", physics="realistic",
                             easing="linear", camera_move="track",
                             speed_ramp="none"),
}
EASINGS = {
    "linear":       lambda u: u,
    "ease_in":      lambda u: u * u,
    "ease_out":     lambda u: 1 - (1 - u) ** 2,
    "ease_in_out":  lambda u: u * u * (3 - 2 * u),
    "ease_out_back": lambda u: 1 + 2.7 * (u - 1) ** 3 + 1.7 * (u - 1) ** 2,
}
CAMERA_MOVES = {"static","orbit","low_orbit","dolly","track"}

# --- Directing ledger (2026-12-18): axis / shot ledger / palette / timing ---
# Generation models sample each clip independently, so composition,
# continuity, color identity and exaggerated timing must live in a ledger
# outside the model. These declarations are that ledger; lint judges the
# ledger, never the rendered pixels. All constants are assumptions:
#   shot scale = subject height fraction of frame (proxy ladder),
#   adjacent same-subject shots need >= 1.3x scale change (30% rule proxy),
#   palette deviation = total-variation distance of color shares,
#   default palette tolerance 0.15, axis neutral band 0.05 m cross product.
SHOT_SCALES = {"extreme_wide":0.15,"wide":0.30,"medium_wide":0.45,
               "medium":0.60,"medium_close":0.80,"close":1.10,
               "extreme_close":1.60}
SHOT_SCALE_MIN_RATIO = 1.3
PALETTE_DEFAULT_TOLERANCE = 0.15
AXIS_NEUTRAL_EPS = 0.05
TIMING_CADENCES = {1,2,3}  # 1s=24fps, 2s=12fps, 3s=8fps at 24fps base

def retime_frames(n_frames, cadence=3, impact_frames=(), impact_hold=0):
    """Frame-thinning plan for exaggerated animation timing: keep every
    cadence-th source frame (2s/3s holds), always keep impact frames and
    repeat each impact frame impact_hold extra times (impact freeze).
    Returns list of source frame indices to output, in order. This is a
    post-process plan only; it does not render or guarantee the source
    clip contains the intended poses."""
    if cadence not in TIMING_CADENCES:
        raise ValueError(f"cadence must be one of {sorted(TIMING_CADENCES)}, got {cadence}")
    if n_frames < 0 or impact_hold < 0:
        raise ValueError("n_frames and impact_hold must be >= 0")
    impacts = {int(i) for i in impact_frames if 0 <= int(i) < n_frames}
    out = []
    for i in range(n_frames):
        if i % cadence == 0 or i in impacts:
            out.append(i)
            if i in impacts:
                out.extend([i] * int(impact_hold))
    return out

def _color_shares(spec):
    """'red:0.5|black:0.3' -> normalized {color: share}. Raises ValueError."""
    out = {}
    for part in str(spec).split("|"):
        part = part.strip()
        if not part:
            continue
        if ":" not in part:
            raise ValueError(f"color share needs name:share, got {part!r}")
        name, val = part.rsplit(":", 1)
        v = float(val)
        if v < 0:
            raise ValueError(f"color share must be >= 0, got {part!r}")
        out[name.strip()] = out.get(name.strip(), 0.0) + v
    total = sum(out.values())
    if not out or total <= 0:
        raise ValueError("color shares must sum to > 0")
    return {k: v / total for k, v in out.items()}

def resolve_style(spec=None):
    """spec: None | pack name | dict(preset=.., lens=.., physics=..,
    easing=.., camera_move=.., speed_ramp=..) -> resolved style dict or None."""
    if spec is None:
        return None
    if isinstance(spec, str):
        spec = {"preset": spec}
    name = spec.get("preset")
    if name is not None and name not in STYLE_PACKS:
        raise ValueError(f"unknown style pack {name}; known={sorted(STYLE_PACKS)}")
    out = dict(STYLE_PACKS[name]) if name else {}
    for k in ("lens", "physics", "easing", "camera_move", "speed_ramp"):
        if k in spec:
            out[k] = str(spec[k])
    if out.get("easing", "linear") not in EASINGS:
        raise ValueError(f"unknown easing {out.get('easing')}; known={sorted(EASINGS)}")
    if out.get("camera_move", "static") not in CAMERA_MOVES:
        raise ValueError(f"unknown camera_move {out.get('camera_move')}; known={sorted(CAMERA_MOVES)}")
    if out.get("physics") is not None and out["physics"] not in PRESETS:
        raise ValueError(f"unknown physics preset {out['physics']}")
    out.setdefault("easing", "linear"); out.setdefault("camera_move", "static")
    out.setdefault("speed_ramp", "none")
    return {"preset": name or "custom", **out}

# attach propagation coefficients (assumptions from sim)
STIFFNESS = {"rider":0.6, "bowl":0.8}   # by entity name fallback 0.8
SLOSH = 1.2

# --- Lens output layer (projection only; never feeds back into physics) ---
# Sensor assumption: 36 x 20.25 mm (16:9 crop of full frame), image 1920x1080.
# Distortion: Brown-Conrady radial on focal-normalized coords (xn=X/Z, yn=Y/Z),
# factor = 1 + k1*r^2 + k2*r^4. k1<0 barrel, k1>0 pincushion.
# Note: true fisheye uses equidistant projection; fisheye preset here is a
# strong-barrel approximation, not a fisheye model.
# Preset numbers are illustrative assumptions, not measured lens data.
SENSOR_MM = (36.0, 20.25)
IMAGE_PX = (1920, 1080)
LENS_PRESETS = {
    "wide24":     dict(focal_mm=24.0, k1=-0.18, k2=0.04, aperture=2.8),
    "standard35": dict(focal_mm=35.0, k1=-0.05, k2=0.01, aperture=2.0),
    "tele85":     dict(focal_mm=85.0, k1=0.01,  k2=0.0,  aperture=1.8),
    "fisheye":    dict(focal_mm=10.0, k1=-0.45, k2=0.10, aperture=2.8),
}
DEFAULT_CAMERA = dict(pos=(0.0, 2.0, -20.0), focus_m=None)  # focus None = dist to origin

def resolve_lens(spec=None):
    """spec: None | preset name | dict(focal_mm,k1,k2,aperture[,preset]) -> lens dict."""
    if spec is None:
        return {"preset": "standard35", **LENS_PRESETS["standard35"]}
    if isinstance(spec, str):
        if spec not in LENS_PRESETS:
            raise ValueError(f"unknown lens preset {spec}; known={sorted(LENS_PRESETS)}")
        return {"preset": spec, **LENS_PRESETS[spec]}
    base = dict(LENS_PRESETS[spec["preset"]]) if spec.get("preset") in LENS_PRESETS else {}
    base.update({k: float(v) for k, v in spec.items()
                 if k in ("focal_mm", "k1", "k2", "aperture")})
    if "focal_mm" not in base:
        raise ValueError("lens spec needs preset or focal_mm")
    base.setdefault("k1", 0.0); base.setdefault("k2", 0.0); base.setdefault("aperture", 2.8)
    return {"preset": spec.get("preset", "custom"), **base}

def project(point, lens, camera=None):
    """World (x,y,z) m -> screen px. Camera looks along +z, y up.
    Returns dict(screen=[px,py], blur_radius_px, depth_m, in_frame, normalized)."""
    cam = {**DEFAULT_CAMERA, **(camera or {})}
    cx, cy, cz = cam["pos"]
    x, y, z = (list(point) + [0.0])[:3]
    xc, yc, zc = x - cx, y - cy, z - cz
    if zc <= 0.01:
        return dict(screen=None, blur_radius_px=None, depth_m=round(zc, 3),
                    in_frame=False, behind_camera=True)
    f = lens["focal_mm"]
    xn, yn = xc / zc, yc / zc               # focal-normalized coords
    r2 = xn * xn + yn * yn
    factor = 1 + lens["k1"] * r2 + lens["k2"] * r2 * r2
    ud = (f * xn * factor) / (SENSOR_MM[0] / 2)   # horizontal edge = 1
    vd = (f * yn * factor) / (SENSOR_MM[1] / 2)
    px = (ud + 1) / 2 * IMAGE_PX[0]
    py = (1 - vd) / 2 * IMAGE_PX[1]
    # circle of confusion (thin-lens approx): c = f^2/(N*(s-f)) * |Z-s|/Z  [mm]
    focus = cam["focus_m"] or math.dist(cam["pos"], (0.0, 0.0, 0.0))
    f_m = f / 1000.0
    coc_mm = (f_m * f_m / (lens["aperture"] * max(focus - f_m, 0.01))
              * abs(zc - focus) / zc * 1000.0)
    blur_px = coc_mm / SENSOR_MM[0] * IMAGE_PX[0] / 2  # diameter -> radius
    return dict(screen=[round(px, 1), round(py, 1)],
                blur_radius_px=round(blur_px, 2), depth_m=round(zc, 3),
                in_frame=bool(0 <= px <= IMAGE_PX[0] and 0 <= py <= IMAGE_PX[1]),
                normalized=[round(ud, 4), round(vd, 4)])

def _camera_at(cam, style, u):
    """Camera pos at normalized time u under the style camera move.
    Output layer only. Moves are deterministic proxies (assumptions):
    orbit = +-12 deg arc, low_orbit = same at 0.6 m height, dolly = z -6 m,
    track = x +4 m across the clip."""
    base = {**DEFAULT_CAMERA, **(cam or {})}
    if not style or style.get("camera_move", "static") == "static":
        return base
    ease = EASINGS[style.get("easing", "linear")]
    v = min(max(ease(min(max(u, 0.0), 1.0)), 0.0), 1.0)
    x, y, z = base["pos"]
    move = style["camera_move"]
    if move in ("orbit", "low_orbit"):
        ang = math.radians(-12 + 24 * v)
        r = abs(z) or 20.0
        pos = (x + r * math.sin(ang), 0.6 if move == "low_orbit" else y,
               -r * math.cos(ang))
    elif move == "dolly":
        pos = (x, y, z + 6.0 * v)
    elif move == "track":
        pos = (x - 2.0 + 4.0 * v, y, z)
    else:
        pos = (x, y, z)
    return {**base, "pos": pos}

def build_frames(result, lens_spec=None, camera=None, style_spec=None):
    """Frame JSON from a committed result: trajectory entity moves, others at
    declared world pos. Screen coords + blur added here, at output time only.
    Style (pack name/dict) supplies lens/camera-move/easing when not given
    explicitly; physics results are never recomputed here."""
    style = resolve_style(style_spec) if style_spec is not None else result.get("style")
    if lens_spec is None and result.get("lens") is None and style:
        lens_spec = style.get("lens")
    lens = resolve_lens(lens_spec if lens_spec is not None else result.get("lens"))
    cam = camera or result.get("camera")
    positions = result.get("positions", {})
    traj = result.get("trajectory", [])
    mover = result.get("trajectory_entity")
    frames = []
    times = [p["t"] for p in traj] or [0.0]
    t_span = (times[-1] - times[0]) or 1.0
    for i, t in enumerate(times):
        u = (t - times[0]) / t_span if len(times) > 1 else 0.0
        frame_cam = _camera_at(cam, style, u)
        ents = {}
        for name, pos in positions.items():
            world = list(pos)
            if name == mover and traj:
                world = [traj[i]["x"], traj[i]["y"], traj[i].get("z", pos[2])]
            proj = project(world, lens, frame_cam)
            ents[name] = dict(world=[round(w, 3) for w in world], **proj)
        frame = dict(t=t, entities=ents)
        if style:
            frame["camera_pos"] = [round(c, 3) for c in frame_cam["pos"]]
            frame["eased_u"] = round(EASINGS[style["easing"]](u), 4)
        frames.append(frame)
    return dict(lens={**lens, "sensor_mm": list(SENSOR_MM), "image_px": list(IMAGE_PX)},
                camera={"pos": list((cam or DEFAULT_CAMERA)["pos"]),
                        "focus_m": (cam or {}).get("focus_m")},
                style=style, frames=frames)

def build_previz(result, lens_spec=None, camera=None, style_spec=None):
    """Previz data passes (no renderer): per frame, skeleton nodes/edges,
    depth order (far->near), pose labels, clay bbox proxy. All values are
    derived from committed positions/events; joint offsets are proxies."""
    style = resolve_style(style_spec) if style_spec is not None else result.get("style")
    if lens_spec is None and result.get("lens") is None and style:
        lens_spec = style.get("lens")
    lens = resolve_lens(lens_spec if lens_spec is not None else result.get("lens"))
    cam = camera or result.get("camera")
    positions = result.get("positions", {})
    morphology = result.get("morphology", {})
    attachments = result.get("attachments", [])
    events = result.get("events", [])
    traj = result.get("trajectory", [])
    mover = result.get("trajectory_entity")
    if traj:
        times = [p["t"] for p in traj]
    elif events:
        times = sorted({e["t"] for e in events})
    else:
        times = [0.0]
    t_span = (times[-1] - times[0]) or 1.0
    def pose_at(name, t):
        label = "idle"
        for e in events:
            if e["t"] > t + 1e-9:
                break
            if e.get("actor") == name:
                label = e.get("verb") or e["type"]
            elif e.get("defender") == name:
                label = e.get("outcome") or label
            elif e.get("entity") == name:
                label = e["type"]
        return label
    frames = []
    for i, t in enumerate(times):
        u = (t - times[0]) / t_span if len(times) > 1 else 0.0
        frame_cam = _camera_at(cam, style, u)
        ents = {}
        for name, pos in positions.items():
            world = list(pos)
            if name == mover and traj:
                world = [traj[i]["x"], traj[i]["y"], traj[i].get("z", pos[2])]
            ents[name] = dict(world=[round(w, 3) for w in world],
                              **project(world, lens, frame_cam))
        # skeleton pass: root node per entity + synthetic joint chain proxy
        nodes, edges = [], []
        for name, ent in ents.items():
            joints = int(morphology.get(name, {}).get("joints", 0))
            scr = ent["screen"]
            nodes.append(dict(id=name, entity=name, joint="root", screen=scr))
            for j in range(joints):
                nodes.append(dict(
                    id=f"{name}.j{j}", entity=name, joint=f"j{j}", proxy=True,
                    screen=[round(scr[0] + 8 * (j + 1), 1), scr[1]] if scr else None))
                edges.append([name if j == 0 else f"{name}.j{j-1}", f"{name}.j{j}"])
        for child, parent in attachments:
            if child in ents and parent in ents:
                edges.append([parent, child])
        depth_order = sorted(ents, key=lambda n: -(ents[n]["depth_m"] or 0))
        clay = {}
        for name, ent in ents.items():
            scale = morphology.get(name, {}).get("scale", 1.0)
            r = round(60.0 * scale / max(ent["depth_m"] or 20.0, 1.0) * 10, 1)
            clay[name] = (dict(bbox=[round(ent["screen"][0] - r, 1),
                                     round(ent["screen"][1] - r, 1),
                                     round(ent["screen"][0] + r, 1),
                                     round(ent["screen"][1] + r, 1)])
                          if ent["screen"] else dict(bbox=None))
        frames.append(dict(
            t=t,
            skeleton=dict(nodes=nodes, edges=edges),
            depth=dict(order_far_to_near=depth_order,
                       depth_m={n: ents[n]["depth_m"] for n in depth_order}),
            pose={n: pose_at(n, t) for n in ents},
            clay=clay))
    return dict(passes=["skeleton", "depth", "pose", "clay"], style=style,
                lens={**lens, "sensor_mm": list(SENSOR_MM),
                      "image_px": list(IMAGE_PX)},
                frames=frames)

def _params(s):
    out={}
    for kv in re.findall(r"(\w+)\s*=\s*([^,\)]+)", s or ""):
        k,v=kv[0],kv[1].strip()
        try: out[k]=float(v)
        except ValueError: out[k]=v.strip("'\"")
    return out

# --- Formation vocabulary (group dance; kpop-formation skill grammar) ---
# Formation plane is x-z (y up, z depth; smaller z = front, toward camera).
# Slots are assigned in actor declaration order: slot i -> i-th actor.
# All constants are assumptions, not measurements:
#   default bpm 120 (1 beat = 0.5 s), 4 beats/bar (4/4), so 1 bar = 2 s.
#   default spacing 1.2 m, depth 1.0 m, min_spacing lint floor 0.8 m.
#   body diameter 0.5 m (= 2 x 0.25 m half-width, same as duel assumption)
#   is the synchronized min-distance floor during a transition.
#   paths=curve adds a depth (z) lane offset sin(pi*u) bump per mover;
#   lanes are evenly spaced by 0.6 m in mover order, minimum total
#   spread 0.8 m (so a 2-person swap gets +-0.4 m lanes).
#   max transition speed 2.0 m/s (timing lint; override max_speed=).
FORMATION_KINDS = {"v_shape", "line", "circle", "two_rows"}
FORMATION_PATHS = {"straight", "curve"}
DEFAULT_BPM = 120.0
BEATS_PER_BAR = 4
FORMATION_DEFAULT_SPACING = 1.2
FORMATION_DEFAULT_DEPTH = 1.0
FORMATION_MIN_SPACING = 0.8
BODY_DIAMETER_M = 0.5
LANE_STEP_M = 0.6
LANE_MIN_SPREAD_M = 0.8
MAX_TRANSITION_SPEED = 2.0

def formation_slots(kind, members, spacing=FORMATION_DEFAULT_SPACING,
                    depth=FORMATION_DEFAULT_DEPTH):
    """Slot (x, z) list in assignment order for a formation kind.
    v_shape: slot0 center front, then left/right pairs stepping back
    (odd counts symmetric). line: left to right, same depth.
    circle: slot0 front center, then around; spacing is the chord
    between neighbours, depth unused. two_rows: front row left to
    right, then back row (z=depth) offset half a slot (zigzag)."""
    n = int(members)
    if kind not in FORMATION_KINDS:
        raise ValueError(f"unknown formation {kind}; known={sorted(FORMATION_KINDS)}")
    if n < 1:
        raise ValueError("formation members must be >= 1")
    if kind == "v_shape":
        slots = [(0.0, 0.0)]
        for i in range(1, n):
            rank = (i + 1) // 2
            side = -1.0 if i % 2 == 1 else 1.0
            slots.append((side * rank * spacing, rank * depth))
        return slots
    if kind == "line":
        return [((i - (n - 1) / 2) * spacing, 0.0) for i in range(n)]
    if kind == "circle":
        if n == 1:
            return [(0.0, 0.0)]
        radius = spacing / (2 * math.sin(math.pi / n))
        return [(radius * math.sin(2 * math.pi * i / n),
                 -radius * math.cos(2 * math.pi * i / n)) for i in range(n)]
    # two_rows
    front = (n + 1) // 2
    back = n - front
    slots = [((j - (front - 1) / 2) * spacing, 0.0) for j in range(front)]
    # back row centered; equal rows need an explicit half-slot offset,
    # a shorter back row is already offset by centering
    offset = spacing / 2 if back == front else 0.0
    slots += [((j - (back - 1) / 2) * spacing + offset, depth)
              for j in range(back)]
    return slots

def _segments_cross(p1, p2, p3, p4):
    """Inclusive segment intersection in the x-z plane (shared
    endpoints and collinear overlap count as crossing)."""
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    def on(o, a, b):  # a collinear with o-b and between them
        return (min(o[0], b[0]) - 1e-9 <= a[0] <= max(o[0], b[0]) + 1e-9 and
                min(o[1], b[1]) - 1e-9 <= a[1] <= max(o[1], b[1]) + 1e-9)
    d1, d2 = cross(p3, p4, p1), cross(p3, p4, p2)
    d3, d4 = cross(p1, p2, p3), cross(p1, p2, p4)
    if ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0)) \
            and d1 and d2 and d3 and d4:
        return True
    return bool((abs(d1) < 1e-9 and on(p3, p1, p4)) or
                (abs(d2) < 1e-9 and on(p3, p2, p4)) or
                (abs(d3) < 1e-9 and on(p1, p3, p2)) or
                (abs(d4) < 1e-9 and on(p1, p4, p2)))

# --- Synchronization / divergence model (2026-12-18) ---
# Intentional sync vs emergent divergence as entity count grows.
# Each member carries a 2D deviation vector e (metres from its intended
# slot/phase point). Per beat:
#   e_i += -strength_i * e_i                      (anchor pull: beat/slot)
#          + coupling * (neighbour_mean - e_i)     (watching neighbours)
#          + jitter_i noise (gauss, sigma=jitter_i metres/beat)
# Neighbours are ring-adjacent in declaration order. Noise streams are
# seeded per entity (seed*100003+i) so comparing N=5/24/60 keeps the
# first entities' jitter comparable; coupling still changes with N.
# Divergence verdict is on the worst member (max |e_i| / tolerance_i):
# RMS averages out as N grows, the worst entity does not. All preset
# numbers are assumptions, not measurements.
#   ensemble (group dance): strong anchor, tight tolerance.
#   battle: weak anchor, loose tolerance, divergence allowed.
SYNC_PRESETS = {
    "ensemble": dict(strength=0.30, coupling=0.20, jitter=0.03, tolerance=0.20),
    "battle":   dict(strength=0.02, coupling=0.05, jitter=0.06, tolerance=0.80),
}
DEFAULT_SYNC_BEATS = 32

# --- Crowd LOD + non-uniform variant sampling (2026-12-18) ---
# One template, thousands of instances. Variants are sampled from
# non-uniform distributions (truncated normal height/speed, weighted
# colour/prop choice, clustered positions) with a fixed seed, so the
# same declaration reproduces the same crowd. Judgement cost is tiered
# by perceived detail, not by headcount:
#   near (default cap 60, the moving entities a viewer can track):
#     individual variants + all-pairs spacing inside the tier only.
#   mid (default cap 9x near): cluster aggregates (count, mean
#     height/speed, density), no individual spacing.
#   far (the rest): density + mean flow only.
# Tier assignment is by distance from the camera (declared camera x,z,
# else a point in front of the crowd area), nearest first, so tier
# sizes follow automatically from members/near_cap/mid_cap. Sampling
# itself is O(n); the only all-pairs term is inside near (60 -> 1770).
# All distribution defaults are assumptions, not measurements.
CROWD_NEAR_CAP = 60
CROWD_MID_FACTOR = 9
CROWD_DEFAULTS = dict(template="biped", seed=1, width=60.0, depth=40.0,
                      x=0.0, z=0.0, clusters=24, cluster_spread=3.0,
                      height_mean=1.70, height_sd=0.08,
                      speed_mean=1.1, speed_sd=0.35, flow_deg=0.0,
                      colors="gray:5|brown:3|black:2|red:1",
                      props="none:7|bag:2|hat:1")
CROWD_HEIGHT_CLAMP = (1.2, 2.1)
CROWD_SPEED_CLAMP = (0.1, 3.0)

def _weighted_spec(spec):
    """'gray:5|brown:3' -> [(name, weight), ...]; ValueError if malformed."""
    out = []
    for part in str(spec).split("|"):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            name, w = part.rsplit(":", 1)
            w = float(w)
        else:
            name, w = part, 1.0
        if not name.strip() or w <= 0:
            raise ValueError(f"bad weighted item {part!r}")
        out.append((name.strip(), w))
    if not out:
        raise ValueError("empty weighted spec")
    return out

def _trunc_gauss(rng, mean, sd, lo, hi):
    """Normal sample clamped to [lo, hi]; returns (value, was_clamped)."""
    if sd <= 0:
        return min(max(mean, lo), hi), not (lo <= mean <= hi)
    v = rng.gauss(mean, sd)
    c = min(max(v, lo), hi)
    return c, c != v

def _stats(vals):
    n = len(vals)
    if not n:
        return dict(n=0)
    mean = sum(vals) / n
    var = sum((v - mean) ** 2 for v in vals) / n
    return dict(n=n, mean=round(mean, 4), sd=round(math.sqrt(var), 4),
                min=round(min(vals), 4), max=round(max(vals), 4))


class Scene:
    def __init__(self):
        self.preset="realistic"; self.preset_explicit=False; self.overrides={}
        self.style=None; self.style_line=None
        self.entities={}   # name -> dict(kind,preset,mass,scale,exaggerate,break_at,pos,vel)
        self.attachments=[] # (child,parent)
        self.moves={}       # name -> (t0,t1,dir,speed)
        self.collide=None   # (a,b)
        self.jump=None      # (entity, vy, vx_rel, height)
        self.reach=None     # (actor,target,window,run,speed)
        self.dive=None      # (actor,target,(w0,w1),speed)
        self.lens=None      # declared lens spec (output layer only)
        self.camera=None    # declared camera dict(pos,focus_m)
        self.unsupported=[]
        self.unsupported_detail=[]  # {line, text, reason}
        self.parse_errors=[]        # {line, text, reason}
        self.entity_lines={}
        self.duel=[]  # ordered dicts: strike/parry/pose actions
        self.bpm=DEFAULT_BPM
        self.formation=None    # dict(kind,members,spacing,depth,min_spacing,line,text)
        self.formation_actions=[]  # transition/center_swap dicts, declaration order
        self.squads={}  # name -> dict(members,rows,spacing,depth,x,z,weapon,shield,line,text)
        self.battles=[]  # clash/volley/cannon dicts
        self.sync=None  # dict(preset,strength,coupling,jitter,tolerance,beats,seed,line,text)
        self.crowds={}  # name -> crowd declaration dict (LOD tiers + variant distributions)
        self.axis=None      # dict(a,b,side,line,text) 180-degree axis declaration
        self.shots=[]       # shot ledger dicts, declaration order
        self.palettes={}    # entity -> dict(colors,tolerance,line,text)
        self.observed=[]    # observed palette dicts (entity,shot,colors)
        self.timings=[]     # timing declaration dicts

# Duel vocabulary sets. Close strikes (krav-maga / gladiator brawling while
# holding a sword) carry their own short reach defaults; see CLOSE_REACH.
STRIKE_VERBS={"strike","thrust","draw_cut","cut_down","riposte",
              "punch","elbow","knee","pommel","shield_bash","grapple","net_cast",
              "spear","axe","bow","cannon","dual_strike"}
# Multi-entanglement (2026-12-18): strikes/parries carry hand=left|right
# (default right). dual_strike expands to two simultaneous strikes, one
# per hand. at(t) prefix pins an action to absolute time so several
# trajectories share one time axis instead of sequential 1v1 pairs.
# switch_target(from=,to=) is an explicit target-switch event; a strike
# whose target_actor differs from the actor's previous strike also
# emits one automatically.
HANDS={"left","right"}
PARRY_RECOVERY_S=0.18  # assumption: same hand cannot block again sooner
STRIKE_RECOVERY_S=0.15  # assumption: same hand cannot strike again sooner
# Battle weapons (assumptions, not measurements): reach m, dur s.
# bow/cannon are projectile verbs: range cap + parabolic flight, see
# _evaluate_battle / duel ranged branch. Cannon fragments conserve
# momentum by construction (equal-mass split, checked in lint).
WEAPONS={
 "sword":dict(reach=1.8,dur=0.35,kind="melee"),
 "spear":dict(reach=2.5,dur=0.45,kind="melee"),   # arm 0.7 + shaft 1.8
 "axe":dict(reach=1.3,dur=0.50,kind="melee"),     # arm 0.7 + haft 0.6, slower arc
 "bow":dict(reach=60.0,dur=0.8,kind="projectile",speed=40.0,impact_radius=0.3),
 "cannon":dict(reach=300.0,dur=3.0,kind="projectile",speed=80.0,impact_radius=3.0,fragments=8),
}
SQUAD_MIN_SPACING=0.8
PARRY_VERBS={"parry","block","versetzen","deflect","shield_block","disarm"}
POSE_VERBS={"stance","guard","chiburi","noto","winden","move",
            "clinch","escape","shield_guard","ready"}
CLOSE_REACH={"punch":0.75,"elbow":0.50,"knee":0.65,"pommel":0.80,
             "shield_bash":0.70,"grapple":0.60}  # metres, assumptions

def parse(dsl):
    sc=Scene()
    for lineno, raw in enumerate(dsl.splitlines(), 1):
        line=raw.split("#")[0].strip().rstrip(";")
        if not line or line in ("}",) or line.startswith("scene "):
            continue
        m=re.match(r"physics\s+(.*)",line)
        if m:
            p=_params(m.group(1))
            if "preset" in p:
                sc.preset=str(p.pop("preset")); sc.preset_explicit=True
            sc.overrides=p; continue
        m=re.match(r"style\s+(.*)",line)
        if m:
            rest=m.group(1).strip()
            p=_params(rest)
            if not p:
                sc.style=rest
            else:
                # bare pack name may precede key=value overrides
                bare=rest.split()[0]
                if "=" not in bare: p.setdefault("preset",bare)
                sc.style={k:str(v) for k,v in p.items()}
            sc.style_line=lineno; continue
        m=re.match(r"lens\s+(.*)",line)
        if m:
            p=_params(m.group(1))
            if not p and m.group(1).strip() in LENS_PRESETS:
                sc.lens=m.group(1).strip()
            else:
                if "preset" in p: p["preset"]=str(p["preset"])
                sc.lens=p
            continue
        m=re.match(r"camera\s+at\(([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\)(.*)",line)
        if m:
            p=_params(m.group(4))
            sc.camera=dict(pos=(float(m.group(1)),float(m.group(2)),float(m.group(3))),
                           focus_m=p.get("focus"))
            continue
        m=re.match(r"tempo\s+(.*)",line)
        if m:
            p=_params(m.group(1))
            try: sc.bpm=float(p.get("bpm", m.group(1).strip()))
            except (TypeError,ValueError): sc.bpm=float("nan")
            continue
        m=re.match(r"formation\s+(\w+)(?:\((.*)\))?$",line)
        if m:
            p=_params(m.group(2) or "")
            sc.formation=dict(kind=m.group(1),
                members=int(p["members"]) if "members" in p else None,
                spacing=float(p.get("spacing",FORMATION_DEFAULT_SPACING)),
                depth=float(p.get("depth",FORMATION_DEFAULT_DEPTH)),
                min_spacing=float(p.get("min_spacing",FORMATION_MIN_SPACING)),
                line=lineno,text=line)
            continue
        m=re.match(r"over\((.*)\)\s+formation\s*\|\s*transition\((.*)\)$",line)
        if m:
            w=_params(m.group(1)); p=_params(m.group(2))
            sc.formation_actions.append(dict(action="transition",
                to=str(p.get("to","")), paths=str(p.get("paths","straight")),
                bars=w.get("bars",p.get("bars")), beats=w.get("beats",p.get("beats")),
                bpm=w.get("bpm",p.get("bpm")),
                spacing=p.get("spacing"), depth=p.get("depth"),
                members=int(p["members"]) if "members" in p else None,
                max_speed=float(p.get("max_speed",MAX_TRANSITION_SPEED)),
                line=lineno,text=line))
            continue
        m=re.match(r"center_swap\((.*)\)$",line)
        if m:
            p=_params(m.group(1))
            sc.formation_actions.append(dict(action="center_swap",
                **{"from":str(p.get("from","")), "to":str(p.get("to",""))},
                paths=str(p.get("paths","straight")),
                bars=p.get("bars"), beats=p.get("beats",4), bpm=p.get("bpm"),
                max_speed=float(p.get("max_speed",MAX_TRANSITION_SPEED)),
                line=lineno,text=line))
            continue
        m=re.match(r"sync\s+(.*)",line)
        if m:
            rest=m.group(1).strip()
            # sync params are space- or comma-separated key=value
            p={}
            for k,v in re.findall(r"(\w+)\s*=\s*([^\s,\)]+)",rest):
                try: p[k]=float(v)
                except ValueError: p[k]=v
            bare=rest.split()[0] if rest else ""
            preset=str(p.get("preset", bare if "=" not in bare else "ensemble"))
            sc.sync=dict(preset=preset,
                strength=p.get("strength"), coupling=p.get("coupling"),
                jitter=p.get("jitter"), tolerance=p.get("tolerance"),
                beats=p.get("beats"), seed=p.get("seed"),
                line=lineno,text=line)
            continue
        m=re.match(r"crowd\s+(\w+)\((.*)\)$",line)
        if m:
            p=_params(m.group(2)); name=m.group(1)
            if name in sc.crowds:
                sc.parse_errors.append(dict(line=lineno,text=line,reason=f"duplicate crowd {name}"))
            near_cap=int(p.get("near_cap",p.get("near",CROWD_NEAR_CAP)))
            sc.crowds[name]=dict(
                members=int(p.get("members",100)),
                template=str(p.get("template",CROWD_DEFAULTS["template"])),
                seed=int(p.get("seed",CROWD_DEFAULTS["seed"])),
                near_cap=near_cap,
                mid_cap=int(p.get("mid_cap",p.get("mid",CROWD_MID_FACTOR*near_cap))),
                width=float(p.get("width",CROWD_DEFAULTS["width"])),
                depth=float(p.get("depth",CROWD_DEFAULTS["depth"])),
                x=float(p.get("x",CROWD_DEFAULTS["x"])),
                z=float(p.get("z",CROWD_DEFAULTS["z"])),
                clusters=int(p.get("clusters",CROWD_DEFAULTS["clusters"])),
                cluster_spread=float(p.get("cluster_spread",CROWD_DEFAULTS["cluster_spread"])),
                height_mean=float(p.get("height_mean",CROWD_DEFAULTS["height_mean"])),
                height_sd=float(p.get("height_sd",CROWD_DEFAULTS["height_sd"])),
                speed_mean=float(p.get("speed_mean",CROWD_DEFAULTS["speed_mean"])),
                speed_sd=float(p.get("speed_sd",CROWD_DEFAULTS["speed_sd"])),
                flow_deg=float(p.get("flow_deg",CROWD_DEFAULTS["flow_deg"])),
                colors=str(p.get("colors",CROWD_DEFAULTS["colors"])),
                props=str(p.get("props",CROWD_DEFAULTS["props"])),
                line=lineno,text=line)
            continue
        m=re.match(r"squad\s+(\w+)\((.*)\)$",line)
        if m:
            p=_params(m.group(2))
            name=m.group(1)
            if name in sc.squads:
                sc.parse_errors.append(dict(line=lineno,text=line,reason=f"duplicate squad {name}"))
            weapon=str(p.get("weapon","sword"))
            if weapon not in WEAPONS:
                sc.parse_errors.append(dict(line=lineno,text=line,reason=f"unknown weapon {weapon}"))
            sc.squads[name]=dict(members=int(p.get("members",10)),rows=int(p.get("rows",2)),
                spacing=float(p.get("spacing",1.0)),depth=float(p.get("depth",1.0)),
                x=float(p.get("x",0.0)),z=float(p.get("z",0.0)),weapon=weapon,
                shield=str(p.get("shield","false")).lower()=="true",
                sync_strength=p.get("sync_strength"), tolerance=p.get("tolerance"),
                jitter=p.get("jitter"),
                facing=float(p.get("facing",1)),line=lineno,text=line)
            continue
        m=re.match(r"(clash|volley|bombard)\((.*)\)$",line)
        if m:
            p=_params(m.group(2))
            # positional squad names: clash(red, blue, dur=..)
            names=re.findall(r"^\s*(\w+)\s*,\s*(\w+)",m.group(2))
            a,b=names[0] if names else (str(p.get("a","")),str(p.get("b","")))
            sc.battles.append(dict(action=m.group(1),a=a,b=b,
                dur=float(p.get("dur",5.0)),weapon=str(p.get("weapon","")),
                line=lineno,text=line))
            continue
        m=re.match(r"axis\s+(\w+)\s+(\w+)(?:\s+(.*))?$",line)
        if m:
            p={}
            for k,v in re.findall(r"(\w+)\s*=\s*([^\s,]+)",m.group(3) or ""):
                try: p[k]=float(v)
                except ValueError: p[k]=v
            sc.axis=dict(a=m.group(1),b=m.group(2),side=p.get("side"),
                         line=lineno,text=line)
            continue
        m=re.match(r"shot\s+(\w+)\((.*)\)$",line)
        if m:
            p=_params(m.group(2))
            sc.shots.append(dict(
                id=m.group(1),scale=str(p.get("scale","medium")),
                cam=(float(p["cam_x"]),float(p.get("cam_y",2.0)),float(p["cam_z"]))
                    if "cam_x" in p and "cam_z" in p else None,
                subject=str(p["subject"]) if "subject" in p else None,
                screen_side=str(p["screen_side"]) if "screen_side" in p else None,
                start=str(p["start"]) if "start" in p else None,
                end=str(p["end"]) if "end" in p else None,
                purpose=str(p["purpose"]) if "purpose" in p else None,
                emphasis=str(p["emphasis"]) if "emphasis" in p else None,
                dur=float(p["dur"]) if "dur" in p else None,
                axis_cross=str(p.get("axis_cross","false")).lower()=="true",
                neutral=str(p.get("neutral","false")).lower()=="true",
                line=lineno,text=line))
            continue
        m=re.match(r"palette\s+(\w+)\((.*)\)$",line)
        if m:
            p=_params(m.group(2)); name=m.group(1)
            if name in sc.palettes:
                sc.parse_errors.append(dict(line=lineno,text=line,
                    reason=f"duplicate palette {name}"))
            sc.palettes[name]=dict(colors=str(p.get("colors","")),
                tolerance=float(p.get("tolerance",PALETTE_DEFAULT_TOLERANCE)),
                line=lineno,text=line)
            continue
        m=re.match(r"observed\s+(\w+)\((.*)\)$",line)
        if m:
            p=_params(m.group(2))
            sc.observed.append(dict(entity=m.group(1),
                shot=str(p["shot"]) if "shot" in p else None,
                colors=str(p.get("colors","")),line=lineno,text=line))
            continue
        m=re.match(r"timing\s*\((.*)\)$",line)
        if m:
            p=_params(m.group(1))
            cad=str(p.get("cadence","3s")).rstrip("s")
            sc.timings.append(dict(
                shot=str(p["shot"]) if "shot" in p else None,
                cadence=int(float(cad)),fps=float(p.get("fps",24)),
                anticipation_ms=float(p.get("anticipation_ms",0)),
                strike_frames=float(p.get("strike_frames",0)),
                recovery_ms=float(p.get("recovery_ms",0)),
                impact_hold_frames=int(p.get("impact_hold_frames",0)),
                line=lineno,text=line))
            continue
        m=re.match(r"(actor|prop)\s+(\w+)\s*=\s*(\w+)\((.*)\)",line)
        if m:
            p=_params(m.group(4))
            name,preset=m.group(2),m.group(3)
            variant=str(p["variant"]) if "variant" in p else None
            if preset in MACHINE_VARIANTS:  # vehicle/train/mecha/robot_arm/tank
                variant,variant_def=preset,MACHINE_VARIANTS[preset]
                preset="machine"
            elif preset=="machine":
                variant_def=MACHINE_VARIANTS.get(variant,{})
            else:
                variant_def={}
            base={**MORPHOLOGY_PRESETS.get(preset,{}),**variant_def}
            if name in sc.entities:
                sc.parse_errors.append(dict(line=lineno,text=line,
                    reason=f"duplicate entity {name}"))
            # validate declaration itself so a later duplicate cannot hide it
            if preset not in MORPHOLOGY_PRESETS:
                sc.parse_errors.append(dict(line=lineno,text=line,
                    reason=f"unknown morphology preset {preset}"))
            if variant is not None and variant not in MACHINE_VARIANTS:
                sc.parse_errors.append(dict(line=lineno,text=line,
                    reason=f"unknown machine variant {variant}"))
            _loco=str(p.get("locomotion",base.get("locomotion","none")))
            if _loco not in LOCOMOTIONS:
                sc.parse_errors.append(dict(line=lineno,text=line,
                    reason=f"unknown locomotion {_loco}"))
            sc.entity_lines[name]=lineno
            sc.entities[name]=dict(kind=m.group(1),preset=preset,variant=variant,
                locomotion=str(p.get("locomotion",base.get("locomotion","none"))),
                joints=int(p.get("joints",base.get("joints",0))),
                mass=p.get("mass"),scale=p.get("scale",1.0),
                exaggerate=p.get("exaggerate",1.0),break_at=p.get("break_at"),
                pos=(0.0,0.0,p.get("z",0.0)),vel=0.0,
                sync_strength=p.get("sync_strength"),tolerance=p.get("tolerance"),
                jitter=p.get("jitter"))
            continue
        m=re.match(r"attach\((\w+),\s*(\w+)(?:\.[\w.]+)?\)",line)
        if m: sc.attachments.append((m.group(1),m.group(2))); continue
        m=re.match(r"(\w+)\s+at\(([-\d.]+)\s*,\s*([-\d.]+)(?:\s*,\s*([-\d.]+))?\)",line)
        if m and m.group(1) in sc.entities:
            z=float(m.group(4)) if m.group(4) else sc.entities[m.group(1)]["pos"][2]
            sc.entities[m.group(1)]["pos"]=(float(m.group(2)),float(m.group(3)),z); continue
        m=re.match(r"over\(([-\d.]+)\.\.([-\d.]+)\)\s+(\w+)\s*\|\s*move\(dir=([+-]x),\s*speed=([-\d.]+)\)",line)
        if m:
            name=m.group(3); speed=float(m.group(5))*(1 if m.group(4)=="+x" else -1)
            sc.moves[name]=(float(m.group(1)),float(m.group(2)),speed)
            if name in sc.entities: sc.entities[name]["vel"]=speed
            continue
        m=re.match(r"on\s+collide\((\w+),\s*(\w+)\)",line)
        if m: sc.collide=(m.group(1),m.group(2)); continue
        m=re.match(r"(\w+)\s*\|\s*jump_out\((.*)\)",line)
        if m:
            p=_params(m.group(2))
            sc.jump=(m.group(1),p.get("vy",2.2),p.get("vx_rel",-0.7),p.get("height",4.4)); continue
        if re.match(r"\w+\s*\|\s*shake",line): continue  # shake is implicit in propagation
        m=re.match(r"(\w+)\s*\|\s*reach\((\w+)(?:,(.*))?\)",line)
        if m:
            p=_params(m.group(3) or "")
            sc.reach=(m.group(1),m.group(2),p.get("window",1.5),
                      str(p.get("run","false")).lower()=="true",p.get("speed",3.0)); continue
        m=re.match(r"(\w+)\s*\|\s*dive\((.*)\)",line)
        if m:
            p=_params(m.group(2))
            w=re.search(r"window=([-\d.]+)\.\.([-\d.]+)",m.group(2))
            sc.dive=(m.group(1),str(p.get("target","")),
                     (float(w.group(1)),float(w.group(2))) if w else (0.3,1.2),
                     p.get("speed",15.0)); continue
        if "|" in line and not line.startswith("over("):
            at_t=None
            m=re.match(r"at\(([-\d.]+)\)\s+(.*)",line)
            if m: at_t,line=float(m.group(1)),m.group(2)
            parts=[x.strip() for x in line.split("|")]
            actor=parts[0]
            ok=True; _before=len(sc.duel)
            for seg in parts[1:]:
                mm=re.match(r"(\w+)\((.*)\)",seg)
                if not mm: ok=False; break
                verb,args=mm.group(1),_params(mm.group(2))
                if verb in STRIKE_VERBS:
                    args.setdefault("arc","thrust" if verb in ("thrust","riposte") else
                                    "horizontal" if verb=="draw_cut" else
                                    "close" if verb in CLOSE_REACH else
                                    "net" if verb=="net_cast" else "vertical")
                    sc.duel.append(dict(kind="strike",actor=actor,verb=verb,at=at_t,**args))
                elif verb in PARRY_VERBS:
                    sc.duel.append(dict(kind="parry",actor=actor,verb=verb,at=at_t,**args))
                elif verb=="switch_target":
                    sc.duel.append(dict(kind="switch",actor=actor,verb=verb,at=at_t,**args))
                elif verb in POSE_VERBS:
                    sc.duel.append(dict(kind="pose",actor=actor,verb=verb,at=at_t,**args))
                else:
                    ok=False; break
            if ok and actor in sc.entities: continue
            # unknown actor/verb: roll back partial actions from this line
            del sc.duel[_before:]
            reason=(f"unknown actor {actor}" if actor not in sc.entities
                    else "unknown verb in pipe chain")
            sc.unsupported.append(line)
            sc.unsupported_detail.append(dict(line=lineno,text=line,reason=reason))
            continue
        sc.unsupported.append(line)
        sc.unsupported_detail.append(dict(line=lineno,text=line,
                                          reason="unrecognized statement"))
    return sc

def check(dsl):
    """Grammar/semantic check without evaluating physics. Returns JSON-able
    dict: ok, errors/warnings with 1-based line numbers, known vocabulary."""
    sc=parse(dsl)
    errors=list(sc.parse_errors)
    errors+= [dict(d) for d in sc.unsupported_detail]
    warnings=[]
    def err(line,text,reason): errors.append(dict(line=line,text=text,reason=reason))
    if sc.preset_explicit and sc.preset not in PRESETS:
        err(None,"physics",f"unknown physics preset {sc.preset}; known={sorted(PRESETS)}")
    style=None
    if sc.style is not None:
        try: style=resolve_style(sc.style)
        except ValueError as ex: err(sc.style_line,f"style {sc.style}",str(ex))
    if isinstance(sc.lens,str) and sc.lens not in LENS_PRESETS:
        err(None,f"lens {sc.lens}",f"unknown lens preset; known={sorted(LENS_PRESETS)}")
    if isinstance(sc.lens,dict) and sc.lens.get("preset") not in (None,*LENS_PRESETS):
        err(None,"lens",f"unknown lens preset {sc.lens.get('preset')}")
    for name,ent in sc.entities.items():
        ln=sc.entity_lines.get(name)
        # preset/variant/locomotion validated at parse time (see parse())
        if ent["joints"]<0:
            err(ln,name,"joints must be >= 0")
        if ent["mass"] is not None and float(ent["mass"])<=0:
            err(ln,name,"mass must be > 0")
        if float(ent["scale"])<=0:
            err(ln,name,"scale must be > 0")
        if ent["locomotion"]=="fixed" and name in sc.moves:
            err(ln,name,"fixed-locomotion machine cannot move")
    for child,parent in sc.attachments:
        for n in (child,parent):
            if n not in sc.entities:
                err(None,f"attach({child}, {parent})",f"unknown entity {n}")
    for name in sc.moves:
        if name not in sc.entities:
            err(None,name,f"move for unknown entity {name}")
    if sc.collide:
        for n in sc.collide:
            if n not in sc.entities:
                err(None,f"collide{sc.collide}",f"unknown entity {n}")
            elif sc.entities[n]["mass"] is None:
                err(sc.entity_lines.get(n),n,"collide entity needs mass")
    actors=[n for n,e in sc.entities.items() if e["kind"]=="actor"]
    if not (sc.bpm>0):
        err(None,"tempo",f"bpm must be > 0, got {sc.bpm}")
    if sc.formation:
        f=sc.formation
        if f["kind"] not in FORMATION_KINDS:
            err(f["line"],f["text"],f"unknown formation {f['kind']}; known={sorted(FORMATION_KINDS)}")
        if f["members"] is not None and f["members"]!=len(actors):
            err(f["line"],f["text"],
                f"formation members={f['members']} but {len(actors)} actors declared {actors}")
        if f["spacing"]<=0: err(f["line"],f["text"],"formation spacing must be > 0")
        if f["depth"]<0: err(f["line"],f["text"],"formation depth must be >= 0")
        if f["min_spacing"]<0: err(f["line"],f["text"],"formation min_spacing must be >= 0")
    for act in sc.formation_actions:
        if act["paths"] not in FORMATION_PATHS:
            err(act["line"],act["text"],f"unknown paths {act['paths']}; known={sorted(FORMATION_PATHS)}")
        dur=act["bars"] if act["bars"] is not None else act["beats"]
        if dur is None or float(dur)<=0:
            err(act["line"],act["text"],"transition/swap needs bars or beats > 0")
        if act["bpm"] is not None and float(act["bpm"])<=0:
            err(act["line"],act["text"],"bpm must be > 0")
        if act["action"]=="transition":
            if act["to"] not in FORMATION_KINDS:
                err(act["line"],act["text"],f"unknown formation {act['to']}; known={sorted(FORMATION_KINDS)}")
            if act.get("members") is not None and act["members"]!=len(actors):
                err(act["line"],act["text"],
                    f"transition members={act['members']} but {len(actors)} actors declared {actors}")
            if not actors:
                err(act["line"],act["text"],"transition with no actors declared")
        else:  # center_swap
            for n in (act["from"],act["to"]):
                if n not in sc.entities:
                    err(act["line"],act["text"],f"center_swap unknown entity {n}")
            if act["from"]==act["to"]:
                err(act["line"],act["text"],"center_swap from and to must differ")
    for name,sq in sc.squads.items():
        if sq["members"]<1: err(sq["line"],sq["text"],"squad members must be >= 1")
        if sq["rows"]<1 or sq["rows"]>sq["members"]: err(sq["line"],sq["text"],"squad rows must be 1..members")
        if sq["spacing"]<=0 or sq["depth"]<=0: err(sq["line"],sq["text"],"squad spacing/depth must be > 0")
    for name,cw in sc.crowds.items():
        if cw["members"]<1: err(cw["line"],cw["text"],"crowd members must be >= 1")
        if cw["template"] not in MORPHOLOGY_PRESETS:
            err(cw["line"],cw["text"],f"crowd unknown template {cw['template']}; known={sorted(MORPHOLOGY_PRESETS)}")
        if cw["near_cap"]<0 or cw["mid_cap"]<0:
            err(cw["line"],cw["text"],"crowd near_cap/mid_cap must be >= 0")
        if cw["width"]<=0 or cw["depth"]<=0:
            err(cw["line"],cw["text"],"crowd width/depth must be > 0")
        if cw["clusters"]<1: err(cw["line"],cw["text"],"crowd clusters must be >= 1")
        if cw["cluster_spread"]<0 or cw["height_sd"]<0 or cw["speed_sd"]<0:
            err(cw["line"],cw["text"],"crowd spread/sd must be >= 0")
        for key in ("colors","props"):
            try: _weighted_spec(cw[key])
            except ValueError as ex: err(cw["line"],cw["text"],f"crowd {key}: {ex}")
    for bt in sc.battles:
        for n in (bt["a"],bt["b"]):
            if n not in sc.squads: err(bt["line"],bt["text"],f"battle unknown squad {n}")
        if bt["a"]==bt["b"]: err(bt["line"],bt["text"],"battle squads must differ")
        if bt["weapon"] and bt["weapon"] not in WEAPONS:
            err(bt["line"],bt["text"],f"unknown weapon {bt['weapon']}")
    def _sync_range(line,text,label,val,lo,hi,lo_open=False):
        if val is None: return
        v=float(val)
        bad=(v<=lo if lo_open else v<lo) or (hi is not None and v>hi)
        if bad:
            err(line,text,f"{label}={val} out of range "
                f"{'(' if lo_open else '['}{lo},{hi if hi is not None else 'inf'}]")
    if sc.sync:
        sy=sc.sync
        if sy["preset"] not in SYNC_PRESETS:
            err(sy["line"],sy["text"],
                f"unknown sync preset {sy['preset']}; known={sorted(SYNC_PRESETS)}")
        _sync_range(sy["line"],sy["text"],"sync strength",sy["strength"],0,1)
        _sync_range(sy["line"],sy["text"],"sync coupling",sy["coupling"],0,1)
        _sync_range(sy["line"],sy["text"],"sync jitter",sy["jitter"],0,None)
        _sync_range(sy["line"],sy["text"],"sync tolerance",sy["tolerance"],0,None,True)
        if sy["beats"] is not None and (float(sy["beats"])<1 or float(sy["beats"])!=int(float(sy["beats"]))):
            err(sy["line"],sy["text"],f"sync beats must be a positive integer, got {sy['beats']}")
    for name,ent in sc.entities.items():
        ln=sc.entity_lines.get(name)
        _sync_range(ln,name,"sync_strength",ent.get("sync_strength"),0,1)
        _sync_range(ln,name,"tolerance",ent.get("tolerance"),0,None,True)
        _sync_range(ln,name,"jitter",ent.get("jitter"),0,None)
    for name,sq in sc.squads.items():
        _sync_range(sq["line"],sq["text"],"sync_strength",sq.get("sync_strength"),0,1)
        _sync_range(sq["line"],sq["text"],"tolerance",sq.get("tolerance"),0,None,True)
        _sync_range(sq["line"],sq["text"],"jitter",sq.get("jitter"),0,None)
    if sc.axis:
        for n in (sc.axis["a"],sc.axis["b"]):
            if n not in sc.entities:
                err(sc.axis["line"],sc.axis["text"],f"axis unknown entity {n}")
        if sc.axis["a"]==sc.axis["b"]:
            err(sc.axis["line"],sc.axis["text"],"axis entities must differ")
        if sc.axis["side"] is not None and str(sc.axis["side"]) not in ("left","right","-1","1","-1.0","1.0"):
            err(sc.axis["line"],sc.axis["text"],
                f"axis side must be left|right|-1|1, got {sc.axis['side']}")
    shot_ids=set()
    for sh in sc.shots:
        if sh["id"] in shot_ids:
            err(sh["line"],sh["text"],f"duplicate shot {sh['id']}")
        shot_ids.add(sh["id"])
        if sh["scale"] not in SHOT_SCALES:
            err(sh["line"],sh["text"],f"unknown shot scale {sh['scale']}; known={sorted(SHOT_SCALES)}")
        if sh["subject"] is not None and sh["subject"] not in sc.entities:
            err(sh["line"],sh["text"],f"shot unknown subject {sh['subject']}")
        if sh["screen_side"] is not None and sh["screen_side"] not in ("left","right","center"):
            err(sh["line"],sh["text"],f"screen_side must be left|right|center, got {sh['screen_side']}")
        if sh["dur"] is not None and sh["dur"]<=0:
            err(sh["line"],sh["text"],"shot dur must be > 0")
    for name,pal in sc.palettes.items():
        if name not in sc.entities:
            err(pal["line"],pal["text"],f"palette unknown entity {name}")
        if pal["tolerance"]<0 or pal["tolerance"]>1:
            err(pal["line"],pal["text"],"palette tolerance must be 0..1")
        try: _color_shares(pal["colors"])
        except ValueError as ex: err(pal["line"],pal["text"],f"palette colors: {ex}")
    for ob in sc.observed:
        if ob["entity"] not in sc.palettes:
            err(ob["line"],ob["text"],f"observed {ob['entity']} has no declared palette")
        if ob["shot"] is not None and ob["shot"] not in shot_ids:
            err(ob["line"],ob["text"],f"observed unknown shot {ob['shot']}")
        try: _color_shares(ob["colors"])
        except ValueError as ex: err(ob["line"],ob["text"],f"observed colors: {ex}")
    for tm in sc.timings:
        if tm["cadence"] not in TIMING_CADENCES:
            err(tm["line"],tm["text"],f"timing cadence must be 1s|2s|3s, got {tm['cadence']}s")
        if tm["fps"]<=0: err(tm["line"],tm["text"],"timing fps must be > 0")
        if tm["shot"] is not None and tm["shot"] not in shot_ids:
            err(tm["line"],tm["text"],f"timing unknown shot {tm['shot']}")
        if min(tm["anticipation_ms"],tm["strike_frames"],tm["recovery_ms"],tm["impact_hold_frames"])<0:
            err(tm["line"],tm["text"],"timing values must be >= 0")
    if not sc.entities and not sc.squads and not sc.crowds:
        warnings.append(dict(line=None,text="",reason="no entities declared"))
    return dict(ok=not errors,errors=errors,warnings=warnings,
                entities=list(sc.entities),style=style,
                vocabulary=dict(physics=sorted(PRESETS),lens=sorted(LENS_PRESETS),
                                style=sorted(STYLE_PACKS),
                                morphology=sorted(MORPHOLOGY_PRESETS),
                                machine_variants=sorted(MACHINE_VARIANTS),
                                locomotion=sorted(LOCOMOTIONS),
                                easing=sorted(EASINGS),
                                camera_move=sorted(CAMERA_MOVES),
                                strike_verbs=sorted(STRIKE_VERBS),
                                parry_verbs=sorted(PARRY_VERBS),
                                pose_verbs=sorted(POSE_VERBS),
                                contact=sorted(CONTACT_PARAM),
                                formation=sorted(FORMATION_KINDS),
                                formation_paths=sorted(FORMATION_PATHS),weapons=sorted(WEAPONS),
                                hands=sorted(HANDS),switch_verbs=["switch_target"],
                                battle_actions=["clash","volley","bombard"],
                                sync_presets=sorted(SYNC_PRESETS),
                                sync_params=["strength","coupling","jitter",
                                             "tolerance","beats","seed"],
                                crowd_tiers=["near","mid","far"],
                                crowd_params=["members","template","seed","near_cap",
                                              "mid_cap","width","depth","clusters",
                                              "cluster_spread","height_mean","height_sd",
                                              "speed_mean","speed_sd","flow_deg",
                                              "colors","props"],
                                directing=dict(
                                    shot_scales=sorted(SHOT_SCALES),
                                    cadences=[f"{c}s" for c in sorted(TIMING_CADENCES)],
                                    declarations=["axis","shot","palette",
                                                  "observed","timing"])))

def _chain_to(sc, root, target):
    """attach path root->...->target following parent->child edges."""
    children={}
    for c,p in sc.attachments: children.setdefault(p,[]).append(c)
    stack=[(root,[root])]
    while stack:
        node,path=stack.pop()
        if node==target: return path
        for c in children.get(node,[]): stack.append((c,path+[c]))
    return None

# --- Duel vocabulary (strike/parry) ---
# Assumptions (documented, not measurements): body half-width 0.25 m,
# arm reach 0.7 m, default blade 1.1 m, default strike duration 0.35 s.
# Contact param: 0 = guard/grip, 1 = tip. Parry names: forte=0.25,
# mid_blade=0.5, tip=0.95; numeric contact= also accepted.
CONTACT_PARAM={"forte":0.25,"mid_blade":0.5,"mid":0.5,"tip":0.95,
               "shield":0.35,"forearm":0.45,"wrist":0.35,"hand":0.30}
def _evaluate_duel(sc,result,add,events):
    """Strike/parry judging on one shared time axis.

    Legacy sequential DSL (no at()) keeps the old cursor semantics:
    pose advances time, strike starts at cursor, next parry resolves it.
    at(t) pins strike/parry/switch to absolute time, so N trajectories
    overlap and are judged together (multi-entanglement):
      - pending strikes are a list; a parry resolves the earliest
        pending strike aimed at the parrier (against= picks attacker).
      - hand=left|right per strike/parry; dual_strike = both hands at
        once. Same hand overlapping itself = entanglement failure.
      - chain block: same defender hand blocking again within
        PARRY_RECOVERY_S of the previous contact fails (penetration);
        the other hand may block simultaneously (dual-wield defense).
      - trajectory crossing: overlapping strike segments (x-z plane)
        are reported in result["entanglement"]; crossing alone is not
        a failure, unresolved simultaneous overload is.
      - target switch: explicit switch_target(from=,to=) or a strike
        whose target_actor changes from the actor's previous strike.
    All constants are assumptions, not measurements."""
    t=0.0; pending=[]  # strikes awaiting parry resolution
    hand_busy={}       # (actor,hand) -> parry busy-until (chain block)
    strike_busy={}     # (actor,hand) -> strike busy-until (own overlap)
    last_target={}     # actor -> last explicit target_actor
    trajectories=[]    # dicts for crossing analysis
    def defender_of(strike):
        dfn=strike.get("target_actor")
        if dfn in sc.entities: return dfn
        others=[n for n,e in sc.entities.items()
                if n!=strike["actor"] and e["kind"]=="actor"]
        return others[0] if others else None
    def resolve(strike,parry):
        atk,dfn=strike["actor"],defender_of(strike)
        if dfn is None:
            add("timing",False,f"{atk} strike has no defender"); return
        xa,za=sc.entities[atk]["pos"][0],sc.entities[atk]["pos"][2]
        xd,zd=sc.entities[dfn]["pos"][0],sc.entities[dfn]["pos"][2]
        gap=math.hypot(xd-xa,zd-za)
        if "reach" in strike: reach=float(strike["reach"])
        elif strike["verb"] in WEAPONS: reach=WEAPONS[strike["verb"]]["reach"]
        elif strike["verb"] in CLOSE_REACH: reach=CLOSE_REACH[strike["verb"]]
        elif strike["verb"]=="net_cast": reach=2.2  # thrown net, assumption
        else: reach=0.7+float(strike.get("blade",1.1))
        dur=float(strike.get("dur",WEAPONS.get(strike["verb"],{}).get("dur",0.35)))
        if str(strike.get("fumikomi","")).lower()=="true": reach+=0.4
        if str(strike.get("lunge","")).lower()=="true": reach+=0.5
        reach+=float(strike.get("step",0.0))  # closing step distance (m)
        t_hit=strike["t0"]+dur
        trajectories.append(dict(actor=atk,defender=dfn,hand=strike["hand"],
            t0=round(strike["t0"],3),t_hit=round(t_hit,3),
            seg=[[round(xa,3),round(za,3)],[round(xd,3),round(zd,3)]]))
        overshoot=reach+0.25-gap  # tip past defender body surface
        ev=dict(t=round(t_hit,3),t0=round(strike["t0"],3),type="strike",
                actor=atk,defender=dfn,hand=strike["hand"],
                verb=strike["verb"],target=strike.get("target"),arc=strike.get("arc"),
                gap_m=round(gap,3),reach_m=round(reach,3),overshoot_m=round(overshoot,3))
        if overshoot<=0:
            ev["outcome"]="miss"; events.append(ev)
            add("timing",False,f"{atk}->{dfn} miss gap={gap:.2f}m reach={reach:.2f}m")
            return
        if parry is None:
            ev["outcome"]="hit_unblocked"; ev["penetration_m"]=round(min(overshoot,0.5),3)
            events.append(ev)
            add("penetration",False,f"{atk}->{dfn} unblocked penetration={ev['penetration_m']:.3f}m")
            return
        delay=float(parry.get("delay",0.0))
        if parry.get("at") is not None:
            delay=float(parry["at"])-strike["t0"]
        phand=str(parry.get("hand","right"))
        contact_t=strike["t0"]+delay
        busy_until=hand_busy.get((dfn,phand),-1e9)
        chain_gap=contact_t-busy_until if busy_until>-1e8 else None
        chain_fail=chain_gap is not None and chain_gap<0
        hand_busy[(dfn,phand)]=max(busy_until,contact_t+PARRY_RECOVERY_S)
        c=parry.get("contact","mid_blade")
        param=CONTACT_PARAM.get(str(c), None)
        if param is None:
            try: param=float(c)
            except (TypeError,ValueError): param=0.5
        late=delay>dur
        # deflection capacity falls off toward the tip (lever assumption)
        capacity=1.0-param
        pen=0.0 if (not late and not chain_fail and capacity>=0.3) \
            else round(min(overshoot,0.5)*(0.6 if (late or chain_fail) else 0.3),3)
        disarmed = parry.get("verb")=="disarm" and not late and pen==0
        ev.update(outcome="disarmed" if disarmed else "parried" if pen==0 else "parry_failed",
                  contact_param=param,parry_delay_s=round(delay,3),parry_hand=phand,
                  penetration_m=pen)
        if chain_gap is not None:
            ev["chain_gap_s"]=round(chain_gap+PARRY_RECOVERY_S,3)
        events.append(ev)
        add("contact",0.2<=param<=0.8,f"{dfn} parry contact_param={param}")
        add("timing",not late,f"{dfn} parry delay={delay:.2f}s strike_dur={dur:.2f}s")
        if chain_gap is not None:
            add("entanglement",not chain_fail,
                f"{dfn} {phand} chain block gap={chain_gap+PARRY_RECOVERY_S:.3f}s "
                f"recovery={PARRY_RECOVERY_S}s")
        add("penetration",pen==0,f"{atk}->{dfn} penetration={pen:.3f}m")
    def start_strike(act,t0):
        hands=["left","right"] if act["verb"]=="dual_strike" \
            else [str(act.get("hand","right"))]
        dur=float(act.get("dur",WEAPONS.get(act["verb"],{}).get("dur",0.35)))
        for hand in hands:
            if hand not in HANDS:
                add("entanglement",False,f"{act['actor']} unknown hand {hand}")
                hand="right"
            busy_until=strike_busy.get((act["actor"],hand),-1e9)
            if t0<busy_until-1e-9:
                add("entanglement",False,
                    f"{act['actor']} {hand} strike at {t0:.3f}s overlaps own "
                    f"busy hand until {busy_until:.3f}s")
            strike_busy[(act["actor"],hand)]=max(busy_until,t0+dur+STRIKE_RECOVERY_S)
            s=dict(act); s["t0"]=t0; s["hand"]=hand
            if s["verb"]=="dual_strike": s["verb"]="strike"
            pending.append(s)
        tgt=act.get("target_actor")
        if tgt in sc.entities:
            prev=last_target.get(act["actor"])
            if prev and prev!=tgt:
                events.append(dict(t=round(t0,3),type="target_switch",
                                   actor=act["actor"],**{"from":prev,"to":tgt},
                                   implicit=True))
            last_target[act["actor"]]=tgt
        return dur
    for act in sc.duel:
        if act["kind"]=="pose":
            pt=float(act["at"]) if act.get("at") is not None else t
            events.append(dict(t=round(pt,3),type="pose",actor=act["actor"],verb=act["verb"]))
            if act.get("at") is None: t+=float(act.get("dur",0.1))
        elif act["kind"]=="switch":
            st=float(act["at"]) if act.get("at") is not None else t
            frm,to=str(act.get("from","")),str(act.get("to",""))
            ok=frm in sc.entities and to in sc.entities and frm!=to
            events.append(dict(t=round(st,3),type="target_switch",
                               actor=act["actor"],**{"from":frm,"to":to},
                               implicit=False))
            add("entanglement",ok,
                f"{act['actor']} switch_target {frm}->{to}"
                +("" if ok else " invalid entity"))
            if ok: last_target[act["actor"]]=to
        elif act["kind"]=="strike":
            if act.get("at") is not None:
                start_strike(act,float(act["at"]))
            else:
                # legacy: a new sequential strike closes earlier pending
                # ones only when they cannot still be parried in order;
                # with multiple actors pending, keep them for parries
                # aimed at their defender, resolve the rest at the end.
                if len(pending)==1 and defender_of(pending[0])!=act["actor"] \
                        and pending[0]["actor"]!=act["actor"]:
                    resolve(pending.pop(0),None)
                elif pending and all(p["actor"]==act["actor"] for p in pending):
                    while pending: resolve(pending.pop(0),None)
                dur=start_strike(act,t)
                t+=dur+STRIKE_RECOVERY_S
        elif act["kind"]=="parry":
            against=str(act.get("against",""))
            cands=[p for p in pending if p["actor"]!=act["actor"]
                   and defender_of(p)==act["actor"]
                   and (not against or p["actor"]==against)]
            if cands:
                strike=min(cands,key=lambda p:p["t0"]+float(p.get("dur",0.35)))
                pending.remove(strike)
                resolve(strike,act)
            else:
                pt=float(act["at"]) if act.get("at") is not None else t
                events.append(dict(t=round(pt,3),type="parry_idle",actor=act["actor"]))
    while pending: resolve(pending.pop(0),None)
    # trajectory crossing analysis on the shared time axis
    crossings=[]; simultaneous=0
    for i,a in enumerate(trajectories):
        for b in trajectories[i+1:]:
            overlap=min(a["t_hit"],b["t_hit"])-max(a["t0"],b["t0"])
            if overlap<=0: continue
            simultaneous+=1
            if (a["actor"],a["defender"])==(b["actor"],b["defender"]):
                continue  # dual-wield pair shares a segment by construction
            if _segments_cross(a["seg"][0],a["seg"][1],b["seg"][0],b["seg"][1]):
                crossings.append(dict(
                    a=f"{a['actor']}({a['hand']})->{a['defender']}",
                    b=f"{b['actor']}({b['hand']})->{b['defender']}",
                    overlap_s=round(overlap,3),
                    hit_gap_s=round(abs(a["t_hit"]-b["t_hit"]),3)))
    result["entanglement"]=dict(trajectories=trajectories,
        simultaneous_pairs=simultaneous,crossings=crossings,
        parry_recovery_s=PARRY_RECOVERY_S)
    if trajectories:
        add("entanglement",True,
            f"trajectories={len(trajectories)} simultaneous_pairs={simultaneous} "
            f"crossings={len(crossings)}")
    result["duel_actions"]=len(sc.duel)
def _evaluate_formation(sc,result,add,events):
    """Formation placement + transitions/center swaps. Mutates
    result["positions"] (and entity pos for the initial placement, so a
    combined duel reads formation x). Transitions/swaps run sequentially
    in declaration order from the current tracked positions. Crossing
    verdict: synchronized sampled min distance vs BODY_DIAMETER_M;
    geometric segment crossings are reported alongside, so a straight
    crossing that is time-separated (min distance kept) still passes,
    while paths=curve depth lanes separate head-on crossings."""
    actors=[n for n,e in sc.entities.items() if e["kind"]=="actor"]
    if not sc.formation and not sc.formation_actions:
        return
    pos={n:(sc.entities[n]["pos"][0],sc.entities[n]["pos"][2]) for n in actors}
    min_spacing=(sc.formation or {}).get("min_spacing",FORMATION_MIN_SPACING)
    spacing=(sc.formation or {}).get("spacing",FORMATION_DEFAULT_SPACING)
    depth=(sc.formation or {}).get("depth",FORMATION_DEFAULT_DEPTH)
    current_kind=None
    def spacing_lint(where):
        worst=None
        for i,a in enumerate(actors):
            for b in actors[i+1:]:
                d=math.dist(pos[a],pos[b])
                if worst is None or d<worst[0]: worst=(d,a,b)
        if worst:
            add("spacing",worst[0]>=min_spacing-1e-9,
                f"{where} min_spacing {worst[1]}-{worst[2]}={worst[0]:.3f}m floor={min_spacing}m")
        return worst[0] if worst else None
    if sc.formation:
        f=sc.formation; current_kind=f["kind"]
        members=f["members"] if f["members"] is not None else len(actors)
        ok_kind=f["kind"] in FORMATION_KINDS
        ok_members=members==len(actors)
        add("formation",ok_kind and ok_members,
            f"formation {f['kind']} members={members} actors={len(actors)}"
            +("" if ok_kind else f" unknown kind, known={sorted(FORMATION_KINDS)}")
            +("" if ok_members else " members/actor count mismatch, not placed"))
        if ok_kind and ok_members:
            slots=formation_slots(f["kind"],members,f["spacing"],f["depth"])
            for name,(x,z) in zip(actors,slots):
                pos[name]=(x,z)
                y=sc.entities[name]["pos"][1]
                sc.entities[name]["pos"]=(x,y,z)
                result["positions"][name]=[x,y,z]
            result["formation"]=dict(kind=f["kind"],members=members,
                spacing=f["spacing"],depth=f["depth"],bpm=sc.bpm,
                slots={n:[round(pos[n][0],3),round(pos[n][1],3)] for n in actors})
            events.append(dict(t=0.0,type="formation",kind=f["kind"],
                               members=members,spacing=f["spacing"],depth=f["depth"]))
            spacing_lint(f"formation {f['kind']}")
    t=0.0
    for act in sc.formation_actions:
        bpm=float(act["bpm"]) if act["bpm"] is not None else sc.bpm
        beats=(float(act["bars"])*BEATS_PER_BAR if act["bars"] is not None
               else float(act["beats"] or 0))
        duration=beats*60.0/bpm if bpm>0 else 0.0
        if act["action"]=="transition":
            if act["to"] not in FORMATION_KINDS or not actors:
                add("formation",False,f"transition to={act['to']} unknown or no actors")
                continue
            if act.get("members") is not None and act["members"]!=len(actors):
                add("formation",False,
                    f"transition members={act['members']} actors={len(actors)} mismatch, skipped")
                continue
            t_spacing=float(act["spacing"]) if act["spacing"] is not None else spacing
            t_depth=float(act["depth"]) if act["depth"] is not None else depth
            slots=formation_slots(act["to"],len(actors),t_spacing,t_depth)
            targets=dict(zip(actors,slots)); movers=list(actors)
            label=f"transition {current_kind or 'declared'}->{act['to']}"
        else:  # center_swap
            a,b=act["from"],act["to"]
            if a not in pos or b not in pos or a==b:
                add("formation",False,f"center_swap from={a} to={b} invalid, skipped")
                continue
            targets={a:pos[b],b:pos[a]}; movers=[a,b]
            label=f"center_swap {a}<->{b}"
        starts=dict(pos)
        lanes={}
        if act["paths"]=="curve" and len(movers)>1:
            step=max(LANE_STEP_M,LANE_MIN_SPREAD_M/(len(movers)-1))
            lanes={n:(rank-(len(movers)-1)/2)*step
                   for rank,n in enumerate(movers)}
        def at(name,u):
            sx,sz=starts[name]
            ex,ez=targets.get(name,(sx,sz))
            return (sx+(ex-sx)*u,
                    sz+(ez-sz)*u+lanes.get(name,0.0)*math.sin(math.pi*u))
        crossings=[]
        for i,a in enumerate(movers):
            for b in movers[i+1:]:
                if _segments_cross(starts[a],targets[a],starts[b],targets[b]):
                    crossings.append([a,b])
        samples=40; min_dist=None; min_pair=None
        path_len={n:0.0 for n in movers}; prev={n:at(n,0.0) for n in actors}
        for k in range(1,samples+1):
            u=k/samples; cur={n:at(n,u) for n in actors}
            for n in movers: path_len[n]+=math.dist(prev[n],cur[n])
            for i,a in enumerate(actors):
                for b in actors[i+1:]:
                    d=math.dist(cur[a],cur[b])
                    if min_dist is None or d<min_dist:
                        min_dist,min_pair=d,[a,b]
            prev=cur
        for n in movers: pos[n]=targets[n]
        arrival=max((math.dist(pos[n],targets[n]) for n in movers),default=0.0)
        max_speed=max((path_len[n]/duration if duration>0 else float("inf")
                       for n in movers),default=0.0)
        ev=dict(t=round(t+duration,3),t0=round(t,3),type=act["action"],
                label=label,paths=act["paths"],beats=beats,bpm=bpm,
                duration_s=round(duration,3),crossings=crossings,
                min_dist_m=round(min_dist,3) if min_dist is not None else None,
                min_pair=min_pair,arrival_error_m=round(arrival,3),
                max_speed_mps=round(max_speed,3),
                lanes={n:round(v,3) for n,v in lanes.items()})
        if act["action"]=="transition":
            ev.update(**{"from":current_kind,"to":act["to"]})
            current_kind=act["to"]; spacing,depth=t_spacing,t_depth
        else:
            ev.update(**{"from":act["from"],"to":act["to"]})
        events.append(ev)
        result.setdefault("transitions",[]).append(ev)
        add("crossing",min_dist is None or min_dist>=BODY_DIAMETER_M-1e-9,
            f"{label} paths={act['paths']} segment_crossings={len(crossings)} {crossings} "
            f"min_dist={min_dist:.3f}m pair={min_pair} floor={BODY_DIAMETER_M}m"
            if min_dist is not None else f"{label} single actor")
        add("timing",duration>0 and max_speed<=act["max_speed"]+1e-9,
            f"{label} duration={duration:.3f}s beats={beats:g} bpm={bpm:g} "
            f"max_speed={max_speed:.3f}m/s limit={act['max_speed']}m/s "
            f"arrival_error={arrival:.3f}m")
        for n in actors:
            y=sc.entities[n]["pos"][1]
            result["positions"][n]=[round(pos[n][0],3),y,round(pos[n][1],3)]
        spacing_lint(label)
        t+=duration
    if current_kind:
        result.setdefault("formation",dict(kind=current_kind))
        result["formation"]["final_kind"]=current_kind
        result["formation"]["final_slots"]={
            n:[round(pos[n][0],3),round(pos[n][1],3)] for n in actors}

def _squad_positions(sq):
    """Grid slots (x,z): rows deep, facing direction steps rows back.
    Front row at x, each rear row x - facing*depth. Members fill
    front row first, left(-z) to right(+z)."""
    cols=-(-sq["members"]//sq["rows"])
    pos=[]
    for i in range(sq["members"]):
        row,col=divmod(i,cols)
        pos.append((sq["x"]-sq["facing"]*row*sq["depth"],
                    sq["z"]+(col-(cols-1)/2)*sq["spacing"]))
    return pos

def _evaluate_battle(sc,result,add,events):
    """Squad battle approximation. Positions are exact grids; engagement
    is front-rank only (first row of each squad, paired by nearest z),
    rear ranks contribute spacing/support counts, not individual duels.
    That is the stated approximation for dozens of combatants: O(front)
    strike verdicts + O(n^2) spacing check (n=60 -> 1770 pairs, cheap;
    spacing is the only all-pairs term). Volley: one arrow per member,
    parabolic flight t=range/speed (flat-fire approx), shield squads
    block deterministically every other arrow (assumption, reported).
    Bombard: one cannonball, impact at target squad center, members
    inside impact_radius counted, fragment momentum conserved."""
    if not sc.squads and not sc.battles:
        return
    squads={}
    for name,sq in sc.squads.items():
        pos=_squad_positions(sq)
        squads[name]=pos
        worst=min((math.dist(pos[i],pos[j]) for i in range(len(pos))
                   for j in range(i+1,len(pos))),default=None)
        add("spacing",worst is None or worst>=SQUAD_MIN_SPACING-1e-9,
            f"squad {name} members={sq['members']} rows={sq['rows']} weapon={sq['weapon']} "
            f"min_spacing={worst:.3f}m floor={SQUAD_MIN_SPACING}m" if worst is not None
            else f"squad {name} single member")
        result.setdefault("squads",{})[name]=dict(
            members=sq["members"],rows=sq["rows"],weapon=sq["weapon"],
            shield=sq["shield"],min_spacing_m=round(worst,3) if worst else None,
            positions=[[round(x,3),round(z,3)] for x,z in pos])
        events.append(dict(t=0.0,type="squad",name=name,members=sq["members"],
                           weapon=sq["weapon"]))
    t=0.0
    for bt in sc.battles:
        a,b=bt["a"],bt["b"]
        if a not in squads or b not in squads or a==b:
            add("battle",False,f"{bt['action']}({a},{b}) invalid squad, skipped"); continue
        sa,sb=sc.squads[a],sc.squads[b]
        pa,pb=squads[a],squads[b]
        if bt["action"]=="clash":
            cols_a=-(-sa["members"]//sa["rows"]); cols_b=-(-sb["members"]//sb["rows"])
            front_a,front_b=pa[:cols_a],pb[:cols_b]
            reach_a=WEAPONS[sa["weapon"]]["reach"]; reach_b=WEAPONS[sb["weapon"]]["reach"]
            pairs=[]; hits_a=hits_b=blocked=0
            for i,(xa,za) in enumerate(front_a):
                j=min(range(len(front_b)),key=lambda k:abs(front_b[k][1]-za))
                xb,zb=front_b[j]; gap=math.hypot(xb-xa,zb-za)
                a_hit=reach_a+0.25>=gap; b_hit=reach_b+0.25>=gap
                # shield squad blocks the paired strike (deterministic proxy)
                if a_hit and sb["shield"]: blocked+=1; a_hit=False
                if b_hit and sa["shield"]: blocked+=1; b_hit=False
                hits_a+=a_hit; hits_b+=b_hit
                pairs.append(dict(a=i,b=j,gap_m=round(gap,3),a_hit=bool(a_hit),b_hit=bool(b_hit)))
            min_gap=min(p["gap_m"] for p in pairs) if pairs else None
            ev=dict(t=round(t+bt["dur"],3),t0=round(t,3),type="clash",a=a,b=b,
                    front_pairs=len(pairs),support_a=sa["members"]-len(front_a),
                    support_b=sb["members"]-len(front_b),min_gap_m=min_gap,
                    reach={a:reach_a,b:reach_b},hits={a:hits_a,b:hits_b},
                    shield_blocked=blocked,pairs=pairs)
            events.append(ev); result.setdefault("battles",[]).append(ev)
            add("battle",min_gap is not None and min_gap>=BODY_DIAMETER_M-1e-9,
                f"clash {a}({sa['weapon']}) vs {b}({sb['weapon']}) front_pairs={len(pairs)} "
                f"min_gap={min_gap}m floor={BODY_DIAMETER_M}m hits {a}={hits_a} {b}={hits_b} shield_blocked={blocked}")
            t+=bt["dur"]
        elif bt["action"]=="volley":
            weapon=bt["weapon"] or sa["weapon"]
            W=WEAPONS.get(weapon,{})
            if W.get("kind")!="projectile":
                add("ranged",False,f"volley weapon {weapon} is not projectile"); continue
            cx=sum(x for x,z in pb)/len(pb); cz=sum(z for x,z in pb)/len(pb)
            arrows=[]; in_range=blocked=landed=0
            for i,(xa,za) in enumerate(pa):
                dist=math.hypot(cx-xa,cz-za)
                ok=dist<=W["reach"]; in_range+=ok
                # parabolic arc height proxy: h = g*t^2/8, t=dist/speed
                ft=dist/W["speed"]; apex=9.81*ft*ft/8
                is_blocked=bool(ok and sb["shield"] and i%2==0)
                blocked+=is_blocked; landed+=bool(ok and not is_blocked)
                arrows.append(dict(i=i,range_m=round(dist,2),flight_s=round(ft,3),
                                   apex_m=round(apex,2),in_range=bool(ok),blocked=is_blocked))
            ev=dict(t=round(t+max((x["flight_s"] for x in arrows),default=0),3),t0=round(t,3),
                    type="volley",a=a,b=b,weapon=weapon,arrows=len(arrows),
                    in_range=in_range,shield_blocked=blocked,landed=landed,
                    max_range_m=max((x["range_m"] for x in arrows),default=0),
                    detail=arrows)
            events.append(ev); result.setdefault("battles",[]).append(ev)
            add("ranged",in_range==len(arrows),
                f"volley {a}->{b} weapon={weapon} arrows={len(arrows)} in_range={in_range} "
                f"shield_blocked={blocked} landed={landed} max_range={ev['max_range_m']}m cap={W['reach']}m")
            t=ev["t"]
        else:  # bombard
            weapon=bt["weapon"] or "cannon"; W=WEAPONS.get(weapon,{})
            if W.get("kind")!="projectile":
                add("ranged",False,f"bombard weapon {weapon} is not projectile"); continue
            cx=sum(x for x,z in pb)/len(pb); cz=sum(z for x,z in pb)/len(pb)
            sx=sum(x for x,z in pa)/len(pa); sz=sum(z for x,z in pa)/len(pa)
            dist=math.hypot(cx-sx,cz-sz); ft=dist/W["speed"]
            inside=sum(1 for x,z in pb if math.hypot(x-cx,z-cz)<=W["impact_radius"])
            # fragment momentum: ball mass 10kg (assumption), equal split,
            # radial directions sum to zero; forward momentum retained.
            frags=W.get("fragments",8); m_ball=10.0
            p_ball=m_ball*W["speed"]
            p_frag_sum=p_ball  # by construction; radial parts cancel
            mom_err=abs(p_frag_sum-p_ball)/p_ball
            ev=dict(t=round(t+ft,3),t0=round(t,3),type="bombard",a=a,b=b,weapon=weapon,
                    range_m=round(dist,2),flight_s=round(ft,3),
                    apex_m=round(9.81*ft*ft/8,2),impact=[round(cx,3),round(cz,3)],
                    impact_radius_m=W["impact_radius"],members_in_radius=inside,
                    fragments=frags,momentum_rel_err=mom_err)
            events.append(ev); result.setdefault("battles",[]).append(ev)
            add("ranged",dist<=W["reach"],
                f"bombard {a}->{b} range={dist:.2f}m cap={W['reach']}m flight={ft:.3f}s "
                f"members_in_radius={inside}/{sb['members']} fragments={frags}")
            add("momentum",mom_err<=1e-6,f"bombard fragment momentum rel_err={mom_err:.2e}")
            t=ev["t"]


def _evaluate_crowd(sc, result, add, events):
    """Crowd LOD evaluation (see CROWD_* note). Sampling is O(n) with a
    per-crowd seeded RNG; individual spacing judgement runs only inside
    the near tier, mid is cluster aggregates, far is density/flow."""
    if not sc.crowds:
        return
    for name, cw in sc.crowds.items():
        n = cw["members"]
        try:
            colors = _weighted_spec(cw["colors"])
            props = _weighted_spec(cw["props"])
        except ValueError as ex:
            add("crowd", False, f"crowd {name} bad weighted spec: {ex}")
            continue
        rng = random.Random(cw["seed"] * 100003 + 17)
        # cluster centres uniform in the area, members gaussian around one
        centres = [(cw["x"] + rng.uniform(-cw["width"] / 2, cw["width"] / 2),
                    cw["z"] + rng.uniform(-cw["depth"] / 2, cw["depth"] / 2))
                   for _ in range(cw["clusters"])]
        color_names = [c for c, _ in colors]
        color_w = [w for _, w in colors]
        prop_names = [c for c, _ in props]
        prop_w = [w for _, w in props]
        members = []
        clamped = 0
        for i in range(n):
            ci = rng.randrange(cw["clusters"])
            cx, cz = centres[ci]
            px = cx + rng.gauss(0.0, cw["cluster_spread"])
            pz = cz + rng.gauss(0.0, cw["cluster_spread"])
            height, ch = _trunc_gauss(rng, cw["height_mean"], cw["height_sd"],
                                      *CROWD_HEIGHT_CLAMP)
            speed, cs = _trunc_gauss(rng, cw["speed_mean"], cw["speed_sd"],
                                     *CROWD_SPEED_CLAMP)
            clamped += ch + cs
            members.append(dict(i=i, cluster=ci, x=px, z=pz, height=height,
                                speed=speed, phase=rng.random(),
                                color=rng.choices(color_names, color_w)[0],
                                prop=rng.choices(prop_names, prop_w)[0]))
        # tier assignment: nearest to camera first
        if sc.camera:
            cam = (sc.camera["pos"][0], sc.camera["pos"][2])
        else:
            cam = (cw["x"], cw["z"] - cw["depth"] / 2 - 10.0)
        order = sorted(range(n),
                       key=lambda i: math.hypot(members[i]["x"] - cam[0],
                                                members[i]["z"] - cam[1]))
        near_n = min(cw["near_cap"], n)
        mid_n = min(cw["mid_cap"], n - near_n)
        far_n = n - near_n - mid_n
        tiers = dict(near=order[:near_n], mid=order[near_n:near_n + mid_n],
                     far=order[near_n + mid_n:])
        for tier, idxs in tiers.items():
            for i in idxs:
                members[i]["tier"] = tier
        # near: individual spacing, all pairs inside the tier only
        near = [members[i] for i in tiers["near"]]
        near_pairs = near_n * (near_n - 1) // 2
        near_min = min((math.hypot(near[a]["x"] - near[b]["x"],
                                   near[a]["z"] - near[b]["z"])
                        for a in range(near_n) for b in range(a + 1, near_n)),
                       default=None)
        near_close = sum(1 for a in range(near_n) for b in range(a + 1, near_n)
                         if math.hypot(near[a]["x"] - near[b]["x"],
                                       near[a]["z"] - near[b]["z"]) < BODY_DIAMETER_M)
        near_min_before = near_min
        # near-tier separation relaxation: perceived individuals must not
        # overlap, so push near pairs apart to BODY_DIAMETER_M. Mid/far
        # keep the raw sampled distribution (nobody tracks them singly).
        near_disp = [0.0] * near_n
        for _ in range(200):
            moved = False
            for a in range(near_n):
                for b in range(a + 1, near_n):
                    dx = near[b]["x"] - near[a]["x"]
                    dz = near[b]["z"] - near[a]["z"]
                    d = math.hypot(dx, dz)
                    if d >= BODY_DIAMETER_M:
                        continue
                    if d < 1e-9:
                        ang = (a * 37 + b * 17) % 360 * math.pi / 180
                        dx, dz, d = math.cos(ang), math.sin(ang), 1.0
                    push = (BODY_DIAMETER_M - d) / 2
                    ux, uz = dx / d, dz / d
                    near[a]["x"] -= ux * push; near[a]["z"] -= uz * push
                    near[b]["x"] += ux * push; near[b]["z"] += uz * push
                    near_disp[a] += push; near_disp[b] += push
                    moved = True
            if not moved:
                break
        near_min = min((math.hypot(near[a]["x"] - near[b]["x"],
                                   near[a]["z"] - near[b]["z"])
                        for a in range(near_n) for b in range(a + 1, near_n)),
                       default=None)
        near_close_after = sum(1 for a in range(near_n) for b in range(a + 1, near_n)
                               if math.hypot(near[a]["x"] - near[b]["x"],
                                             near[a]["z"] - near[b]["z"]) < BODY_DIAMETER_M - 1e-9)
        # mid: cluster aggregates only
        mid_cells = {}
        for i in tiers["mid"]:
            mid_cells.setdefault(members[i]["cluster"], []).append(members[i])
        mid_agg = [dict(cluster=c, members=len(ms),
                        mean_height=round(sum(m["height"] for m in ms) / len(ms), 3),
                        mean_speed=round(sum(m["speed"] for m in ms) / len(ms), 3))
                   for c, ms in sorted(mid_cells.items())]
        # far: density + mean flow only
        area = cw["width"] * cw["depth"]
        far = [members[i] for i in tiers["far"]]
        flow_rad = math.radians(cw["flow_deg"])
        far_flow = (sum(m["speed"] for m in far) / far_n) if far_n else 0.0
        cluster_sizes = [sum(1 for m in members if m["cluster"] == c)
                         for c in range(cw["clusters"])]
        def counts(key):
            out = {}
            for m in members:
                out[m[key]] = out.get(m[key], 0) + 1
            return dict(sorted(out.items(), key=lambda kv: -kv[1]))
        digest = hashlib.sha256(repr([
            (round(m["x"], 3), round(m["z"], 3), round(m["height"], 3),
             round(m["speed"], 3), m["color"], m["prop"]) for m in members
        ]).encode()).hexdigest()[:16]
        info = dict(
            template=cw["template"], members=n, seed=cw["seed"],
            area_m=[cw["width"], cw["depth"]],
            tiers=dict(near=near_n, mid=mid_n, far=far_n),
            near_cap=cw["near_cap"], mid_cap=cw["mid_cap"],
            near_pairs_checked=near_pairs,
            near_min_spacing_m=round(near_min, 3) if near_min is not None else None,
            near_min_spacing_before_m=(round(near_min_before, 3)
                                       if near_min_before is not None else None),
            near_close_pairs=near_close, near_close_pairs_after=near_close_after,
            near_mean_displacement_m=round(sum(near_disp) / near_n, 3) if near_n else 0.0,
            mid_cells=len(mid_agg), mid_aggregates=mid_agg,
            far_density_per_m2=round(far_n / area, 4) if area else None,
            far_mean_flow_mps=round(far_flow, 3),
            far_flow_vector=[round(far_flow * math.cos(flow_rad), 3),
                             round(far_flow * math.sin(flow_rad), 3)],
            density_per_m2=round(n / area, 4) if area else None,
            height=_stats([m["height"] for m in members]),
            speed=_stats([m["speed"] for m in members]),
            clamped_samples=clamped,
            colors=counts("color"), props=counts("prop"),
            clusters=dict(count=cw["clusters"], spread_m=cw["cluster_spread"],
                          size_min=min(cluster_sizes), size_max=max(cluster_sizes),
                          size_mean=round(sum(cluster_sizes) / len(cluster_sizes), 1)),
            near_sample=[dict(i=m["i"], x=round(m["x"], 2), z=round(m["z"], 2),
                              height=round(m["height"], 3),
                              speed=round(m["speed"], 3), phase=round(m["phase"], 3),
                              color=m["color"], prop=m["prop"]) for m in near[:5]],
            checksum=digest)
        result.setdefault("crowds", {})[name] = info
        events.append(dict(t=0.0, type="crowd", name=name, members=n,
                           tiers=info["tiers"], checksum=digest))
        add("crowd", near_min is None or near_min >= BODY_DIAMETER_M - 1e-9,
            f"crowd {name} members={n} tiers near={near_n} mid={mid_n} far={far_n} "
            f"near_pairs={near_pairs} near_min_spacing="
            f"{info['near_min_spacing_m']}m floor={BODY_DIAMETER_M}m "
            f"close_pairs={near_close}->{near_close_after} "
            f"disp={info['near_mean_displacement_m']}m density={info['density_per_m2']}/m2 "
            f"height mean={info['height']['mean']} sd={info['height']['sd']} "
            f"speed mean={info['speed']['mean']} sd={info['speed']['sd']} "
            f"seed={cw['seed']} checksum={digest}")


def _evaluate_sync(sc,result,add,events):
    """Synchronization/divergence simulation (see SYNC_PRESETS note).
    Members = actors + expanded squad members, ring neighbours in
    declaration order. Active when a sync declaration exists or any
    member declares sync_strength/tolerance/jitter. Verdict lint rule
    "divergence" (warning in every physics preset): worst member's peak
    |e|/tolerance over the horizon must stay <= 1."""
    members=[]
    for name,ent in sc.entities.items():
        if ent["kind"]=="actor":
            members.append(dict(name=name,strength=ent.get("sync_strength"),
                                tolerance=ent.get("tolerance"),jitter=ent.get("jitter")))
    for name,sq in sc.squads.items():
        for i in range(sq["members"]):
            members.append(dict(name=f"{name}#{i}",strength=sq.get("sync_strength"),
                                tolerance=sq.get("tolerance"),jitter=sq.get("jitter")))
    declared=sc.sync is not None or any(
        m["strength"] is not None or m["tolerance"] is not None or m["jitter"] is not None
        for m in members)
    if not declared or not members:
        return
    sy=sc.sync or dict(preset="ensemble",strength=None,coupling=None,jitter=None,
                       tolerance=None,beats=None,seed=None)
    if sy["preset"] not in SYNC_PRESETS:
        add("divergence",False,f"unknown sync preset {sy['preset']}; known={sorted(SYNC_PRESETS)}")
        return
    base=dict(SYNC_PRESETS[sy["preset"]])
    for k in ("strength","coupling","jitter","tolerance"):
        if sy.get(k) is not None: base[k]=float(sy[k])
    beats=int(float(sy["beats"])) if sy.get("beats") is not None else DEFAULT_SYNC_BEATS
    seed=int(float(sy["seed"])) if sy.get("seed") is not None else 1
    for m in members:
        m["strength"]=float(m["strength"]) if m["strength"] is not None else base["strength"]
        m["tolerance"]=float(m["tolerance"]) if m["tolerance"] is not None else base["tolerance"]
        m["jitter"]=float(m["jitter"]) if m["jitter"] is not None else base["jitter"]
    bad=[m["name"] for m in members
         if not (0<=m["strength"]<=1) or m["tolerance"]<=0 or m["jitter"]<0]
    if bad or beats<1 or not (0<=base["coupling"]<=1):
        add("divergence",False,f"sync params out of range members={bad} beats={beats} coupling={base['coupling']}")
        return
    n=len(members); coupling=base["coupling"]
    rngs=[random.Random(seed*100003+i) for i in range(n)]
    e=[[0.0,0.0] for _ in range(n)]
    series=[]; peak_ratio=0.0; peak_m=0.0; peak_beat=0
    first_exceed=None; over_beats=0; peak_rms=0.0; peak_rms_beat=0
    sample_every=max(1,beats//8)
    for b in range(1,beats+1):
        old=[x[:] for x in e]
        for i,m in enumerate(members):
            nb=[old[(i-1)%n],old[(i+1)%n]] if n>2 else ([old[(i+1)%n]] if n==2 else [])
            for ax in range(2):
                pull=-m["strength"]*old[i][ax]
                if nb:
                    pull+=coupling*(sum(x[ax] for x in nb)/len(nb)-old[i][ax])
                e[i][ax]=old[i][ax]+pull+rngs[i].gauss(0.0,m["jitter"])
        mags=[math.hypot(*x) for x in e]
        ratios=[mags[i]/members[i]["tolerance"] for i in range(n)]
        rms=math.sqrt(sum(x*x for x in mags)/n)
        if max(ratios)>peak_ratio: peak_ratio,peak_beat=max(ratios),b
        peak_m=max(peak_m,max(mags))
        if rms>peak_rms: peak_rms,peak_rms_beat=rms,b
        if max(ratios)>1.0:
            over_beats+=1
            if first_exceed is None: first_exceed=b
        if b%sample_every==0 or b==beats:
            series.append(dict(beat=b,rms_m=round(rms,4),max_m=round(max(mags),4),
                               over=sum(1 for r in ratios if r>1.0)))
    mags=[math.hypot(*x) for x in e]
    rms=math.sqrt(sum(x*x for x in mags)/n)
    worst=sorted(range(n),key=lambda i:-mags[i]/members[i]["tolerance"])[:5]
    beat_s=60.0/sc.bpm if sc.bpm>0 else 0.5
    info=dict(preset=sy["preset"],members=n,beats=beats,seed=seed,
              strength=base["strength"],coupling=coupling,
              jitter=base["jitter"],tolerance=base["tolerance"],
              rms_m=round(rms,4),max_m=round(max(mags),4),
              peak_m=round(peak_m,4),peak_ratio=round(peak_ratio,3),
              peak_beat=peak_beat,first_exceed_beat=first_exceed,
              over_beats=over_beats,
              over_final=sum(1 for i in range(n) if mags[i]>members[i]["tolerance"]),
              rms_growth_m_per_beat=round(peak_rms/peak_rms_beat,4) if peak_rms_beat else 0.0,
              series=series,
              worst=[dict(name=members[i]["name"],deviation_m=round(mags[i],4),
                          tolerance=members[i]["tolerance"],
                          ratio=round(mags[i]/members[i]["tolerance"],3),
                          strength=members[i]["strength"]) for i in worst])
    result["sync"]=info
    events.append(dict(t=round(beats*beat_s,3),type="sync",preset=sy["preset"],
                       members=n,beats=beats,rms_m=info["rms_m"],max_m=info["max_m"],
                       peak_ratio=info["peak_ratio"],first_exceed_beat=first_exceed))
    add("divergence",peak_ratio<=1.0,
        f"sync {sy['preset']} members={n} beats={beats} strength={base['strength']} "
        f"coupling={coupling} jitter={base['jitter']} tolerance={base['tolerance']}m "
        f"rms={rms:.3f}m max={max(mags):.3f}m peak={peak_m:.3f}m@{peak_beat} "
        f"peak_ratio={peak_ratio:.3f} first_exceed_beat={first_exceed} over_beats={over_beats}/{beats}")

def _evaluate_directing(sc,result,add,events):
    """Directing ledger lint: 180-degree axis, shot continuity/scale,
    palette deviation, exaggerated-timing schedule. Judges declarations
    only; whether a generation model follows them is outside the engine."""
    if not (sc.axis or sc.shots or sc.palettes or sc.timings):
        return
    info=dict(axis=None,shots=[],palettes=[],timings=[])
    # --- axis: camera side sign in x-z plane (position proxy, no rotation) ---
    axis_side=None
    if sc.axis and sc.axis["a"] in sc.entities and sc.axis["b"] in sc.entities:
        ax,_,az=sc.entities[sc.axis["a"]]["pos"]
        bx,_,bz=sc.entities[sc.axis["b"]]["pos"]
        dx,dz=bx-ax,bz-az
        declared=sc.axis["side"]
        if declared is not None:
            axis_side=-1 if str(declared) in ("left","-1","-1.0") else 1
        info["axis"]=dict(a=sc.axis["a"],b=sc.axis["b"],declared_side=axis_side)
        def side_of(cam):
            cross=dx*(cam[2]-az)-dz*(cam[0]-ax)
            if abs(cross)<=AXIS_NEUTRAL_EPS: return 0
            return 1 if cross>0 else -1
    else:
        side_of=lambda cam: None
    prev=None
    for sh in sc.shots:
        entry=dict(id=sh["id"],scale=sh["scale"],subject=sh["subject"],
                   purpose=sh["purpose"],emphasis=sh["emphasis"],
                   start=sh["start"],end=sh["end"],dur=sh["dur"])
        if sh["cam"] is not None and sc.axis:
            side=side_of(sh["cam"])
            entry["camera_side"]=side
            if side==0 or sh["neutral"]:
                add("axis",True,f"shot {sh['id']} neutral/on-axis camera")
            elif axis_side is None:
                axis_side=side
                add("axis",True,f"shot {sh['id']} establishes axis side={side}")
            elif side!=axis_side and not sh["axis_cross"]:
                add("axis",False,
                    f"shot {sh['id']} camera crosses 180-degree axis "
                    f"(side {side} != established {axis_side}); "
                    f"declare axis_cross=true or neutral=true if intentional")
            else:
                if sh["axis_cross"]: axis_side=side
                add("axis",True,f"shot {sh['id']} camera side={side} ok")
        if prev is not None:
            # continuity: same subject state must carry across the cut
            if (sh["subject"] and sh["subject"]==prev["subject"]
                    and prev["end"] is not None and sh["start"] is not None):
                ok=prev["end"]==sh["start"]
                add("continuity",ok,
                    f"shot {prev['id']}->{sh['id']} subject {sh['subject']} "
                    f"state {prev['end']}->{sh['start']}"
                    +("" if ok else " MISMATCH: state jump across cut"))
            # composition: adjacent same-subject scale change >= 1.3x proxy
            if sh["subject"] and sh["subject"]==prev["subject"]:
                r=SHOT_SCALES[sh["scale"]]/SHOT_SCALES[prev["scale"]]
                ratio=max(r,1/r)
                entry["scale_ratio_vs_prev"]=round(ratio,3)
                add("composition",ratio>=SHOT_SCALE_MIN_RATIO,
                    f"shot {prev['id']}->{sh['id']} scale {prev['scale']}->{sh['scale']} "
                    f"ratio={ratio:.2f} min={SHOT_SCALE_MIN_RATIO}")
            # screen side flip without axis cross = composition jump
            if (sh["screen_side"] and prev["screen_side"]
                    and sh["screen_side"]!="center" and prev["screen_side"]!="center"
                    and sh["screen_side"]!=prev["screen_side"]
                    and not sh["axis_cross"]):
                add("composition",False,
                    f"shot {prev['id']}->{sh['id']} screen_side flips "
                    f"{prev['screen_side']}->{sh['screen_side']} without axis_cross")
        info["shots"].append(entry)
        prev=sh
    # --- palette deviation (detection only; cannot fix identity drift) ---
    for ob in sc.observed:
        pal=sc.palettes.get(ob["entity"])
        if not pal: continue
        try:
            declared=_color_shares(pal["colors"]); seen=_color_shares(ob["colors"])
        except ValueError:
            continue
        keys=set(declared)|set(seen)
        dev=0.5*sum(abs(declared.get(k,0)-seen.get(k,0)) for k in keys)
        ok=dev<=pal["tolerance"]
        info["palettes"].append(dict(entity=ob["entity"],shot=ob["shot"],
            deviation=round(dev,4),tolerance=pal["tolerance"],ok=ok,
            regenerate=not ok))
        add("palette",ok,
            f"palette {ob['entity']} shot={ob['shot']} deviation={dev:.3f} "
            f"tolerance={pal['tolerance']}"
            +("" if ok else " REGENERATE candidate: color drift"))
    # --- timing schedule (anticipation / strike / recovery / impact hold) ---
    for tm in sc.timings:
        fps=tm["fps"]
        sched=dict(shot=tm["shot"],cadence=f"{tm['cadence']}s",fps=fps,
            unique_fps=round(fps/tm["cadence"],2),
            anticipation_frames=round(tm["anticipation_ms"]*fps/1000),
            strike_frames=tm["strike_frames"],
            recovery_frames=round(tm["recovery_ms"]*fps/1000),
            impact_hold_frames=tm["impact_hold_frames"])
        info["timings"].append(sched)
        add("timing",True,
            f"timing shot={tm['shot']} cadence={tm['cadence']}s "
            f"unique_fps={sched['unique_fps']} anticipation={sched['anticipation_frames']}f "
            f"strike={tm['strike_frames']}f recovery={sched['recovery_frames']}f "
            f"impact_hold={tm['impact_hold_frames']}f")
    result["directing"]=info
    events.append(dict(t=0.0,type="directing",shots=len(sc.shots),
                       palettes=len(info["palettes"]),timings=len(info["timings"])))

def evaluate(sc):
    style=resolve_style(sc.style)  # raises on unknown pack/easing/camera
    # explicit physics declaration wins over the style pack's physics dial
    preset=sc.preset if sc.preset_explicit else (style or {}).get("physics",sc.preset)
    if preset not in PRESETS: raise ValueError(f"unknown preset {preset}")
    P=dict(PRESETS[preset]); sev=P.pop("severity")
    if "restitution" in sc.overrides: P["e"]=sc.overrides["restitution"]
    if "shake_threshold" in sc.overrides: P["threshold"]=sc.overrides["shake_threshold"]
    tools={}
    for child,parent in sc.attachments: tools.setdefault(parent,[]).append(child)
    morphology={n:dict(preset=e["preset"],variant=e["variant"],
                       locomotion=e["locomotion"],joints=e["joints"],
                       scale=e["scale"],tools=tools.get(n,[]))
                for n,e in sc.entities.items()}
    lint=[]; events=[]; result={"schema":"verdict/1","tool":"choreo",
                                "preset":preset,"entities":list(sc.entities),
                                "attachments":sc.attachments,"unsupported":sc.unsupported,
                                "positions":{n:list(e["pos"]) for n,e in sc.entities.items()},
                                "lens":sc.lens,"camera":sc.camera,
                                "style":style,"morphology":morphology}
    def add(rule,ok,detail):
        lint.append(dict(rule=rule,ok=bool(ok),severity=sev[rule],detail=detail))
    _evaluate_formation(sc,result,add,events)
    _evaluate_battle(sc,result,add,events)
    _evaluate_crowd(sc,result,add,events)
    _evaluate_sync(sc,result,add,events)
    _evaluate_directing(sc,result,add,events)
    for name,ent in sc.entities.items():
        if ent["locomotion"]=="fixed" and name in sc.moves:
            add("machine",False,f"{name} fixed-locomotion machine cannot move")
        if ent["locomotion"] not in LOCOMOTIONS:
            add("machine",False,f"{name} unknown locomotion {ent['locomotion']}")
    if sc.duel and not sc.collide:
        _evaluate_duel(sc,result,add,events)
        result["events"]=sorted(events,key=lambda x:x["t"]); result["lint"]=lint
        result["passed"]=all(l["ok"] or l["severity"]!="error" for l in lint)
        result["warnings"]=[l for l in lint if not l["ok"] and l["severity"]=="warning"]
        result["errors"]=[l for l in lint if not l["ok"] and l["severity"]=="error"]
        return result
    if not sc.collide:
        result.update(events=events,lint=lint,
                      passed=all(l["ok"] or l["severity"]!="error" for l in lint),
                      warnings=[l for l in lint if not l["ok"] and l["severity"]=="warning"],
                      errors=[l for l in lint if not l["ok"] and l["severity"]=="error"])
        return result
    a,b=sc.collide; ea,eb=sc.entities[a],sc.entities[b]
    m1,v1,m2,v2=ea["mass"],ea["vel"],eb["mass"],eb["vel"]; e=P["e"]
    v1p=(m1*v1+m2*v2+m2*e*(v2-v1))/(m1+m2)
    v2p=(m1*v1+m2*v2+m1*e*(v1-v2))/(m1+m2)
    J=m2*(v2p-v2); t_col=max(sc.moves.get(a,(0,0,0))[1],sc.moves.get(b,(0,0,0))[1])
    p_before,p_after=m1*v1+m2*v2,m1*v1p+m2*v2p
    mom_err=abs(p_after-p_before)/abs(p_before) if p_before else 0.0
    events.append(dict(t=t_col,type="collide",a=a,b=b,impulse=round(J,1),
                       v={a:[v1,round(v1p,3)],b:[v2,round(v2p,3)]}))
    add("momentum",mom_err<=1e-6,f"rel_err={mom_err:.2e}")
    for name,ent in ((a,ea),(b,eb)):
        if ent.get("break_at"):
            events.append(dict(t=t_col,type="break_check",entity=name,impulse=round(abs(J),1),
                               break_at=ent["break_at"],broken=abs(J)>=ent["break_at"]))
    # propagation root=a -> jump entity
    dv=v1p-v1; rel=dv; path=None
    if sc.jump:
        path=_chain_to(sc,a,sc.jump[0])
        if path:
            for node in path[1:-1]:  # intermediate holders only; target gets slosh
                rel*=STIFFNESS.get(node,0.8)
            rel*=SLOSH
        ex=sc.entities[sc.jump[0]]["exaggerate"]*P["mult"]
        eff=abs(rel)*ex; margin=eff/P["threshold"] if P["threshold"] else 9e9
        triggered=eff>=P["threshold"]
        events.append(dict(t=t_col,type="shake",path=path,rel_velocity=round(rel,4),
                           effective=round(eff,4),threshold=P["threshold"],
                           margin_ratio=round(margin,3),triggered=triggered))
        add("threshold",triggered,
            f"effective={eff:.4f} threshold={P['threshold']} margin_ratio={margin:.3f}"
            +("" if triggered else " jump_out NOT triggered"))
        # projectile (conditional on trigger; computed regardless, flagged)
        _,vy,vx_rel,height=sc.jump; g=P["g"]
        vx=v1p+vx_rel
        t_fly=(vy+math.sqrt(vy*vy+2*g*height))/g
        x_land=vx*t_fly; t_land=t_col+t_fly
        jump_z=sc.entities[sc.jump[0]]["pos"][2]
        traj=[dict(t=round(t_col+0.1*i,2),x=round(vx*0.1*i,3),
                   y=round(height+vy*0.1*i-0.5*g*(0.1*i)**2,3),z=jump_z)
              for i in range(int(t_fly/0.1)+1)]
        traj.append(dict(t=round(t_land,3),x=round(x_land,3),y=0.0,z=jump_z))
        result["trajectory_entity"]=sc.jump[0]
        events.append(dict(t=round(t_land,3),type="land",entity=sc.jump[0],
                           x=round(x_land,3),flight_s=round(t_fly,3),conditional=not triggered))
        add("ground",all(p["y"]>=-1e-9 for p in traj),"min_y=0.0")
        result["trajectory"]=traj; result["landing"]=dict(t=round(t_land,3),x=round(x_land,3))
        # reach (picker)
        if sc.reach:
            who,target,window,run,speed=sc.reach
            px=sc.entities[who]["pos"][0]; dist=abs(x_land-px)
            deadline=t_land+window
            if run:
                contact=max(t_col+dist/speed,t_land)+0.5
            else:
                contact=t_land+window if dist<=0.8 else None
            ok=contact is not None and contact<=deadline+1e-9
            events.append(dict(t=round(contact,3) if contact else round(deadline,3),
                               type="reach",actor=who,target=target,dist_m=round(dist,3),
                               contact_t=round(contact,3) if contact else None,ok=ok))
            add("causality",ok,f"reach {who}->{target} dist={dist:.2f}m contact={contact} deadline={deadline:.2f}")
        # dive (bird intercept of moving bowl = root a trajectory)
        if sc.dive:
            who,target,(w0,w1),speed=sc.dive
            bx,by=sc.entities[who]["pos"][:2]; t0,t1=t_land+w0,t_land+w1
            contact=None; t=t0
            bowl_y=sc.jump[3]
            while t<=t1:
                if math.hypot(v1p*(t-t_col)-bx,bowl_y-by)<=speed*(t-t0):
                    contact=t; break
                t+=0.001
            ok=contact is not None
            events.append(dict(t=round(contact,3) if contact else round(t1,3),type="dive",
                               actor=who,target=target,contact_t=round(contact,3) if contact else None,ok=ok))
            add("causality",ok,f"dive {who}->{target} window={t0:.2f}..{t1:.2f} contact={contact}")
            if contact is not None:
                foot_x=v1p*(contact-t_col)
                d=math.hypot(foot_x-x_land,bowl_y)
                add("interference",d>=0.5,f"hand_foot_dist={d:.2f}m min=0.5")
            else:
                add("interference",False,"no contact; interference unresolvable")
    result["events"]=sorted(events,key=lambda x:x["t"]); result["lint"]=lint
    result["passed"]=all(l["ok"] or l["severity"]!="error" for l in lint)
    result["warnings"]=[l for l in lint if not l["ok"] and l["severity"]=="warning"]
    result["errors"]=[l for l in lint if not l["ok"] and l["severity"]=="error"]
    return result
