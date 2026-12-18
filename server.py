#!/usr/bin/env python3
"""Motion-lang MCP prototype server (stdio). Tools: eval/inspect/tx/export."""
import copy, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mcp.server.mcpserver import MCPServer
from engine import parse, evaluate, build_frames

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
def export(path: str = "", lens: str = "") -> str:
    """Export committed timeline JSON with lens-projected frames.
    lens: preset name (wide24|standard35|tele85|fisheye); empty = scene-declared
    lens or standard35. Projection is output-only; physics results unchanged.
    Writes to path if given, else returns JSON inline."""
    if state["result"] is None:
        return json.dumps({"error": "no committed state"}, ensure_ascii=False)
    r = state["result"]
    try:
        projected = build_frames(r, lens or None)
    except Exception as ex:
        return json.dumps({"error": str(ex)}, ensure_ascii=False)
    payload = {"scene": "choreo-prototype", "preset": r["preset"],
               "entities": r["entities"], "attachments": r["attachments"],
               "events": r["events"], "trajectory": r.get("trajectory", []),
               "landing": r.get("landing"),
               "lens": projected["lens"], "camera": projected["camera"],
               "frames": projected["frames"],
               "lint": r["lint"], "passed": r["passed"]}
    if path:
        with open(path, "w") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        return json.dumps({"written": path, "events": len(payload["events"])},
                          ensure_ascii=False)
    return json.dumps(payload, ensure_ascii=False)

if __name__ == "__main__":
    mcp.run()
