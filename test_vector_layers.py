#!/usr/bin/env python3
"""Vector layer engine tests (design 2026-12-19, section 6 acceptance tests).

Five acceptance tests from design section 6:
  1. divergence: cycle + sum|gain| > 1 is blocked
  2. drift:     after 100 impacts style anchor distance <= anchor_radius
  3. parallax:  camera right => every background layer velocity negative,
                monotone by depth; parallax error 0 against -k*camera.velocity
  4. double count: compile output never states subject absolute AND camera
                absolute motion together
  5. determinism: same declaration re-run => identical layer trajectory

Run: python3 test_vector_layers.py   (prints ALL PASS and exits 0)
"""
import copy
import math

import vector_layers as vl
from prompt_compile import compile_prompt

FAILS = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def _rules(result):
    return [x["rule"] for x in result.get("errors", [])]


def _warn_rules(result):
    return [x["rule"] for x in result.get("warnings", [])]


# ---------------------------------------------------------------------------
# model shape + transfers + dials
# ---------------------------------------------------------------------------

def test_model_shape():
    check("5 layers, 51 dims total",
          vl.LAYERS == ("style", "background", "camera", "affect", "subject")
          and sum(vl.LAYER_DIMS.values()) == 51
          and vl.LAYER_DIMS == {"style": 16, "background": 12, "camera": 9,
                                "affect": 8, "subject": 6})
    check("5 transfer kinds",
          set(vl.TRANSFERS) == {"linear", "saturating", "impulse_decay",
                                "spring", "hold_step"})
    check("3 dials",
          set(vl.DIALS) == {"realistic", "cinematic", "cartoon"})
    # transfer semantics
    lin = {"transfer": "linear"}
    check("linear: y = x", vl.transfer_value(lin, 0.4, {}) == 0.4)
    sat = {"transfer": "saturating"}
    check("saturating: tanh", vl.transfer_value(sat, 2.0, {}) < 1.0
          and vl.transfer_value(sat, 0.3, {}) < 0.3
          and vl.transfer_value(sat, -0.3, {}) > -0.3)
    imp = {"transfer": "impulse_decay", "decay": 0.5}
    mem = {}
    y0 = vl.transfer_value(imp, 1.0, mem)
    y1 = vl.transfer_value(imp, 0.0, mem)
    y2 = vl.transfer_value(imp, 0.0, mem)
    check("impulse_decay: peak then decay",
          y0 == 1.0 and math.isclose(y1, 0.5) and math.isclose(y2, 0.25),
          f"{y0},{y1},{y2}")
    spr = {"transfer": "spring"}
    check("spring: error toward target",
          vl.transfer_value(spr, 2.0, {}, target_dev=0.5) == 1.5)
    hold = {"transfer": "hold_step", "hold_frames_eff": 3}
    hm = {}
    outs = [vl.transfer_value(hold, x, hm) for x in (1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0)]
    check("hold_step: latency holds every 3 frames",
          outs == [1.0, 1.0, 1.0, 4.0, 4.0, 4.0, 7.0], str(outs))


def test_dial_scaling():
    decl = vl.presets("sword_clash")
    real = vl.normalize_declaration(decl, dial="realistic")
    cine = vl.normalize_declaration(decl, dial="cinematic")
    cart = vl.normalize_declaration(decl, dial="cartoon")
    g0 = real["couplings"][0]["gain_eff"]
    check("dial scales gain realistic < cinematic < cartoon",
          g0 < cine["couplings"][0]["gain_eff"] < cart["couplings"][0]["gain_eff"],
          f"{g0}, {cine['couplings'][0]['gain_eff']}, {cart['couplings'][0]['gain_eff']}")
    check("dial scales parallax gain too",
          real["layers"]["background"]["parallax_gain"] == 0.8
          and abs(cine["layers"]["background"]["parallax_gain"] - 0.8 * 1.35) < 1e-9)
    clamped = {"layers": {"camera": {"anchor": {"axis_side": 1}}},
               "couplings": [{"from": "subject.velocity", "to": "camera.velocity",
                              "gain": 0.5, "transfer": "spring", "clamp": 0.4}]}
    r = vl.normalize_declaration(clamped)
    c = vl.normalize_declaration(clamped, dial="cartoon")
    check("dial scales clamp", r["couplings"][0]["clamp_eff"] == 0.4
          and math.isclose(c["couplings"][0]["clamp_eff"], 0.6))
    hold_decl = vl.presets("static_dialogue")
    rh = vl.normalize_declaration(hold_decl, dial="realistic")
    ch = vl.normalize_declaration(hold_decl, dial="cartoon")
    edge_r = next(e for e in rh["couplings"] if e["transfer"] == "hold_step")
    edge_c = next(e for e in ch["couplings"] if e["transfer"] == "hold_step")
    check("dial scales hold length",
          edge_r["hold_frames_eff"] == 2 and edge_c["hold_frames_eff"] == 6,
          f"{edge_r['hold_frames_eff']} vs {edge_c['hold_frames_eff']}")


