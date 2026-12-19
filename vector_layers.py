#!/usr/bin/env python3
"""Vector layer state engine: style / background / camera (+ affect, subject).

Design source: ``docs/vector-layer-design-20261219.md`` (2026-12-19).
This module is the engine half of that design (section 3): style, background
and camera are handled like physical objects — a state vector with velocity,
declared coupling edges and invariant projection.  It is NOT a generator:
whether a generation model obeys the compiled prompt is a separate problem
(design section 5.1) and is not measured here.

State model (design section 3)::

    layer_state[L](t) in R^dL    # style 16, background 12, camera 9,
                                 # affect 8, subject 6  (51 dims total)
    v[L](t+1) = v[L](t)
                + sum_edges gain * transfer(dState[from](t - lag))
                - damping * v[L](t)
    state[L](t+1) = project_invariants(state[L](t) + v[L](t+1))

``dState[from]`` is the source channel's deviation from its rest anchor
(``state[from] - anchor[from]``; anchor is 0 for the dynamic channels, so a
steady pan keeps a non-zero camera velocity and therefore non-zero parallax —
a frame *difference* would make a steady pan produce zero parallax).
``transfer`` kinds (design section 3):

- ``linear``         y = x
- ``saturating``     y = tanh(k * x)
- ``impulse_decay``  peak-hold decay: y(t) = max(x(t), decay * y(t-1))
- ``spring``         y = target_dev - current_target_dev  (spring tracker;
                     the edge ``gain`` is the spring stiffness, layer damping
                     is the friction, so camera.velocity tracks subject.velocity)
- ``hold_step``      sample-and-hold every ``hold_frames`` frames
                     (animation frame hold; scaled by the dial hold_scale)

Edges exist ONLY where declared: ``{from, to, gain, lag_frames, transfer,
clamp}`` (optional per-edge ``decay`` / ``k`` / ``hold_frames``).

Invariant projection (``project_invariants``):

- style: anchor radius ceiling (identity drift limit), anchor restore (decay
  back after a shock), palette shares non-negative and sum to 1.
- camera: ``axis_side`` sign fixed to the declared anchor (+1 / -1).
- background: parallax is a function of camera state — ``parallax =
  -k * camera.velocity`` (sign = -camera direction; k comes from the declared
  parallax_gain or the |gain| of the camera->background.parallax edge), the
  three depth layers carry ``parallax * depth_weight`` (near > mid > far) and
  the horizon stays inside ``horizon_range``.  The background layer's own
  environment term (wind, particle flow, fog, ambient) lives in its
  environment channels and never enters the parallax sign channels.
- affect: untouched (input layer from affectskill); affect may drive style
  through an edge, but a style -> affect edge is rejected (reverse inference
  ban, design sections 2 and 5.7).

Dials (``DIALS``) scale gain, clamp and hold length the same way the physics
presets scale exaggeration.  All numbers below (thresholds, dial scales,
defaults, presets) are ASSUMED starting values, not measurements, and were
tuned only against the synthetic simulation in design section 7.

Standard library only, deterministic: same declaration + inputs => identical
trajectories (no randomness anywhere).
"""

from __future__ import annotations

import copy
import math

SCHEMA = "vector-layers/1"
COMPILE_SCHEMA = "vector-compile/1"
VERDICT_SCHEMA = "verdict/1"

LAYERS = ("style", "background", "camera", "affect", "subject")
LAYER_DIMS = {"style": 16, "background": 12, "camera": 9, "affect": 8,
              "subject": 6}

CHANNELS = {
    # rendering grammar
    "style": [
        "intensity", "saturation", "line_width", "smear_length",
        "frame_hold", "grain",
        "palette_0", "palette_1", "palette_2", "palette_3",
        "contrast", "bloom", "chromatic_shift", "brush_jitter",
        "vignette", "temperature",
    ],
    # environment motion (camera-dependent parallax + own environment term)
    "background": [
        "parallax", "speed_near", "speed_mid", "speed_far",
        "horizon_y", "fog_density",
        "particle_flow_x", "particle_flow_y",
        "wind_x", "wind_y", "ambient_sway", "env_parallax",
    ],
    # viewpoint dynamics
    "camera": [
        "pos_x", "pos_y", "pos_z", "velocity", "vel_y", "vel_z",
        "accel", "lens_mm", "axis_side",
    ],
    # character interior state (input from affectskill)
    "affect": [
        "arousal", "valence", "tension", "anger", "fear", "joy",
        "sadness", "dominance",
    ],
    # physical object (input from choreo physics)
    "subject": [
        "pos_x", "pos_y", "velocity", "accel", "impact_energy", "facing",
    ],
}

INDEX = {layer: {name: i for i, name in enumerate(names)}
         for layer, names in CHANNELS.items()}
ALL_ADDRESSES = [f"{layer}.{name}" for layer in LAYERS
                 for name in CHANNELS[layer]]

TRANSFERS = ("linear", "saturating", "impulse_decay", "spring", "hold_step")

# Dials: same three names as the physics presets.  gain_scale multiplies edge
# gains, clamp_scale widens/narrows declared clamp bounds and hold_scale
# lengthens hold_step holds.  ASSUMED starting values (exaggeration
# progression mirrors engine.PRESETS mult 1.0 / 1.5 / 3.0).
DIALS = {
    "realistic": {"gain_scale": 1.0, "clamp_scale": 1.0, "hold_scale": 1.0},
    "cinematic": {"gain_scale": 1.35, "clamp_scale": 1.15, "hold_scale": 1.5},
    "cartoon": {"gain_scale": 2.0, "clamp_scale": 1.5, "hold_scale": 3.0},
}

# Assumed style anchor ceiling: the identity drift limit of a style vector.
# 0.35 is the design's anchor_radius example; a declared radius above 0.5 is
# rejected as "no meaningful anchor" (canvaslint shares this ceiling).
MAX_STYLE_ANCHOR_RADIUS = 0.5
DEFAULT_ANCHOR_RADIUS = 0.35
DEFAULT_ANCHOR_RESTORE = 0.015   # per frame, fraction of deviation pulled back
DEFAULT_IMPULSE_DECAY = 0.82
DEFAULT_HOLD_FRAMES = 2
DEFAULT_PARALLAX_GAIN = 0.8
DEFAULT_HORIZON_RANGE = [0.05, 0.95]
DEFAULT_PARALLAX_DEPTHS = [0.2, 0.5, 0.8]
PALETTE_SLOTS = 4
PARALLAX_SPEED_NAMES = ("speed_near", "speed_mid", "speed_far")

STYLE_ANCHOR_DEFAULT = {
    "intensity": 0.0, "saturation": 0.5, "line_width": 0.5,
    "smear_length": 0.0, "frame_hold": 0.0, "grain": 0.3,
    "palette_0": 0.6, "palette_1": 0.3, "palette_2": 0.1, "palette_3": 0.0,
    "contrast": 0.5, "bloom": 0.0, "chromatic_shift": 0.0,
    "brush_jitter": 0.2, "vignette": 0.0, "temperature": 0.0,
}

DEFAULT_LAYER_CONFIG = {
    "camera": {"damping": 0.35, "anchor": {"axis_side": 1.0}},
    "style": {"damping": 0.25, "anchor_radius": DEFAULT_ANCHOR_RADIUS,
              "anchor_restore": DEFAULT_ANCHOR_RESTORE,
              "palette_shares": [0.6, 0.3, 0.1]},
    "background": {"damping": 0.4,
                   "parallax_depths": list(DEFAULT_PARALLAX_DEPTHS),
                   "parallax_gain": None,   # None -> |gain| of camera->parallax edge
                   "horizon_range": list(DEFAULT_HORIZON_RANGE)},
    "affect": {"damping": 0.3},
    "subject": {"damping": 0.0},
}

