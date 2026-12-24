#!/usr/bin/env python3
"""Motion-lang MCP prototype server (stdio). Tools: eval/check/inspect/tx/export."""
import copy, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mcp.server.mcpserver import MCPServer
from engine import parse, evaluate, build_frames, build_previz, check as engine_check
import vector_layers as _vector_layers
import action_blocking as _action_blocking
import previz_bundle as _previz_bundle
import world_loop as _world_loop

mcp = MCPServer("choreo")
state = {"dsl": None, "result": None, "snapshots": {}}

@mcp.tool()
def eval(dsl: str) -> str:
    """Run motion DSL + lint. Atomic: blocking lint errors roll back to previous state.
    Returns compact JSON: passed, events, lint, warnings/errors, unsupported lines."""
    sc = parse(dsl)
    try:
        result = evaluate(sc)
    except Exception as ex:
        return json.dumps({"passed": False, "error": str(ex)}, ensure_ascii=False)
    if result["passed"]:
        state["dsl"], state["result"] = dsl, result
        result = {**result, "committed": True}
    else:
        result = {**result, "committed": False, "rolled_back": True}
    return json.dumps(result, ensure_ascii=False)

@mcp.tool()
def check(dsl: str) -> str:
    """Grammar/semantic check only (no physics, no state change).
    Returns JSON: ok, errors/warnings with 1-based line numbers, vocabulary."""
    return json.dumps(engine_check(dsl), ensure_ascii=False)

@mcp.tool()
def inspect() -> str:
    """Current committed scene state: entities, attachments, preset, last lint/events summary."""
    if state["result"] is None:
        return json.dumps({"empty": True}, ensure_ascii=False)
    r = state["result"]
    return json.dumps({"preset": r["preset"], "entities": r["entities"],
                       "attachments": r["attachments"], "passed": r["passed"],
                       "events": r["events"], "lint": r["lint"],
                       "landing": r.get("landing")}, ensure_ascii=False)

@mcp.tool()
def tx(action: str, name: str = "") -> str:
    """Snapshot management. action=snapshot|restore|list. name required for snapshot/restore."""
    if action == "list":
        return json.dumps({"snapshots": list(state["snapshots"])}, ensure_ascii=False)
    if action == "snapshot":
        if state["result"] is None:
            return json.dumps({"error": "no committed state"}, ensure_ascii=False)
        state["snapshots"][name] = copy.deepcopy((state["dsl"], state["result"]))
        return json.dumps({"snapshot": name}, ensure_ascii=False)
    if action == "restore":
        if name not in state["snapshots"]:
            return json.dumps({"error": f"no snapshot {name}"}, ensure_ascii=False)
        state["dsl"], state["result"] = copy.deepcopy(state["snapshots"][name])
        return json.dumps({"restored": name, "preset": state["result"]["preset"]},
                          ensure_ascii=False)
    return json.dumps({"error": f"unknown action {action}"}, ensure_ascii=False)

@mcp.tool()
def export(path: str = "", lens: str = "", style: str = "",
           passes: str = "") -> str:
    """Export committed timeline JSON with lens-projected frames.
    lens: preset name (wide24|standard35|tele85|fisheye); empty = scene/style
    lens or standard35. style: pack name (cinematic-duel|ballroom-wide|
    breakdance-close|machine-chase) overriding the scene style at export.
    passes: "previz" adds skeleton/depth/pose/clay data passes per frame.
    Projection is output-only; physics results unchanged.
    Writes to path if given, else returns JSON inline."""
    if state["result"] is None:
        return json.dumps({"error": "no committed state"}, ensure_ascii=False)
    r = state["result"]
    try:
        projected = build_frames(r, lens or None, style_spec=style or None)
        previz = (build_previz(r, lens or None, style_spec=style or None)
                  if passes == "previz" else None)
    except Exception as ex:
        return json.dumps({"error": str(ex)}, ensure_ascii=False)
    payload = {"scene": "choreo-prototype", "preset": r["preset"],
               "entities": r["entities"], "attachments": r["attachments"],
               "morphology": r.get("morphology"), "style": projected["style"],
               "events": r["events"], "trajectory": r.get("trajectory", []),
               "landing": r.get("landing"),
               "lens": projected["lens"], "camera": projected["camera"],
               "frames": projected["frames"],
               "lint": r["lint"], "passed": r["passed"]}
    if previz is not None:
        payload["previz"] = previz
    if path:
        with open(path, "w") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        return json.dumps({"written": path, "events": len(payload["events"])},
                          ensure_ascii=False)
    return json.dumps(payload, ensure_ascii=False)

# --- vector layers (style / background / camera, 2026-12-19) ---