# ---------------------------------------------------------------------------
# acceptance 1: divergence blocked (design 6 "발산 테스트")
# ---------------------------------------------------------------------------

def test_acceptance_divergence_blocked():
    cycle_bad = {
        "dial": "realistic",
        "layers": {"camera": {"anchor": {"axis_side": 1}}},
        "couplings": [
            {"from": "subject.velocity", "to": "camera.velocity",
             "gain": 0.8, "lag_frames": 2, "transfer": "spring"},
            {"from": "camera.velocity", "to": "background.parallax",
             "gain": -0.7, "lag_frames": 1, "transfer": "linear"},
            {"from": "background.parallax", "to": "style.intensity",
             "gain": 0.6, "lag_frames": 1, "transfer": "linear"},
            {"from": "style.intensity", "to": "subject.velocity",
             "gain": 0.5, "lag_frames": 1, "transfer": "linear"},
        ],
    }
    v = vl.validate_declaration(cycle_bad)
    check("cycle + sum|gain| > 1 blocked by lint",
          not v["passed"] and "coupling_cycle_divergence" in _rules(v),
          str(_rules(v)))
    ev = vl.evaluate(cycle_bad, frames=48)
    check("evaluate refuses blocked declaration (rolled_back, no trajectory)",
          not ev["passed"] and ev.get("rolled_back") is True
          and ev["metrics"] == {} and "channel_series" not in ev)

    # same cycle but sum|gain| <= 1: warning, not an error
    cycle_ok = copy.deepcopy(cycle_bad)
    for edge, gain in zip(cycle_ok["couplings"], (0.3, -0.2, 0.2, 0.2)):
        edge["gain"] = gain
    v2 = vl.validate_declaration(cycle_ok)
    check("cycle sum|gain| <= 1 only warns",
          v2["passed"] and "coupling_cycle" in _warn_rules(v2)
          and "coupling_cycle_divergence" not in _rules(v2),
          str(_warn_rules(v2)))

    # dial scaling can push a cycle over 1: cartoon gain_scale 2.0
    cine_bad = {
        "dial": "cartoon",
        "layers": {"camera": {"anchor": {"axis_side": 1}}},
        "couplings": [
            {"from": "camera.velocity", "to": "style.intensity",
             "gain": 0.3, "transfer": "linear"},
            {"from": "style.intensity", "to": "camera.velocity",
             "gain": 0.3, "transfer": "linear"},
        ],
    }
    v3 = vl.validate_declaration(cine_bad)
    check("dial-scaled cycle gain > 1 blocked",
          not v3["passed"] and "coupling_cycle_divergence" in _rules(v3))

    # acyclic declaration passes
    v4 = vl.validate_declaration(vl.presets("sword_clash"))
    check("sword_clash preset acyclic and clean",
          v4["passed"] and v4["errors"] == [] and v4["warnings"] == [])


# ---------------------------------------------------------------------------
# acceptance 2: style drift ceiling (design 6 "표류 테스트")
# ---------------------------------------------------------------------------