# Variables a pixel proxy can measure vs variables that only exist in the
# declaration (design section 5.9).  Framecheck carries the same split.
MEASURABLE_VARIABLES = [
    "palette_share",
    "palette_drift_proxy",
    "background_layer_velocity",
    "parallax_sign",
    "parallax_depth_monotonicity",
    "camera_follow_lagged_correlation",
]
DECLARATION_ONLY_VARIABLES = [
    "style.line_width",
    "style.smear_length",
    "style.frame_hold",
    "style.saturation",
    "style.anchor_radius_identity_ceiling",
    "style_anchor_distance",
    "camera.axis_side",
    "coupling_gain",
    "transfer_kind",
    "lag_frames",
    "affect_state (style intensity is not emotion evidence)",
    "generator_compliance",
]


# ---------------------------------------------------------------------------
# address helpers
# ---------------------------------------------------------------------------

def parse_address(address):
    """'style.intensity' -> (layer, channel_index). Raises ValueError."""
    if not isinstance(address, str) or "." not in address:
        raise ValueError(f"channel address must be 'layer.channel', got {address!r}")
    layer, _, name = address.partition(".")
    if layer not in CHANNELS:
        raise ValueError(f"unknown layer '{layer}' in address '{address}' "
                         f"(known: {', '.join(LAYERS)})")
    if name not in INDEX[layer]:
        raise ValueError(f"unknown channel '{name}' on layer '{layer}' "
                         f"(known: {', '.join(CHANNELS[layer])})")
    return layer, INDEX[layer][name]


def _is_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def _num(value, name):
    if not _is_number(value):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return float(value)


# ---------------------------------------------------------------------------
# declaration validation (choreo-side mirror of the canvaslint vector rules)
# ---------------------------------------------------------------------------

def _lint_entry(rule, ok, severity, detail):
    return {"rule": rule, "ok": bool(ok), "severity": severity,
            "detail": detail}


def _edges_of(declaration):
    couplings = declaration.get("couplings") if isinstance(declaration, dict) else None
    if couplings is None:
        return []
    if not isinstance(couplings, list):
        return []
    return [e for e in couplings if isinstance(e, dict)]


def _dial_of(declaration, dial=None):
    if dial is not None:
        return dial
    if isinstance(declaration, dict):
        value = declaration.get("dial")
        return value or "realistic"
    return "realistic"


def _edge_gain_eff(edge, dial_name):
    """Gain after the dial gain_scale (no validation; returns None if bad)."""
    gain = edge.get("gain", 1.0)
    if not _is_number(gain):
        return None
    scales = DIALS.get(dial_name) or DIALS["realistic"]
    return float(gain) * scales["gain_scale"]


def find_cycles(edges):
    """Enumerate simple cycles in the edge graph.

    ``edges``: list of dicts with ``from``/``to`` address strings.
    Returns a list of cycles; each cycle is a list of edge indices in path
    order (edge i goes from cycle node to the next).  Multi-edges are kept
    as distinct cycles.  Deterministic (sorted node order).
    """
    adjacency = {}
    nodes = set()
    for i, e in enumerate(edges):
        src, dst = e.get("from"), e.get("to")
        adjacency.setdefault(src, []).append((dst, i))
        nodes.add(src)
        nodes.add(dst)
    cycles = []
    for start in sorted(nodes, key=str):
        stack = [(start, [start], [], {start})]
        while stack:
            node, path, edge_ids, seen = stack.pop()
            for nxt, eid in sorted(adjacency.get(node, []),
                                   key=lambda item: (str(item[0]), item[1])):
                if nxt == start and edge_ids:
                    cycles.append(edge_ids + [eid])
                elif nxt not in seen and str(nxt) >= str(start):
                    stack.append((nxt, path + [nxt], edge_ids + [eid],
                                  seen | {nxt}))
    return cycles


def _cycle_nodes(cycle, edges):
    nodes = [edges[i]["from"] for i in cycle]
    return nodes + [edges[cycle[-1]]["to"]]