def _vector_declaration(declaration: str = "", preset: str = ""):
    if declaration and str(declaration).strip():
        return json.loads(declaration)
    if preset:
        return _vector_layers.presets(preset)
    raise ValueError("give declaration (JSON string) or preset name")

@mcp.tool()
def vector_layer_presets(name: str = "") -> str:
    """Vector-layer genre presets (sword_clash, chase, static_dialogue).
    Empty name lists them; a name returns that declaration JSON."""
    try:
        return json.dumps(_vector_layers.presets(name or None), ensure_ascii=False)
    except Exception as ex:
        return json.dumps({"error": str(ex)}, ensure_ascii=False)

@mcp.tool()
def vector_layers_lint(declaration: str = "", preset: str = "",
                       dial: str = "") -> str:
    """Lint a vector-layer declaration: cycles/gain sum, parallax sign,
    axis_side, anchor radius, affect reverse inference, channels/transfers."""
    try:
        decl = _vector_declaration(declaration, preset)
        result = _vector_layers.validate_declaration(decl, dial=dial or None)
        return json.dumps(result, ensure_ascii=False)
    except Exception as ex:
        return json.dumps({"passed": False, "error": str(ex)}, ensure_ascii=False)

@mcp.tool()
def vector_layers_eval(declaration: str = "", preset: str = "",
                       frames: int = 240, fps: int = 24, dial: str = "",
                       inputs: str = "", include_series: bool = False) -> str:
    """Simulate style/background/camera layer trajectories + invariants.
    declaration/preset: JSON declaration or preset name. inputs: JSON object
    {'layer.channel': [per-frame values]}; if omitted with a preset, the
    preset's deterministic demo driver series is used. dial overrides the
    declaration dial (realistic|cinematic|cartoon). Returns metrics,
    invariant_violations, lint; include_series adds channel_series (51
    channels x frames)."""
    try:
        decl = _vector_declaration(declaration, preset)
        if inputs and str(inputs).strip():
            driver = json.loads(inputs)
        elif preset and not (declaration and str(declaration).strip()):
            driver = _vector_layers.demo_inputs(preset, frames=frames, fps=fps)
        else:
            driver = None
        result = _vector_layers.evaluate(
            decl, inputs=driver, frames=int(frames), fps=int(fps),
            dial=dial or None, series=bool(include_series))
        return json.dumps(result, ensure_ascii=False)
    except Exception as ex:
        return json.dumps({"passed": False, "error": str(ex)}, ensure_ascii=False)

@mcp.tool()
def vector_layers_compile(declaration: str = "", preset: str = "",
                          scene: str = "") -> str:
    """Compile vector-layer declaration + scene motion into prompt fragments.
    One reference frame rule: subject absolute + camera absolute motion are
    never both emitted (camera follow becomes relative to the subject, etc.).
    scene: JSON {'subject_motion': str, 'camera_motion': str} (optional)."""
    try:
        decl = _vector_declaration(declaration, preset)
        scene_obj = json.loads(scene) if scene and str(scene).strip() else None
        result = _vector_layers.compile_vector_prompt(decl, scene=scene_obj)
        return json.dumps(result, ensure_ascii=False)
    except Exception as ex:
        return json.dumps({"passed": False, "error": str(ex)}, ensure_ascii=False)

# --- action blocking (figure lock / unannounced move / causation / faction, 2026-12-19) ---

@mcp.tool()
def action_blocking_lint(text: str = "", declaration: str = "",
                         cast_names: str = "") -> str:
    """Lint action-blocking prose and/or a blocking declaration.
    text: prompt prose -> blocking_prompt_* rules (unannounced crossing, 2D
    front/back plane, melee without 0.5-1.0 m contact, friendly fire,
    exaggeration triggers, result-only knockdown without [contact -> force ->
    collapse], shooting without off-hand pin / grapple+shoot mix).
    declaration: JSON blocking {layout, cast, actions, movements} ->
    validate_blocking (figure lock, lane, 3/4 diagonal layout, faction
    ally/enemy targeting + silhouette/colour contrast, movement paths, melee
    contact band, causation triad, off-hand pin). cast_names: JSON list."""
    try:
        decl = json.loads(declaration) if declaration and str(declaration).strip() else None
        names = json.loads(cast_names) if cast_names and str(cast_names).strip() else None
        out = {"schema": "action-blocking-lint/1", "text": None,
               "declaration": None}
        if decl is not None:
            out["declaration"] = _action_blocking.validate_blocking(decl)
        if text and str(text).strip():
            out["text"] = _action_blocking.lint_action_text(
                text, declaration=decl, cast_names=names)
        if out["text"] is None and out["declaration"] is None:
            raise ValueError("give text and/or declaration")
        passed = True
        for key in ("text", "declaration"):
            if isinstance(out.get(key), dict):
                passed = passed and bool(out[key].get("passed"))
        out["passed"] = passed
        return json.dumps(out, ensure_ascii=False)
    except Exception as ex:
        return json.dumps({"passed": False, "error": str(ex)}, ensure_ascii=False)