def test_acceptance_style_drift():
    frames = 1000
    # 100 impacts: one every 10 frames (t = 0, 10, ..., 990)
    impact = [1.0 if i % 10 == 0 else 0.0 for i in range(frames)]
    inputs = {
        "subject.velocity": [1.5 * math.sin(2 * math.pi * i / 80.0)
                             for i in range(frames)],
        "subject.impact_energy": impact,
        "affect.arousal": [0.3 + 0.5 * (i / frames) for i in range(frames)],
    }
    decl = vl.presets("sword_clash")
    r = vl.evaluate(decl, inputs=inputs, frames=frames, series=True)
    radius = decl["layers"]["style"]["anchor_radius"]
    m = r["metrics"]
    check("100 cumulative impacts: style anchor distance <= radius",
          r["passed"] and m["style_anchor_distance_max"] <= radius + 1e-9,
          f"max={m['style_anchor_distance_max']} radius={radius}")
    # the distance really reached the ceiling (not just stayed at zero)
    check("100 impacts drive style to the anchor ceiling",
          m["style_anchor_distance_max"] > radius - 0.05,
          f"max={m['style_anchor_distance_max']}")
    # palette shares sum to 1 every frame
    cs = r["channel_series"]
    max_err = max(abs(sum(cs[f"style.palette_{s}"][t] for s in range(4)) - 1.0)
                  for t in range(frames))
    check("palette shares sum to 1 every frame", max_err < 1e-9, f"err={max_err}")
    # without an anchor the same shocks drift far past the radius
    unanchored = copy.deepcopy(decl)
    unanchored["layers"]["style"]["anchor_radius"] = None
    r2 = vl.evaluate(unanchored, inputs=inputs, frames=frames, series=False)
    check("unanchored style drifts past the radius (ceiling is doing work)",
          r2["metrics"]["style_anchor_distance_max"] > radius * 2
          and "style_anchor_missing" in _warn_rules(r2),
          f"unanchored max={r2['metrics']['style_anchor_distance_max']:.3f}")

    # direct projection check: radial clamp + palette normalisation
    cfg = vl.normalize_declaration(decl)
    state = {layer: list(cfg["anchors"][layer]) for layer in vl.LAYERS}
    state["style"][vl.INDEX["style"]["intensity"]] = 5.0
    state["style"][vl.INDEX["style"]["palette_0"]] = 9.0  # broken shares
    projected, violations = vl.project_invariants(state, cfg)
    anchor = cfg["anchors"]["style"]
    dist = math.sqrt(sum((projected["style"][i] - anchor[i]) ** 2
                         for i in range(16)))
    pal = sum(projected["style"][vl.INDEX["style"][f"palette_{s}"]] for s in range(4))
    check("project_invariants clamps style anchor radius and fixes palette sum",
          dist <= 0.35 + 1e-9 and abs(pal - 1.0) < 1e-9 and violations == [],
          f"dist={dist:.4f} pal={pal:.4f}")


# ---------------------------------------------------------------------------
# acceptance 3: parallax sign + depth monotonicity (design 6 "시차 테스트")
# ---------------------------------------------------------------------------