def validate_declaration(declaration, dial=None):
    """Lint a vector-layer declaration (design sections 5 and 6).

    Returns the common verdict/1 shape (passed/lint/errors/warnings).  Rules
    mirror what canvaslint checks on the text declaration:

    - coupling_cycle_divergence : cycle whose sum |gain| > 1 (error, blocked)
    - coupling_cycle            : any cycle with sum |gain| <= 1 (warning)
    - coupling_channel_unknown / coupling_transfer_unknown / coupling_format
    - background_parallax_sign  : edge into background.parallax whose gain is
                                  not negative (sign must be -camera direction)
    - background_independent    : background declared independent, or a
                                  non-camera edge into parallax speed channels
    - background_depth_order    : parallax_depths not strictly increasing
    - camera_axis_side_conflict : conflicting / non +-1 axis_side anchors
    - camera_axis_side_fixed    : edge targeting camera.axis_side
    - style_anchor_radius_exceeded : anchor_radius > MAX_STYLE_ANCHOR_RADIUS
    - style_anchor_missing      : anchor_radius null (drift ceiling off)
    - style_palette_shares_invalid / _normalized
    - affect_reverse_inference  : edge from style.* to affect.* (banned)
    - fixed_anchor_missing      : every one of the 5 layers has an incoming
                                  edge (no fixed anchor layer left, warning)
    """
    if not isinstance(declaration, dict):
        declaration = {}
    dial_name = _dial_of(declaration, dial)
    lint = []

    def add(rule, ok, severity, detail):
        lint.append(_lint_entry(rule, ok, severity, detail))

    if dial_name not in DIALS:
        add("dial_unknown", False, "error",
            f"unknown dial {dial_name!r} (known: {', '.join(DIALS)})")
        dial_name = "realistic"

    layers = declaration.get("layers") if isinstance(declaration.get("layers"), dict) else {}
    for name in layers:
        if name not in CHANNELS:
            add("layer_unknown", False, "error", f"unknown layer {name!r}")

    couplings = declaration.get("couplings")
    if couplings is not None and not isinstance(couplings, list):
        add("coupling_format", False, "error", "couplings must be a list")
        couplings = []
    couplings = couplings or []

    valid_edges = []
    for i, edge in enumerate(couplings):
        src = f"couplings[{i}]"
        if not isinstance(edge, dict):
            add("coupling_format", False, "error", f"{src} must be an object")
            continue
        ok = True
        for key in ("from", "to"):
            try:
                parse_address(edge.get(key))
            except ValueError as exc:
                add("coupling_channel_unknown", False, "error",
                    f"{src}.{key}: {exc}")
                ok = False
        transfer = edge.get("transfer", "linear")
        if transfer not in TRANSFERS:
            add("coupling_transfer_unknown", False, "error",
                f"{src}.transfer {transfer!r} (known: {', '.join(TRANSFERS)})")
            ok = False
        gain = edge.get("gain", 1.0)
        if not _is_number(gain):
            add("coupling_gain", False, "error",
                f"{src}.gain must be a number, got {gain!r}")
            ok = False
        lag = edge.get("lag_frames", 0)
        if not (isinstance(lag, int) and not isinstance(lag, bool) and lag >= 0):
            add("coupling_lag", False, "error",
                f"{src}.lag_frames must be an integer >= 0, got {lag!r}")
            ok = False
        clamp = edge.get("clamp")
        if clamp is not None:
            if _is_number(clamp):
                clamp_ok = float(clamp) > 0
            elif (isinstance(clamp, (list, tuple)) and len(clamp) == 2
                  and all(_is_number(c) for c in clamp) and clamp[0] < clamp[1]):
                clamp_ok = True
            else:
                clamp_ok = False
            if not clamp_ok:
                add("coupling_clamp", False, "error",
                    f"{src}.clamp must be a positive number or [lo, hi] with lo < hi")
                ok = False
        if ok:
            valid_edges.append(edge)

    # ---- cycle / divergence (design 5.2, acceptance test 6.1)
    cycles = find_cycles(valid_edges)
    dial_scale = DIALS[dial_name]["gain_scale"]
    worst = None
    for cyc in cycles:
        total = sum(abs(float(valid_edges[i].get("gain", 1.0)))
                    for i in cyc) * dial_scale
        path = _cycle_nodes(cyc, valid_edges)
        if total > 1.0 + 1e-9:
            add("coupling_cycle_divergence", False, "error",
                f"cycle {' -> '.join(path)} has sum|gain| {total:.3f} > 1 "
                f"(dial {dial_name} scale {dial_scale}): feedback divergence risk")
            worst = total if worst is None else max(worst, total)
        else:
            add("coupling_cycle", False, "warning",
                f"cycle {' -> '.join(path)} has sum|gain| {total:.3f} <= 1; "
                "allowed but oscillation risk grows with lag_frames")
    if not cycles:
        add("coupling_cycle_divergence", True, "error", "no coupling cycle")

    # ---- background parallax dependency (design 5.6, 6.3)
    bg_cfg = layers.get("background") if isinstance(layers.get("background"), dict) else {}
    if bg_cfg.get("independent"):
        add("background_independent", False, "error",
            "background declared as an independent layer; parallax must be a "
            "camera-dependent function (sign = -camera direction) + own env term")
    parallax_targets = ("background.parallax",) + tuple(
        f"background.{n}" for n in PARALLAX_SPEED_NAMES)
    for i, edge in enumerate(valid_edges):
        try:
            src_layer, _ = parse_address(edge.get("from"))
            dst_layer, _ = parse_address(edge.get("to"))
        except ValueError:
            continue
        to_addr = edge.get("to")
        if to_addr in parallax_targets:
            if src_layer != "camera":
                add("background_independent", False, "error",
                    f"couplings[{i}] drives {to_addr} from {edge.get('from')}; "
                    "parallax channels are camera-dependent only (use env "
                    "channels particle_flow/wind/fog/ambient for the own env term)")
            elif to_addr == "background.parallax" and float(edge.get("gain", 1.0)) >= 0:
                add("background_parallax_sign", False, "error",
                    f"couplings[{i}] {edge.get('from')} -> background.parallax "
                    f"gain {edge.get('gain')} >= 0: parallax sign must be "
                    "-camera direction (negative gain)")
    bg_depths = bg_cfg.get("parallax_depths", DEFAULT_PARALLAX_DEPTHS)
    if (not isinstance(bg_depths, (list, tuple)) or len(bg_depths) != 3
            or not all(_is_number(d) and float(d) > 0 for d in bg_depths)
            or not (bg_depths[0] < bg_depths[1] < bg_depths[2])):
        add("background_depth_order", False, "error",
            f"parallax_depths must be 3 positive depths near < mid < far, got {bg_depths!r}")
    else:
        add("background_depth_order", True, "error", "parallax_depths increasing")

    # ---- camera axis_side (design 6.3 / 5.6)
    cam_cfg = layers.get("camera") if isinstance(layers.get("camera"), dict) else {}
    cam_anchor = cam_cfg.get("anchor") if isinstance(cam_cfg.get("anchor"), dict) else {}
    axis_values = []
    if "axis_side" in cam_anchor:
        axis_values.append(cam_anchor["axis_side"])
    if "axis_side" in cam_cfg:
        axis_values.append(cam_cfg["axis_side"])
    signs = set()
    for value in axis_values:
        if not _is_number(value) or float(value) == 0:
            add("camera_axis_side_conflict", False, "error",
                f"camera.axis_side must be +1 or -1, got {value!r}")
        else:
            signs.add(1 if float(value) > 0 else -1)
    if len(signs) > 1:
        add("camera_axis_side_conflict", False, "error",
            f"camera.axis_side declared with conflicting signs {sorted(signs)}")
    elif not signs:
        add("camera_axis_side_conflict", True, "error", "camera.axis_side default +1")
    else:
        add("camera_axis_side_conflict", True, "error", "camera.axis_side consistent")
    for i, edge in enumerate(valid_edges):
        if edge.get("to") == "camera.axis_side":
            add("camera_axis_side_fixed", False, "warning",
                f"couplings[{i}] targets camera.axis_side; the axis sign is a "
                "fixed anchor and projection resets it every frame")

    # ---- style anchor (design 5.4 / 6.2)
    style_cfg = layers.get("style") if isinstance(layers.get("style"), dict) else {}
    radius = style_cfg.get("anchor_radius", DEFAULT_ANCHOR_RADIUS)
    if radius is None:
        add("style_anchor_missing", False, "warning",
            "style.anchor_radius is null: no drift ceiling — long clips will drift")
    elif not _is_number(radius) or float(radius) < 0:
        add("style_anchor_radius_exceeded", False, "error",
            f"style.anchor_radius must be a number >= 0, got {radius!r}")
    elif float(radius) > MAX_STYLE_ANCHOR_RADIUS + 1e-9:
        add("style_anchor_radius_exceeded", False, "error",
            f"style.anchor_radius {radius} exceeds the assumed ceiling "
            f"{MAX_STYLE_ANCHOR_RADIUS}: identity drift is no longer bounded "
            "usefully (anchor radius is a ceiling, not a target)")
    else:
        add("style_anchor_radius_exceeded", True, "error",
            f"style.anchor_radius {radius} <= {MAX_STYLE_ANCHOR_RADIUS}")

    shares = style_cfg.get("palette_shares")
    if shares is not None:
        if (not isinstance(shares, (list, tuple))
                or len(shares) > PALETTE_SLOTS or len(shares) == 0
                or not all(_is_number(s) and float(s) >= 0 for s in shares)
                or sum(float(s) for s in shares) <= 0):
            add("style_palette_shares_invalid", False, "error",
                f"style.palette_shares must be 1..{PALETTE_SLOTS} non-negative "
                f"numbers, got {shares!r}")
        elif abs(sum(float(s) for s in shares) - 1.0) > 1e-6:
            add("style_palette_shares_normalized", False, "warning",
                f"style.palette_shares sum to {sum(float(s) for s in shares):.4f}, "
                "not 1; projection renormalises to sum = 1")
        else:
            add("style_palette_shares_invalid", True, "error", "palette shares sum to 1")

    # ---- affect reverse inference ban (design 2, 5.7)
    for i, edge in enumerate(valid_edges):
        try:
            src_layer, _ = parse_address(edge.get("from"))
            dst_layer, _ = parse_address(edge.get("to"))
        except ValueError:
            continue
        if src_layer == "style" and dst_layer == "affect":
            add("affect_reverse_inference", False, "error",
                f"couplings[{i}] {edge.get('from')} -> {edge.get('to')}: style "
                "intensity is not emotion evidence; style -> affect edges are banned")

    # ---- fixed anchor layer left (design 5.5)
    incoming_layers = set()
    for edge in valid_edges:
        try:
            incoming_layers.add(parse_address(edge.get("to"))[0])
        except ValueError:
            continue
    if len(incoming_layers) >= len(LAYERS):
        add("fixed_anchor_missing", False, "warning",
            "every layer has an incoming edge; keep at least one fixed anchor "
            "layer (usually far background or horizon) to avoid motion sickness")

    errors = [x for x in lint if not x["ok"] and x["severity"] == "error"]
    warnings = [x for x in lint if not x["ok"] and x["severity"] == "warning"]
    return {"schema": VERDICT_SCHEMA, "tool": "choreo.vector_layers",
            "passed": not errors, "dial": dial_name,
            "lint": lint, "errors": errors, "warnings": warnings,
            "edge_count": len(valid_edges), "cycle_count": len(cycles)}


# ---------------------------------------------------------------------------
# declaration normalisation
# ---------------------------------------------------------------------------