@mcp.tool()
def action_blocking_compile(declaration: str = "") -> str:
    """Blocking declaration (JSON) -> English prompt fragments + losses
    (3/4 diagonal staging, cast locks, faction contrast, declared movements,
    contact->force->collapse actions, brief crisp muzzle pop / black liquid
    splash vocabulary)."""
    try:
        decl = json.loads(declaration) if declaration and str(declaration).strip() else None
        if decl is None:
            raise ValueError("give declaration (JSON string)")
        return json.dumps(_action_blocking.compile_blocking(decl),
                          ensure_ascii=False)
    except Exception as ex:
        return json.dumps({"passed": False, "error": str(ex)}, ensure_ascii=False)

# --- stateless 3D previz bundle (stage 3: multi-OpenPose / blade Z / BVH), 2026-12-24 ---

@mcp.tool()
def choreo_previz_bundle(spec: str = "", out_dir: str = "", passes: str = "",
                         camera_convention: str = "physical", width: int = 0,
                         height: int = 0, format: str = "coco18",
                         occlusion_margin_m: float = 0.12) -> str:
    """Stateless 3D previz bundle (does not read or change committed state).
    spec: JSON scene {"entities": [{"name", "track" (gnm-pose-track/1 object) or
    "track_path", "offset": [x,y,z], "blade": {"start":[x,y,z],"end":[x,y,z],
    "radius_m":0.02}}], "frames": [0,...], "lens": "standard35", "camera":
    {"pos":[x,y,z]}} (or top-level "track"/"track_path" for one character).
    out_dir: folder for written PNG/BVH files (created if missing).
    passes: JSON list or comma list of openpose,depth,normal,id_mask,bvh,blade
    (empty = openpose,depth,normal,bvh).
    Writes files (openpose_f0000.png, depth_f0000.png, normal_f0000.png,
    id_mask_f0000.png, blade_layer_f0000.png, bvh_<entity>.bvh) and returns a
    compact JSON manifest: paths, frame_count, resolution, camera_convention,
    occlusion_stats, warnings, skipped (missing optional Pillow/NumPy)."""
    try:
        manifest = _previz_bundle.build_previz_bundle(
            spec, out_dir, passes=(passes if str(passes).strip() else None),
            camera_convention=camera_convention,
            width=(int(width) if width else None),
            height=(int(height) if height else None),
            format=format, occlusion_margin_m=float(occlusion_margin_m))
        return json.dumps(manifest, ensure_ascii=False)
    except Exception as ex:
        return json.dumps({"schema": _previz_bundle.BUNDLE_SCHEMA, "ok": False,
                           "error": str(ex)}, ensure_ascii=False)

# --- stateless multi-shot world-state loop & chokepoint validator, 2026-12-24 ---

@mcp.tool()
def choreo_world_loop_validate(spec: str = "", preset: str = "") -> str:
    """Stateless multi-shot world-state loop & chokepoint validator (does not
    read or change committed state).
    spec: JSON {"preset"?, "protagonist"?/"initial_state"?, "enemies"?,
    "reserve_enemy_ids"?, "terrain_width_m"?, "stylized"?, "shots": [
    {"shot_id", "duration_s", "events": [...], "preset"?, "chokepoint"?}]}.
    preset: directing-condition preset (duel_1v1 | alley_bottleneck |
    open_brawl | unrestricted | custom; alias none=unrestricted). Empty/None =
    no selection yet -> status "awaiting_selection" with proposal (suggested,
    reason, options) and NO cap/wall enforcement (continuity still checked).
    Shots carry end-state into the next shot automatically; returns JSON:
    status, passed, selected_preset, proposal/options, violations, shots,
    beats (story-integrity check_beat_contract-compatible), clip_gate_cards,
    final_state."""
    try:
        obj = json.loads(spec) if spec and str(spec).strip() else None
        if not isinstance(obj, dict):
            raise ValueError("spec must be a JSON object")
        out = _world_loop.run_world_loop_spec(
            obj, preset=(str(preset).strip() or None) if preset else None)
        return json.dumps(out, ensure_ascii=False)
    except Exception as ex:
        return json.dumps({"schema": _world_loop.LOOP_SCHEMA, "ok": False,
                           "error": str(ex)}, ensure_ascii=False)

if __name__ == "__main__":
    mcp.run()