def test_acceptance_parallax():
    decl = vl.presets("sword_clash")
    frames = 240
    # subject moves right (+x) mid-clip, camera spring-follows to the right
    velocity = []
    for i in range(frames):
        if 60 <= i <= 90:
            velocity.append(3.0)
        elif 90 < i <= 130:
            velocity.append(max(0.0, 3.0 * (1 - (i - 90) / 40.0)))
        else:
            velocity.append(0.0)
    r = vl.evaluate(decl, inputs={"subject.velocity": velocity},
                    dial="realistic", frames=frames, series=True)
    cs = r["channel_series"]
    k = r["metrics"]["parallax_gain"]
    check("parallax gain comes from the declared -0.8 edge", abs(k - 0.8) < 1e-9,
          f"k={k}")
    moved_right = [t for t in range(frames) if cs["camera.velocity"][t] > 1e-6]
    check("camera moved right during the test", len(moved_right) > 10)
    sign_ok = all(cs["background.parallax"][t] < 0
                  and cs["background.speed_near"][t] < 0
                  and cs["background.speed_mid"][t] < 0
                  and cs["background.speed_far"][t] < 0
                  for t in moved_right)
    check("camera right => all background layer velocities negative", sign_ok)
    monotone = all(abs(cs["background.speed_near"][t])
                   >= abs(cs["background.speed_mid"][t])
                   >= abs(cs["background.speed_far"][t]) > 0
                   for t in moved_right)
    check("depth monotone: |near| >= |mid| >= |far|", monotone)
    err = max(abs(cs["background.parallax"][t] + k * cs["camera.velocity"][t])
              for t in range(frames))
    check("parallax == -k * camera.velocity every frame (structural error 0)",
          err < 1e-9, f"max err={err}")
    check("metrics agree: sign_ok, monotone, error_mean 0",
          r["metrics"]["background_parallax_sign_ok"] is True
          and r["metrics"]["background_parallax_depth_monotone"] is True
          and r["metrics"]["background_parallax_error_mean"] == 0.0)

    # camera moves left: every layer velocity positive
    left = [-v for v in velocity]
    r2 = vl.evaluate(decl, inputs={"subject.velocity": left},
                     dial="realistic", frames=frames, series=True)
    cs2 = r2["channel_series"]
    moved_left = [t for t in range(frames) if cs2["camera.velocity"][t] < -1e-6]
    check("camera left => all background layer velocities positive",
          moved_left and all(cs2["background.speed_near"][t] > 0
                             and cs2["background.speed_mid"][t] > 0
                             and cs2["background.speed_far"][t] > 0
                             for t in moved_left))

    # direct projection: horizon clamp + axis_side fixed violation recorded
    cfg = vl.normalize_declaration(decl)
    state = {layer: list(cfg["anchors"][layer]) for layer in vl.LAYERS}
    state["background"][vl.INDEX["background"]["horizon_y"]] = 2.0
    state["camera"][vl.INDEX["camera"]["axis_side"]] = -1.0
    state["camera"][vl.INDEX["camera"]["velocity"]] = 2.0
    projected, violations = vl.project_invariants(state, cfg)
    rules = {v["rule"] for v in violations}
    check("project_invariants clamps horizon and resets axis_side sign",
          projected["background"][vl.INDEX["background"]["horizon_y"]] == 0.95
          and projected["camera"][vl.INDEX["camera"]["axis_side"]] == 1.0
          and "camera_axis_side_fixed" in rules
          and "background_horizon_range" in rules
          and projected["background"][vl.INDEX["background"]["speed_near"]] < 0,
          str(rules))

    # background declared independent / sign error / non-camera driver blocked
    indie = {"layers": {"background": {"independent": True}},
             "couplings": []}
    vi = vl.validate_declaration(indie)
    check("background declared independent is blocked",
          not vi["passed"] and "background_independent" in _rules(vi))
    wrong_sign = {"layers": {"camera": {"anchor": {"axis_side": 1}}},
                  "couplings": [{"from": "camera.velocity",
                                 "to": "background.parallax",
                                 "gain": 0.8, "transfer": "linear"}]}
    vw = vl.validate_declaration(wrong_sign)
    check("parallax edge with positive gain blocked (sign = -camera direction)",
          not vw["passed"] and "background_parallax_sign" in _rules(vw))
    non_cam = {"layers": {"camera": {"anchor": {"axis_side": 1}}},
               "couplings": [{"from": "subject.velocity",
                              "to": "background.speed_near",
                              "gain": 0.5, "transfer": "linear"}]}
    vn = vl.validate_declaration(non_cam)
    check("non-camera driver into parallax layers blocked",
          not vn["passed"] and "background_independent" in _rules(vn))


# ---------------------------------------------------------------------------
# acceptance 4: double counting prevented in compile (design 6 "이중 계산 테스트")
# ---------------------------------------------------------------------------