def _scale_clamp(clamp, scale):
    if clamp is None:
        return None
    if isinstance(clamp, (list, tuple)):
        return [float(clamp[0]) * scale, float(clamp[1]) * scale]
    return float(clamp) * scale


def _normalise_palette_shares(shares):
    values = [float(s) for s in (shares or [])][:PALETTE_SLOTS]
    values += [0.0] * (PALETTE_SLOTS - len(values))
    total = sum(values)
    if total <= 0:
        return [0.6, 0.3, 0.1, 0.0]
    return [v / total for v in values]


def _normalise_edges(declaration, dial_name):
    scales = DIALS.get(dial_name) or DIALS["realistic"]
    edges = []
    for raw in _edges_of(declaration):
        edge = {
            "from": raw.get("from"),
            "to": raw.get("to"),
            "gain": float(raw.get("gain", 1.0)),
            "lag_frames": int(raw.get("lag_frames", 0)),
            "transfer": raw.get("transfer", "linear"),
            "clamp": raw.get("clamp"),
        }
        if "decay" in raw:
            edge["decay"] = float(raw["decay"])
        if "k" in raw:
            edge["k"] = float(raw["k"])
        if "hold_frames" in raw:
            edge["hold_frames"] = int(raw["hold_frames"])
        edge["gain_eff"] = edge["gain"] * scales["gain_scale"]
        edge["clamp_eff"] = _scale_clamp(edge["clamp"], scales["clamp_scale"])
        hold = edge.get("hold_frames", DEFAULT_HOLD_FRAMES)
        edge["hold_frames_eff"] = max(1, int(round(hold * scales["hold_scale"])))
        edges.append(edge)
    return edges


def normalize_declaration(declaration, dial=None):
    """Fill defaults and compute effective (dial-scaled) edge values.

    Raises ValueError on structurally broken input; run validate_declaration
    first when the caller wants lint instead of exceptions.
    """
    declaration = copy.deepcopy(declaration) if isinstance(declaration, dict) else {}
    dial_name = _dial_of(declaration, dial)
    if dial_name not in DIALS:
        raise ValueError(f"unknown dial {dial_name!r}")

    layers_in = declaration.get("layers") if isinstance(declaration.get("layers"), dict) else {}
    layers = copy.deepcopy(DEFAULT_LAYER_CONFIG)
    for name, cfg in layers_in.items():
        if name not in layers:
            raise ValueError(f"unknown layer {name!r}")
        if not isinstance(cfg, dict):
            raise ValueError(f"layers.{name} must be an object")
        merged = copy.deepcopy(layers[name])
        for key, value in cfg.items():
            if key == "anchor" and isinstance(value, dict):
                merged.setdefault("anchor", {})
                merged["anchor"].update(value)
            else:
                merged[key] = copy.deepcopy(value)
        layers[name] = merged

    cam_cfg = layers["camera"]
    cam_anchor = cam_cfg.get("anchor")
    if not isinstance(cam_anchor, dict):
        cam_anchor = {}
    axis = cam_anchor.get("axis_side", cam_cfg.get("axis_side", 1.0))
    cam_anchor["axis_side"] = 1.0 if float(axis) >= 0 else -1.0
    cam_cfg["anchor"] = cam_anchor

    edges = _normalise_edges(declaration, dial_name)

    # parallax coefficient k: declared parallax_gain, else |gain_eff| of the
    # camera -> background.parallax edge, else default 0.8
    bg_cfg = layers["background"]
    k = bg_cfg.get("parallax_gain")
    if k is None:
        for edge in edges:
            if edge["to"] == "background.parallax" and str(edge["from"]).startswith("camera."):
                k = abs(edge["gain_eff"])
                break
    if k is None:
        k = DEFAULT_PARALLAX_GAIN
    bg_cfg["parallax_gain"] = float(k)

    depths = [float(d) for d in bg_cfg.get("parallax_depths", DEFAULT_PARALLAX_DEPTHS)]
    nearest = min(depths)
    # near layer moves most; weight_i = nearest_depth / depth_i (near = 1.0)
    bg_cfg["depth_weights"] = [nearest / d for d in depths]

    layers["style"]["palette_shares"] = _normalise_palette_shares(
        layers["style"].get("palette_shares"))

    anchors = {
        "style": _style_anchor(layers["style"]),
        "background": [0.0] * LAYER_DIMS["background"],
        "camera": [0.0] * LAYER_DIMS["camera"],
        "affect": [0.0] * LAYER_DIMS["affect"],
        "subject": [0.0] * LAYER_DIMS["subject"],
    }
    anchors["background"][INDEX["background"]["horizon_y"]] = float(
        bg_cfg.get("horizon_y", 0.5))
    anchors["camera"][INDEX["camera"]["axis_side"]] = cam_anchor["axis_side"]
    anchors["camera"][INDEX["camera"]["lens_mm"]] = float(
        cam_cfg.get("lens_mm", 35.0))

    return {
        "schema": SCHEMA,
        "dial": dial_name,
        "layers": layers,
        "couplings": edges,
        "anchors": anchors,
        "reference_frame": declaration.get("reference_frame", "auto"),
    }


def _style_anchor(style_cfg):
    anchor = [float(STYLE_ANCHOR_DEFAULT[ch]) for ch in CHANNELS["style"]]
    override = style_cfg.get("anchor") if isinstance(style_cfg.get("anchor"), dict) else {}
    for name, value in override.items():
        if name in INDEX["style"] and _is_number(value):
            anchor[INDEX["style"][name]] = float(value)
    shares = _normalise_palette_shares(style_cfg.get("palette_shares"))
    for slot, share in enumerate(shares):
        anchor[INDEX["style"][f"palette_{slot}"]] = share
    return anchor


# ---------------------------------------------------------------------------
# invariant projection (design section 3)
# ---------------------------------------------------------------------------

