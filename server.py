#!/usr/bin/env python3
"""Motion-lang MCP prototype server (stdio). Tools: eval/check/inspect/tx/export."""
import copy, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mcp.server.mcpserver import MCPServer
from engine import parse, evaluate, build_frames, build_previz, check as engine_check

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

if __name__ == "__main__":
    mcp.run()