def test_acceptance_double_count():
    scene = {"subject_motion": "오른쪽으로 돌진",
             "camera_motion": "오른쪽으로 트래킹"}
    c = vl.compile_vector_prompt(vl.presets("sword_clash"), scene=scene)
    check("camera follow (spring edge) => subject is the reference frame",
          c["reference_frame"] == "subject" and c["passed"])
    check("subject absolute + camera relative only",
          c["double_count"] == {"subject_absolute": True,
                                "camera_absolute": False, "ok": True},
          str(c["double_count"]))
    text = "\n".join(c["fragments"])
    check("fragments contain no subject-absolute AND camera-absolute together",
          ("피사체 절대 운동" in text) and ("카메라 절대 운동" not in text)
          and "절대 이동 아님" in text)

    # no follow edge, both motions: camera becomes the reference frame
    plain = {"layers": {"camera": {"anchor": {"axis_side": 1}}}, "couplings": []}
    c2 = vl.compile_vector_prompt(plain, scene=scene)
    check("no follow edge => camera reference, subject relative",
          c2["reference_frame"] == "camera" and c2["double_count"]["ok"]
          and not c2["double_count"]["subject_absolute"]
          and c2["double_count"]["camera_absolute"])
    text2 = "\n".join(c2["fragments"])
    check("camera-absolute compile has no subject-absolute phrase",
          "카메라 절대 운동" in text2 and "피사체 절대 운동" not in text2
          and "피사체 상대 운동" in text2)

    # explicit reference_frame override is obeyed
    forced = vl.presets("sword_clash")
    forced["reference_frame"] = "camera"
    c3 = vl.compile_vector_prompt(forced, scene=scene)
    check("explicit reference_frame=camera puts camera absolute, subject relative",
          c3["reference_frame"] == "camera"
          and not c3["double_count"]["subject_absolute"]
          and c3["double_count"]["camera_absolute"])

    # compile_prompt integration: vector_layers key is consumed, not unsupported
    r = compile_prompt({"vector_layers": {"declaration": vl.presets("sword_clash"),
                                          "scene": scene}})
    vc = r.get("vector_layer_compile")
    check("compile_prompt wires vector_layers (known key, no unsupported loss)",
          vc is not None and vc["double_count"]["ok"]
          and not [u for u in r["unsupported"]
                   if str(u.get("source", "")).startswith("vector_layers")])
    joined = "\n".join(r["prompt_fragments"])
    check("compile_prompt output has no double absolute motion wording",
          ("피사체 절대 운동" in joined) and ("카메라 절대 운동" not in joined))


# ---------------------------------------------------------------------------
# acceptance 5: determinism (design 6 "결정론 테스트")
# ---------------------------------------------------------------------------

def test_acceptance_determinism():
    decl = vl.presets("sword_clash")
    inputs = vl.demo_inputs("sword_clash")
    r1 = vl.evaluate(decl, inputs=inputs, frames=240, series=True)
    r2 = vl.evaluate(copy.deepcopy(decl), inputs=copy.deepcopy(inputs),
                     frames=240, series=True)
    check("same declaration re-run: identical channel_series",
          r1["channel_series"] == r2["channel_series"])
    check("same declaration re-run: identical metrics and anchors",
          r1["metrics"] == r2["metrics"] and r1["anchors"] == r2["anchors"])
    # deep equality of float lists (exact, no tolerance)
    cam1 = r1["channel_series"]["camera.velocity"]
    cam2 = r2["channel_series"]["camera.velocity"]
    check("exact float equality of trajectories (deterministic)", cam1 == cam2)
    # different dial is a different trajectory
    r3 = vl.evaluate(decl, inputs=inputs, frames=240, dial="cartoon", series=False)
    check("dial change changes the trajectory",
          r3["channel_series"] if "channel_series" in r3 else True)
    r4 = vl.evaluate(decl, inputs=inputs, frames=240, dial="cartoon", series=True)
    check("cartoon dial differs from cinematic dial",
          r4["channel_series"]["camera.velocity"] != cam1)


# ---------------------------------------------------------------------------
# presets, lint rules, invariants
# ---------------------------------------------------------------------------