def project_invariants(state, config=None, anchors=None):
    """Project one frame of layer state onto the invariant set.

    ``state``: {layer: [floats]} (not modified; a projected copy is returned).
    ``config``: normalized declaration (from normalize_declaration) or None.
    ``anchors``: optional anchor dict (defaults to config["anchors"]).

    Returns ``(projected_state, violations)``.  Violations are only ever
    recorded when the projection had to repair a value that a declared
    coupling pushed out of the invariant set (e.g. an edge trying to flip
    camera.axis_side); under a valid declaration they are empty.
    """
    if config is None:
        config = normalize_declaration({})
    layers_cfg = config["layers"]
    anchors = anchors or config["anchors"]
    violations = []
    out = {layer: [float(x) for x in state[layer]] for layer in LAYERS}

    # ---- camera: axis_side fixed, lens positive
    cam = out["camera"]
    axis_anchor = anchors["camera"][INDEX["camera"]["axis_side"]]
    if cam[INDEX["camera"]["axis_side"]] != axis_anchor:
        violations.append({
            "rule": "camera_axis_side_fixed",
            "detail": "camera.axis_side was pushed off its anchor sign "
                      f"{axis_anchor:g}; projection reset it",
        })
        cam[INDEX["camera"]["axis_side"]] = axis_anchor
    if cam[INDEX["camera"]["lens_mm"]] <= 0:
        cam[INDEX["camera"]["lens_mm"]] = anchors["camera"][INDEX["camera"]["lens_mm"]]

    # ---- style: anchor restore -> palette normalisation -> anchor radius clamp
    style_cfg = layers_cfg["style"]
    style = out["style"]
    anchor = anchors["style"]
    restore = float(style_cfg.get("anchor_restore", DEFAULT_ANCHOR_RESTORE))
    dev = [(style[i] - anchor[i]) * (1.0 - restore) for i in range(LAYER_DIMS["style"])]
    style = [anchor[i] + dev[i] for i in range(LAYER_DIMS["style"])]

    pal_idx = [INDEX["style"][f"palette_{slot}"] for slot in range(PALETTE_SLOTS)]
    pal = [max(0.0, style[i]) for i in pal_idx]
    pal_total = sum(pal)
    if pal_total > 0:
        pal = [p / pal_total for p in pal]
    else:
        pal = [anchor[i] for i in pal_idx]
    for slot, i in enumerate(pal_idx):
        style[i] = pal[slot]

    radius = style_cfg.get("anchor_radius", DEFAULT_ANCHOR_RADIUS)
    dev = [style[i] - anchor[i] for i in range(LAYER_DIMS["style"])]
    if radius is not None:
        norm = math.sqrt(sum(d * d for d in dev))
        if norm > float(radius) + 1e-12:
            scale = float(radius) / norm
            dev = [d * scale for d in dev]
            style = [anchor[i] + dev[i] for i in range(LAYER_DIMS["style"])]
    out["style"] = style

    # ---- background: camera-dependent parallax + own env channels
    bg_cfg = layers_cfg["background"]
    bg = out["background"]
    cam_v = cam[INDEX["camera"]["velocity"]]
    k = float(bg_cfg.get("parallax_gain", DEFAULT_PARALLAX_GAIN))
    parallax = -k * cam_v
    bg[INDEX["background"]["parallax"]] = parallax
    for name, weight in zip(PARALLAX_SPEED_NAMES, bg_cfg["depth_weights"]):
        bg[INDEX["background"][name]] = parallax * weight
    lo, hi = bg_cfg.get("horizon_range", DEFAULT_HORIZON_RANGE)
    h_idx = INDEX["background"]["horizon_y"]
    if bg[h_idx] < float(lo) or bg[h_idx] > float(hi):
        violations.append({
            "rule": "background_horizon_range",
            "detail": f"horizon_y {bg[h_idx]:.4f} outside [{lo}, {hi}]; clamped",
        })
        bg[h_idx] = min(max(bg[h_idx], float(lo)), float(hi))
    f_idx = INDEX["background"]["fog_density"]
    bg[f_idx] = min(max(bg[f_idx], 0.0), 1.0)
    out["background"] = bg

    return out, violations


# ---------------------------------------------------------------------------
# transfers (design section 3)
# ---------------------------------------------------------------------------

def transfer_value(edge, x, memory, target_dev=0.0):
    """Apply one edge's transfer function to the lagged source deviation.

    ``edge``: normalized edge (transfer, gain_eff, ...).
    ``x``: dState[from](t - lag) = source channel deviation from its anchor.
    ``memory``: per-edge mutable dict (impulse decay / hold latch state).
    ``target_dev``: current target channel deviation (spring error).
    """
    kind = edge["transfer"]
    if kind == "linear":
        return x
    if kind == "saturating":
        k = float(edge.get("k", 1.0))
        return math.tanh(k * x)
    if kind == "impulse_decay":
        decay = float(edge.get("decay", DEFAULT_IMPULSE_DECAY))
        pulse = max(x, decay * memory.get("pulse", 0.0))
        memory["pulse"] = pulse
        return pulse
    if kind == "spring":
        return x - target_dev
    if kind == "hold_step":
        hold = int(edge.get("hold_frames_eff", DEFAULT_HOLD_FRAMES))
        count = memory.get("hold_count", 0)
        if "latched" not in memory or count == 0:
            memory["latched"] = x
        memory["hold_count"] = (count + 1) % max(1, hold)
        return memory["latched"]
    raise ValueError(f"unknown transfer {kind!r}")


def _apply_clamp(value, clamp):
    if clamp is None:
        return value
    if isinstance(clamp, (list, tuple)):
        return min(max(value, float(clamp[0])), float(clamp[1]))
    limit = float(clamp)
    return min(max(value, -limit), limit)


# ---------------------------------------------------------------------------
# evaluation: simulate layer trajectories
# ---------------------------------------------------------------------------

def _prepare_inputs(inputs, frames):
    """address -> list of length ``frames`` (scalar series broadcast)."""
    if inputs is None:
        return {}
    if not isinstance(inputs, dict):
        raise ValueError("inputs must be a dict of 'layer.channel' -> series")
    prepared = {}
    for address, series in inputs.items():
        parse_address(address)  # validates
        if _is_number(series):
            values = [float(series)] * frames
        elif isinstance(series, (list, tuple)):
            if len(series) == 1:
                values = [float(series[0])] * frames
            elif len(series) == frames:
                if not all(_is_number(v) for v in series):
                    raise ValueError(f"inputs[{address!r}] has a non-numeric value")
                values = [float(v) for v in series]
            else:
                raise ValueError(
                    f"inputs[{address!r}] length {len(series)} != frames {frames}")
        else:
            raise ValueError(f"inputs[{address!r}] must be a number or a list")
        prepared[address] = values
    return prepared


def _empty_state(anchors):
    return {layer: list(anchors[layer]) for layer in LAYERS}


def _apply_initial(state, initial, anchors):
    if not initial:
        return state
    if not isinstance(initial, dict):
        raise ValueError("initial must be {layer: {channel: value}}")
    for layer, channels in initial.items():
        if layer not in CHANNELS or not isinstance(channels, dict):
            raise ValueError(f"initial[{layer!r}] must be a channel dict")
        for name, value in channels.items():
            if name not in INDEX[layer]:
                raise ValueError(f"initial {layer}.{name}: unknown channel")
            state[layer][INDEX[layer][name]] = float(value)
    return state


def _pearson(a, b):
    n = len(a)
    if n < 2:
        return 0.0
    mean_a = sum(a) / n
    mean_b = sum(b) / n
    cov = sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b))
    var_a = sum((x - mean_a) ** 2 for x in a)
    var_b = sum((y - mean_b) ** 2 for y in b)
    if var_a <= 1e-18 or var_b <= 1e-18:
        return 0.0
    return cov / math.sqrt(var_a * var_b)


def lagged_correlation(a, b, max_lag=12):
    """Correlation of a[t] with b[t - lag] for lag 0..max_lag.

    Positive lag means ``a`` follows ``b`` (camera follows subject).  Best
    lag maximises |r|; zero-lag r is reported separately because an
    impulse-decay response has lower simultaneous correlation than lagged.
    """
    max_lag = max(0, int(max_lag))
    zero = _pearson(a, b)
    best_lag, best_r = 0, zero
    for lag in range(1, max_lag + 1):
        if len(a) - lag < 3:
            break
        r = _pearson(a[lag:], b[:len(b) - lag])
        if abs(r) > abs(best_r):
            best_lag, best_r = lag, r
    return {"zero_lag_r": round(zero, 6), "best_lag_frames": best_lag,
            "best_lag_r": round(best_r, 6), "max_lag_searched": max_lag}


def evaluate(declaration, inputs=None, frames=240, fps=24, dial=None,
             initial=None, series=True, max_lag=12):
    """Simulate the vector layer state from a declaration and driver series.

    ``declaration``: {dial?, layers?, couplings?, reference_frame?}.
    ``inputs``: {"subject.velocity": [..], ...} externally driven channels
                (a number = constant).  Channels with a driver are written
                from the series every frame; the rest evolve by the state
                equation.
    ``frames``: number of frames (default 240 = 10 s at 24 fps).
    Returns a vector-layers/1 dict: passed, lint/errors/warnings, metrics,
    anchors, dial, edge_count, invariant_violations and (series=True)
    ``channel_series`` {address: [per frame]}.

    Deterministic: same declaration + inputs => identical floats.
    """
    if not isinstance(frames, int) or frames < 2:
        raise ValueError("frames must be an integer >= 2")
    validation = validate_declaration(declaration, dial=dial)
    if not validation["passed"]:
        return {"schema": SCHEMA, "tool": "choreo.vector_layers",
                "passed": False, "dial": validation["dial"],
                "lint": validation["lint"], "errors": validation["errors"],
                "warnings": validation["warnings"], "rolled_back": True,
                "invariant_violations": [], "metrics": {},
                "edge_count": validation["edge_count"],
                "limit": "declaration blocked; no trajectory produced"}

    config = normalize_declaration(declaration, dial=dial)
    anchors = config["anchors"]
    layers_cfg = config["layers"]
    edges = config["couplings"]
    drivers = _prepare_inputs(inputs, frames)

    state = _empty_state(anchors)
    _apply_initial(state, initial, anchors)
    # frame 0 drivers
    for address, values in drivers.items():
        layer, idx = parse_address(address)
        state[layer][idx] = values[0]

    velocity = {layer: [0.0] * LAYER_DIMS[layer] for layer in LAYERS}
    memories = [{} for _ in edges]
    history = {layer: [list(state[layer])] for layer in LAYERS}
    invariant_violations = []

    # pre-parse edge addresses and anchor deviations
    edge_meta = []
    for edge in edges:
        src_layer, src_idx = parse_address(edge["from"])
        dst_layer, dst_idx = parse_address(edge["to"])
        edge_meta.append((src_layer, src_idx, dst_layer, dst_idx))

    for t in range(frames - 1):
        new_state = {layer: list(state[layer]) for layer in LAYERS}
        forces = {layer: [0.0] * LAYER_DIMS[layer] for layer in LAYERS}

        # 1) coupling contributions at step t -> t+1
        for k, edge in enumerate(edges):
            src_layer, src_idx, dst_layer, dst_idx = edge_meta[k]
            src_t = max(0, t - int(edge["lag_frames"]))
            x = history[src_layer][src_t][src_idx] - anchors[src_layer][src_idx]
            target_dev = state[dst_layer][dst_idx] - anchors[dst_layer][dst_idx]
            y = transfer_value(edge, x, memories[k], target_dev)
            contrib = edge["gain_eff"] * y
            contrib = _apply_clamp(contrib, edge["clamp_eff"])
            forces[dst_layer][dst_idx] += contrib

        # 2) velocity update + state integration
        for layer in LAYERS:
            damping = float(layers_cfg[layer].get("damping",
                                                  DEFAULT_LAYER_CONFIG[layer]["damping"]))
            dim = LAYER_DIMS[layer]
            for i in range(dim):
                address = f"{layer}.{CHANNELS[layer][i]}"
                if address in drivers:
                    new_state[layer][i] = drivers[address][t + 1]
                    velocity[layer][i] = 0.0
                    continue
                v_new = (velocity[layer][i] + forces[layer][i]
                         - damping * velocity[layer][i])
                velocity[layer][i] = v_new
                new_state[layer][i] = state[layer][i] + v_new

        # 3) invariant projection (reads the new camera velocity for parallax)
        new_state, frame_violations = project_invariants(new_state, config, anchors)
        if frame_violations:
            for item in frame_violations:
                item = dict(item, frame=t + 1)
                invariant_violations.append(item)

        state = new_state
        for layer in LAYERS:
            history[layer].append(list(state[layer]))

    channel_series = {}
    for layer in LAYERS:
        for i, name in enumerate(CHANNELS[layer]):
            channel_series[f"{layer}.{name}"] = [history[layer][t][i]
                                                 for t in range(frames)]

    metrics = _metrics(channel_series, config, frames, fps, max_lag)
    errors = [x for x in validation["lint"]
              if not x["ok"] and x["severity"] == "error"]
    warnings = [x for x in validation["lint"]
                if not x["ok"] and x["severity"] == "warning"]
    passed = (not errors) and (not invariant_violations)
    out = {
        "schema": SCHEMA,
        "tool": "choreo.vector_layers",
        "passed": passed,
        "dial": config["dial"],
        "frames": frames,
        "fps": fps,
        "duration_s": round((frames - 1) / fps, 4),
        "edge_count": len(edges),
        "lint": validation["lint"],
        "errors": errors,
        "warnings": warnings,
        "invariant_violations": invariant_violations,
        "metrics": metrics,
        "anchors": {layer: list(anchors[layer]) for layer in LAYERS},
        "limit": ("layer trajectory + invariants only; the design's section 7 "
                  "simulation is declaration-layer consistency — whether a "
                  "generator obeys the compiled prompt is not measured here"),
    }
    if series:
        out["channel_series"] = channel_series
    return out


def _metrics(channel_series, config, frames, fps, max_lag=12):
    """Simulation metrics mirroring design section 7's table."""
    cam_v = channel_series["camera.velocity"]
    subj_v = channel_series["subject.velocity"]
    impact = channel_series["subject.impact_energy"]
    style_int = channel_series["style.intensity"]
    bg = config["layers"]["background"]
    k = float(bg["parallax_gain"])
    weights = [float(w) for w in bg["depth_weights"]]
    parallax = channel_series["background.parallax"]
    speed_near = channel_series["background.speed_near"]
    speed_mid = channel_series["background.speed_mid"]
    speed_far = channel_series["background.speed_far"]

    error_sum = 0.0
    sign_ok = True
    monotone_ok = True
    eps = 1e-9
    for t in range(frames):
        expected = -k * cam_v[t]
        error_sum += abs(parallax[t] - expected)
        if cam_v[t] > eps:
            if parallax[t] > eps or speed_near[t] > eps or speed_mid[t] > eps or speed_far[t] > eps:
                sign_ok = False
        elif cam_v[t] < -eps:
            if parallax[t] < -eps or speed_near[t] < -eps or speed_mid[t] < -eps or speed_far[t] < -eps:
                sign_ok = False
        s = [abs(speed_near[t]), abs(speed_mid[t]), abs(speed_far[t])]
        if not (s[0] + 1e-9 >= s[1] and s[1] + 1e-9 >= s[2]):
            monotone_ok = False
        if s[0] > eps:
            # depth weights exactly determine the ratios; check them too
            if abs(s[1] - s[0] * weights[1] / weights[0]) > 1e-6 or \
                    abs(s[2] - s[0] * weights[2] / weights[0]) > 1e-6:
                monotone_ok = False

    anchor = config["anchors"]["style"]
    anchor_distance_max = 0.0
    for t in range(frames):
        dist = math.sqrt(sum(
            (channel_series[f"style.{name}"][t] - anchor[i]) ** 2
            for i, name in enumerate(CHANNELS["style"])))
        if dist > anchor_distance_max:
            anchor_distance_max = dist
    palette_sum_max_err = 0.0
    for t in range(frames):
        total = sum(channel_series[f"style.palette_{slot}"][t]
                    for slot in range(PALETTE_SLOTS))
        palette_sum_max_err = max(palette_sum_max_err, abs(total - 1.0))

    return {
        "camera_subject_velocity_correlation": round(_pearson(cam_v, subj_v), 6),
        "camera_subject_velocity_lagged": lagged_correlation(cam_v, subj_v, max_lag),
        "style_impact_correlation": round(_pearson(style_int, impact), 6),
        "style_impact_lagged": lagged_correlation(style_int, impact, max_lag),
        "style_anchor_distance_max": round(anchor_distance_max, 6),
        "style_anchor_radius": config["layers"]["style"].get("anchor_radius"),
        "style_palette_sum_max_error": round(palette_sum_max_err, 9),
        "background_parallax_error_mean": round(error_sum / frames, 9),
        "background_parallax_sign_ok": sign_ok,
        "background_parallax_depth_monotone": monotone_ok,
        "parallax_gain": k,
        "parallax_depth_weights": [round(w, 6) for w in weights],
        "frames": frames,
        "fps": fps,
    }


# ---------------------------------------------------------------------------
# genre presets (design section 8.1)
# ---------------------------------------------------------------------------