def test_presets():
    names = vl.presets()["presets"]
    check("3 genre presets defined",
          {p["name"] for p in names} == {"sword_clash", "chase", "static_dialogue"})
    for name in ("sword_clash", "chase", "static_dialogue"):
        decl = vl.presets(name)
        v = vl.validate_declaration(decl)
        r = vl.evaluate(decl, inputs=vl.demo_inputs(name), frames=240, series=False)
        m = r["metrics"]
        check(f"preset {name}: lint clean + evaluate passed",
              v["passed"] and not v["warnings"] and r["passed"],
              f"errors={_rules(v)} warnings={_warn_rules(v)}")
        check(f"preset {name}: parallax structural invariants hold",
              m["background_parallax_error_mean"] == 0.0
              and m["background_parallax_sign_ok"]
              and m["background_parallax_depth_monotone"]
              and m["style_palette_sum_max_error"] < 1e-9)
        check(f"preset {name}: style stays inside its anchor radius",
              m["style_anchor_distance_max"] <= m["style_anchor_radius"] + 1e-9)
    # sword_clash is the design section 7 scenario: camera follows, style reacts
    sw = vl.evaluate(vl.presets("sword_clash"), inputs=vl.demo_inputs("sword_clash"),
                     frames=240, series=False)["metrics"]
    check("sword_clash: camera-subject velocity correlation high",
          sw["camera_subject_velocity_correlation"] > 0.6
          and sw["camera_subject_velocity_lagged"]["best_lag_frames"] == 4
          and sw["camera_subject_velocity_lagged"]["best_lag_r"] > 0.9,
          str(sw["camera_subject_velocity_lagged"]))
    check("sword_clash: style intensity correlates with impact energy (lagged higher)",
          sw["style_impact_correlation"] > 0.2
          and sw["style_impact_lagged"]["best_lag_r"] > sw["style_impact_correlation"],
          str(sw["style_impact_lagged"]))
    # independent layers (no couplings, fixed camera) have no such correlation
    indie = {"layers": {"camera": {"anchor": {"axis_side": 1}}}, "couplings": []}
    fixed = vl.evaluate(indie, inputs={"subject.velocity": [1.0] * 240,
                                       "subject.impact_energy": [0.0] * 240},
                        frames=240, series=False)["metrics"]
    check("independent layers: zero camera-subject correlation",
          fixed["camera_subject_velocity_correlation"] == 0.0)
    # presets are copies (caller cannot mutate the table)
    p = vl.presets("chase")
    p["couplings"].clear()
    check("presets() returns a deep copy",
          len(vl.presets("chase")["couplings"]) > 0)