PRESETS = {
    "sword_clash": {
        "name": "sword_clash",
        "label": "검격",
        "dial": "cinematic",
        "description": (
            "검격 — 충격이 스타일 강도를 밀어올리고(impulse_decay) 각성이 채도를 "
            "올린다(saturating, lag 6). 카메라가 피사체 속도를 4프레임 지연 "
            "스프링 추종하고 배경 시차는 -0.8."),
        "layers": {
            "camera": {"anchor": {"axis_side": 1}, "damping": 0.35},
            "style": {"anchor_radius": 0.35,
                      "palette_shares": [0.6, 0.3, 0.1]},
            "background": {"parallax_depths": [0.2, 0.5, 0.8]},
        },
        "couplings": [
            {"from": "subject.velocity", "to": "camera.velocity",
             "gain": 0.65, "lag_frames": 4, "transfer": "spring"},
            {"from": "camera.velocity", "to": "background.parallax",
             "gain": -0.8, "lag_frames": 0, "transfer": "linear"},
            {"from": "subject.impact_energy", "to": "style.intensity",
             "gain": 0.25, "lag_frames": 0, "transfer": "impulse_decay"},
            {"from": "affect.arousal", "to": "style.saturation",
             "gain": 0.3, "lag_frames": 6, "transfer": "saturating"},
        ],
    },
    "chase": {
        "name": "chase",
        "label": "추격",
        "dial": "cinematic",
        "description": (
            "추격 — 카메라가 더 세게(gain 0.8, lag 3) 피사체를 따라붙고 배경 "
            "시차 -0.9, 피사체 속도가 스미어 길이를 직접 올린다. 두려움은 선 "
            "굵기, 각성은 채도로만 흐른다."),
        "layers": {
            "camera": {"anchor": {"axis_side": 1}, "damping": 0.22},
            "style": {"anchor_radius": 0.4,
                      "palette_shares": [0.5, 0.3, 0.2]},
            "background": {"parallax_depths": [0.15, 0.45, 0.85]},
        },
        "couplings": [
            {"from": "subject.velocity", "to": "camera.velocity",
             "gain": 0.8, "lag_frames": 3, "transfer": "spring"},
            {"from": "camera.velocity", "to": "background.parallax",
             "gain": -0.9, "lag_frames": 0, "transfer": "linear"},
            {"from": "subject.velocity", "to": "style.smear_length",
             "gain": 0.3, "lag_frames": 0, "transfer": "linear"},
            {"from": "subject.impact_energy", "to": "style.intensity",
             "gain": 0.2, "lag_frames": 0, "transfer": "impulse_decay"},
            {"from": "affect.fear", "to": "style.line_width",
             "gain": 0.15, "lag_frames": 4, "transfer": "saturating"},
            {"from": "affect.arousal", "to": "style.saturation",
             "gain": 0.25, "lag_frames": 5, "transfer": "saturating"},
        ],
    },
    "static_dialogue": {
        "name": "static_dialogue",
        "label": "정적 대화",
        "dial": "realistic",
        "description": (
            "정적 대화 — 카메라 추종을 약하게(gain 0.25, lag 6), 배경 시차 "
            "-0.3. 각성은 채도로만 약하게, 긴장은 hold_step으로 프레임 홀드에 "
            "걸린다. 임팩트 에너지 간선 없음."),
        "layers": {
            "camera": {"anchor": {"axis_side": 1}, "damping": 0.5},
            "style": {"anchor_radius": 0.25,
                      "palette_shares": [0.65, 0.25, 0.1]},
            "background": {"parallax_depths": [0.3, 0.6, 0.9]},
        },
        "couplings": [
            {"from": "subject.velocity", "to": "camera.velocity",
             "gain": 0.25, "lag_frames": 6, "transfer": "spring"},
            {"from": "camera.velocity", "to": "background.parallax",
             "gain": -0.3, "lag_frames": 0, "transfer": "linear"},
            {"from": "affect.arousal", "to": "style.saturation",
             "gain": 0.15, "lag_frames": 8, "transfer": "saturating"},
            {"from": "affect.tension", "to": "style.frame_hold",
             "gain": 0.1, "lag_frames": 4, "transfer": "hold_step",
             "hold_frames": 2},
        ],
    },
}

PRESET_NAMES = tuple(PRESETS)


def presets(name=None):
    """List preset names, or return one preset declaration (deep copy)."""
    if name is None or name == "":
        return {"schema": "vector-presets/1", "presets": [
            {"name": p["name"], "label": p["label"], "dial": p["dial"],
             "description": p["description"], "edge_count": len(p["couplings"])}
            for p in PRESETS.values()]}
    if name not in PRESETS:
        raise ValueError(f"unknown preset {name!r} (known: {', '.join(PRESET_NAMES)})")
    return copy.deepcopy(PRESETS[name])


def _bump(t, start, peak, end, height):
    if t <= start or t >= end:
        return 0.0
    if t <= peak:
        u = (t - start) / max(1e-9, peak - start)
        return height * (0.5 - 0.5 * math.cos(math.pi * u))
    u = (t - peak) / max(1e-9, end - peak)
    return height * (0.5 + 0.5 * math.cos(math.pi * u))


def demo_inputs(preset_name, frames=240, fps=24):
    """Deterministic demo driver series for a preset (ASSUMED shapes).

    sword_clash: two lunges with impact impulses at t=3 s and t=7 s
    (the design's section 7 condition) + a rising arousal.
    chase: steady run with a speed swell + rising fear/arousal.
    static_dialogue: gentle sway and slow tension curve, no impact.
    """
    if preset_name not in PRESETS:
        raise ValueError(f"unknown preset {preset_name!r}")
    t_sec = [i / float(fps) for i in range(frames)]
    inputs = {}
    if preset_name == "sword_clash":
        impact_frames = [min(frames - 1, int(round(3.0 * fps))),
                         min(frames - 1, int(round(7.0 * fps)))]
        subj_v, impact_e, arousal = [], [], []
        for i in range(frames):
            v = 0.0
            energy = 0.0
            for f in impact_frames:
                v += _bump(i, f - 16, f - 2, f + 10, 3.0)
                if i >= f:
                    energy += math.exp(-(i - f) / 2.5)
            relaxed = 0.02 * math.sin(2.0 * math.pi * i / 96.0)
            subj_v.append(v + relaxed)
            impact_e.append(energy)
            arousal.append(min(1.0, 0.25 + 0.4 * i / max(1, frames - 1)
                               + 0.2 * sum(1 for f in impact_frames if i >= f)))
        inputs = {
            "subject.velocity": subj_v,
            "subject.impact_energy": impact_e,
            "affect.arousal": arousal,
        }
    elif preset_name == "chase":
        subj_v = [2.2 + 1.3 * math.sin(2.0 * math.pi * i / 110.0)
                  for i in range(frames)]
        impact_e = [math.exp(-(i - int(frames * 0.4)) / 2.5)
                    if i >= int(frames * 0.4) else 0.0 for i in range(frames)]
        fear = [0.2 + 0.55 * i / max(1, frames - 1) for i in range(frames)]
        arousal = [0.45 + 0.25 * math.sin(2.0 * math.pi * i / 180.0)
                   for i in range(frames)]
        inputs = {
            "subject.velocity": subj_v,
            "subject.impact_energy": impact_e,
            "affect.fear": fear,
            "affect.arousal": arousal,
        }
    elif preset_name == "static_dialogue":
        subj_v = [0.12 * math.sin(2.0 * math.pi * i / 96.0) for i in range(frames)]
        arousal = [0.3 + 0.15 * math.sin(2.0 * math.pi * i / 160.0)
                   for i in range(frames)]
        tension = [0.2 + 0.2 * (0.5 + 0.5 * math.sin(2.0 * math.pi * i / 120.0))
                   for i in range(frames)]
        inputs = {
            "subject.velocity": subj_v,
            "affect.arousal": arousal,
            "affect.tension": tension,
        }
    return inputs


# ---------------------------------------------------------------------------
# compile: layer declaration -> prompt fragments with one reference frame
# ---------------------------------------------------------------------------

_ABSOLUTE_MARK = "절대 운동"
_RELATIVE_MARK = "상대 운동"


def _follow_edge(edges):
    """First edge from subject.* to camera.* (camera follows subject)."""
    for edge in edges:
        if str(edge["from"]).startswith("subject.") and str(edge["to"]).startswith("camera."):
            return edge
    return None


def compile_vector_prompt(declaration, scene=None):
    """Compile a layer declaration into prompt fragments + checklist.

    Design section 5.3 (double counting): the prompt must not state subject
    absolute motion AND camera absolute motion at the same time — the
    generator would apply both and doubling the relative speed.  One layer
    is fixed as the reference coordinate, the other is expressed only as a
    relative amount:

    - camera follows subject (a subject.* -> camera.* spring edge exists) or
      ``reference_frame == "subject"``: subject is absolute (world), camera
      is relative follow ("피사체 기준 좌표 ... 상대 운동").
    - otherwise, with both motions declared, ``reference_frame == "camera"``:
      camera is absolute, subject is relative to the camera frame.

    ``scene`` (optional): {"subject_motion": str, "camera_motion": str}.
    Returns vector-compile/1 with ``motion_statements``
    [{layer, mode: absolute|relative, text}], ``reference_frame``,
    ``double_count`` {subject_absolute, camera_absolute, ok} and
    ``fragments`` (Korean prompt sentences), plus the declaration-only vs
    measurable variable split.
    """
    if not isinstance(declaration, dict):
        declaration = {}
    validation = validate_declaration(declaration)
    config = normalize_declaration(declaration) if validation["passed"] else None
    scene = scene if isinstance(scene, dict) else {}
    layers_in = declaration.get("layers") if isinstance(declaration.get("layers"), dict) else {}
    subj_cfg = layers_in.get("subject") if isinstance(layers_in.get("subject"), dict) else {}
    cam_cfg = layers_in.get("camera") if isinstance(layers_in.get("camera"), dict) else {}

    subject_motion = scene.get("subject_motion") or subj_cfg.get("motion")
    camera_motion = scene.get("camera_motion") or cam_cfg.get("motion")
    edges = config["couplings"] if config else []
    follow = _follow_edge(edges) if config else None

    requested = declaration.get("reference_frame", "auto")
    if requested not in ("auto", "subject", "camera"):
        requested = "auto"
    if requested == "auto":
        if follow is not None:
            reference = "subject"
        elif subject_motion and camera_motion:
            reference = "camera"
        elif camera_motion and not subject_motion:
            reference = "camera"
        else:
            reference = "subject"
    else:
        reference = requested

    fragments, statements, losses = [], [], []
    if subject_motion:
        if reference == "subject":
            text = f"피사체 {_ABSOLUTE_MARK}(월드 기준): {subject_motion}"
            statements.append({"layer": "subject", "mode": "absolute", "text": text})
        else:
            text = (f"피사체 {_RELATIVE_MARK}(카메라 기준 좌표에서 상대 이동): "
                    f"{subject_motion}")
            statements.append({"layer": "subject", "mode": "relative", "text": text})
        fragments.append(text)
    if camera_motion:
        if reference == "camera":
            text = f"카메라 {_ABSOLUTE_MARK}(월드 기준): {camera_motion}"
            statements.append({"layer": "camera", "mode": "absolute", "text": text})
        else:
            lag = follow["lag_frames"] if follow else None
            relation = f", 지연 {lag}프레임" if lag is not None else ""
            text = (f"카메라 {_RELATIVE_MARK}(피사체 기준 좌표{relation}, 절대 이동 아님): "
                    f"{camera_motion}")
            statements.append({"layer": "camera", "mode": "relative", "text": text})
        fragments.append(text)
    if follow is not None and not camera_motion:
        lag = follow["lag_frames"]
        text = (f"카메라 {_RELATIVE_MARK}: 피사체 속도를 {lag}프레임 지연 스프링으로 "
                "추종(절대 이동 아님)")
        statements.append({"layer": "camera", "mode": "relative", "text": text})
        fragments.append(text)

    # layer summary fragments (declaration layer, not motion)
    if config is not None:
        st = config["layers"]["style"]
        shares = st["palette_shares"]
        radius = st.get("anchor_radius")
        fragments.append(
            "스타일 앵커 반경 %s (정체성 표류 상한), 팔레트 비중 %s" % (
                f"{radius:g}" if radius is not None else "없음(경고)",
                "/".join(f"{s:g}" for s in shares)))
        bg = config["layers"]["background"]
        fragments.append(
            "배경 시차 gain -%g (카메라 방향 반대, 깊이 비중 %s), 수평선 범위 %s" % (
                bg["parallax_gain"],
                "/".join(f"{w:g}" for w in bg["depth_weights"]),
                bg.get("horizon_range")))
        cam_axis = config["anchors"]["camera"][INDEX["camera"]["axis_side"]]
        fragments.append(f"카메라 축선 부호 고정 {cam_axis:+g}")
        if any(str(e["to"]).startswith("style.") and str(e["from"]).startswith("affect.")
               for e in edges):
            fragments.append("affect는 style을 구동할 수 있으나 style 강도는 감정 증거가 아님")
        fragments.append("affect/배경/스타일 중 최소 한 층은 고정 앵커로 남김")
    for edge in edges:
        if "clamp" in edge and edge["clamp"] is not None:
            losses.append({"source": f"coupling {edge['from']}->{edge['to']}",
                           "value": edge["clamp"],
                           "reason": "clamp widens/narrows with the dial; exact "
                                     "value quantized in prompt wording",
                           "loss": "quantized"})

    subj_abs = any(s["layer"] == "subject" and s["mode"] == "absolute" for s in statements)
    cam_abs = any(s["layer"] == "camera" and s["mode"] == "absolute" for s in statements)
    checklist = [
        "5축 유지: 피사체·장면·움직임·공간·카메라",
        "절대 운동은 한 층에만 — 피사체·카메라 절대 운동 동시 기술 금지(이중 계산)",
        "배경 시차 부호 = -카메라 방향, 깊이 순 단조",
        "스타일 앵커 반경 이내(표류 상한), 팔레트 비중 합 1",
        "시선 축선(axis_side) 부호 고정",
        "측정 가능 변수(팔레트 비중·시차 방향·추종 상관) vs 선언 전용 변수 구분",
    ]
    out = {
        "schema": COMPILE_SCHEMA,
        "tool": "choreo.vector_layers",
        "passed": bool(validation["passed"]) and not (subj_abs and cam_abs),
        "reference_frame": reference,
        "requested_reference_frame": requested,
        "motion_statements": statements,
        "double_count": {
            "subject_absolute": subj_abs,
            "camera_absolute": cam_abs,
            "ok": not (subj_abs and cam_abs),
        },
        "fragments": fragments,
        "prompt_fragments": fragments,
        "checklist": checklist,
        "unsupported": losses,
        "measurable_variables": list(MEASURABLE_VARIABLES),
        "declaration_only_variables": list(DECLARATION_ONLY_VARIABLES),
        "errors": validation["errors"],
        "warnings": validation["warnings"],
        "limit": ("declaration -> prompt wording with loss record only; model "
                  "compliance is not guaranteed"),
    }
    return out


if __name__ == "__main__":  # tiny smoke demo, not a test
    import json
    res = evaluate(presets("sword_clash"), inputs=demo_inputs("sword_clash"),
                   frames=240, series=False)
    print(json.dumps({"passed": res["passed"], "metrics": res["metrics"]},
                     ensure_ascii=False, indent=1))