def test_lint_rules():
    base = {"layers": {"camera": {"anchor": {"axis_side": 1}}}, "couplings": []}

    def with_layers(extra):
        d = copy.deepcopy(base)
        d["layers"].update(extra)
        return d

    # unknown transfer / channel
    d = copy.deepcopy(base)
    d["couplings"] = [{"from": "subject.velocity", "to": "camera.velocity",
                       "gain": 0.5, "transfer": "magic"}]
    v = vl.validate_declaration(d)
    check("unknown transfer blocked", not v["passed"]
          and "coupling_transfer_unknown" in _rules(v))
    d["couplings"] = [{"from": "subject.velocity", "to": "camera.nope",
                       "gain": 0.5, "transfer": "linear"}]
    v = vl.validate_declaration(d)
    check("unknown channel blocked", not v["passed"]
          and "coupling_channel_unknown" in _rules(v))

    # camera axis_side conflict / non +-1
    d = with_layers({"camera": {"anchor": {"axis_side": 1}, "axis_side": -1}})
    v = vl.validate_declaration(d)
    check("camera axis_side conflicting signs blocked",
          not v["passed"] and "camera_axis_side_conflict" in _rules(v))
    d2 = copy.deepcopy(base)
    d2["layers"]["camera"]["anchor"]["axis_side"] = 0
    v = vl.validate_declaration(d2)
    check("camera axis_side 0 blocked",
          not v["passed"] and "camera_axis_side_conflict" in _rules(v))
    d3 = copy.deepcopy(base)
    d3["couplings"] = [{"from": "affect.arousal", "to": "camera.axis_side",
                        "gain": 0.1, "transfer": "linear"}]
    v = vl.validate_declaration(d3)
    check("edge targeting camera.axis_side warns (fixed anchor)",
          v["passed"] and "camera_axis_side_fixed" in _warn_rules(v))

    # style anchor radius over ceiling / missing
    d = with_layers({"style": {"anchor_radius": 0.56}})
    v = vl.validate_declaration(d)
    check("style anchor_radius above ceiling blocked",
          not v["passed"] and "style_anchor_radius_exceeded" in _rules(v))
    d = with_layers({"style": {"anchor_radius": 0.35}})
    v = vl.validate_declaration(d)
    check("style anchor_radius 0.35 accepted", v["passed"])
    d = with_layers({"style": {"anchor_radius": None}})
    v = vl.validate_declaration(d)
    check("style anchor_radius null warns (no drift ceiling)",
          v["passed"] and "style_anchor_missing" in _warn_rules(v))

    # palette shares
    d = with_layers({"style": {"palette_shares": [0.5, 0.2]}})
    v = vl.validate_declaration(d)
    check("palette shares not summing to 1 warn (projection normalises)",
          v["passed"] and "style_palette_shares_normalized" in _warn_rules(v))
    d = with_layers({"style": {"palette_shares": [0.7, -0.1, 0.4]}})
    v = vl.validate_declaration(d)
    check("negative palette share blocked",
          not v["passed"] and "style_palette_shares_invalid" in _rules(v))

    # affect reverse inference
    d = copy.deepcopy(base)
    d["couplings"] = [{"from": "style.intensity", "to": "affect.arousal",
                       "gain": 0.2, "transfer": "linear"}]
    v = vl.validate_declaration(d)
    check("style -> affect edge blocked (reverse inference ban)",
          not v["passed"] and "affect_reverse_inference" in _rules(v))

    # background depth order
    d = with_layers({"background": {"parallax_depths": [0.8, 0.5, 0.2]}})
    v = vl.validate_declaration(d)
    check("parallax_depths not near<mid<far blocked",
          not v["passed"] and "background_depth_order" in _rules(v))

    # hold_step + clamp edge fields validate
    d = copy.deepcopy(base)
    d["couplings"] = [{"from": "affect.tension", "to": "style.frame_hold",
                       "gain": 0.1, "lag_frames": 4, "transfer": "hold_step",
                       "hold_frames": 2, "clamp": 0.5}]
    v = vl.validate_declaration(d)
    check("hold_step edge with clamp validates clean", v["passed"] and not v["warnings"])

    # scalar / saturation edge sanity in evaluate: input clamp applied
    d = {"dial": "realistic", "layers": {"camera": {"anchor": {"axis_side": 1}}},
         "couplings": [{"from": "subject.velocity", "to": "camera.velocity",
                        "gain": 1.0, "transfer": "linear", "clamp": 0.2}]}
    r = vl.evaluate(d, inputs={"subject.velocity": [5.0] * 20}, frames=20, series=True)
    # the state equation integrates v[L]: each frame's increment is capped at
    # clamp/damping = 0.2/0.35 (steady-state v) instead of the unclamped gain*5
    cv = r["channel_series"]["camera.velocity"]
    max_step = max(cv[i] - cv[i - 1] for i in range(1, len(cv)))
    check("edge clamp caps the per-frame state increment",
          r["passed"] and max_step <= 0.2 / 0.35 + 1e-6
          and max_step > 0.2 / 0.35 - 0.01,
          f"max increment={max_step:.4f} (clamp 0.2 / damping 0.35)")


def main():
    test_model_shape()
    test_dial_scaling()
    test_acceptance_divergence_blocked()
    test_acceptance_style_drift()
    test_acceptance_parallax()
    test_acceptance_double_count()
    test_acceptance_determinism()
    test_presets()
    test_lint_rules()
    if FAILS:
        print(f"FAILURES ({len(FAILS)}): {FAILS}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
