#!/usr/bin/env python3
"""MCP stdio client test: train/car/bowl/fish/bird scenario, FAIL/PASS/cartoon."""
import asyncio, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

def dsl(preset, picker_x, picker_run, bird_x, bird_y, fish_ex=1.0):
    return f"""
physics preset={preset}
actor rider = biped(mass=70)
actor picker = biped(mass=65)
actor bird = avian(mass=1.2)
actor fish1 = aquatic(mass=0.3, exaggerate={fish_ex})
actor fish2 = aquatic(mass=0.3)
prop train = rigid(mass=40000)
prop car = rigid(mass=1500, break_at=80000)
prop bowl = rigid(mass=2.0, break_at=300)
scene crash {{
  attach(rider, train)
  attach(bowl, rider)
  attach(fish1, bowl)
  attach(fish2, bowl)
  picker at({picker_x},0)
  bird at({bird_x},{bird_y})
  over(0..2.0) train | move(dir=+x, speed=12)
  over(0..2.0) car | move(dir=-x, speed=8)
  on collide(train, car) ->
  bowl | shake(from=impulse)
  fish1 | jump_out(vy=2.2, vx_rel=-0.7, height=4.4)
  picker | reach(fish1, window=1.5, run={str(picker_run).lower()}, speed=3.0)
  bird | dive(target=fish2, window=0.3..1.2, speed=15)
}}
"""

def text(res):
    return "".join(getattr(c, "text", "") for c in res.content)

async def main():
    params = StdioServerParameters(command=sys.executable,
                                   args=[os.path.join(HERE, "server.py")])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            tools = [t.name for t in (await s.list_tools()).tools]
            print("TOOLS:", tools)

            cases = [
                ("A_doc_placement_realistic", dsl("realistic", 6, False, -8, 6)),
                ("B_adjusted_realistic", dsl("realistic", 9, True, 18, 7)),
                ("B_adjusted_realistic_fish_ex1.2", dsl("realistic", 9, True, 18, 7, fish_ex=1.2)),
                ("B_adjusted_cartoon", dsl("cartoon", 9, True, 18, 7)),
                ("A_doc_placement_cartoon", dsl("cartoon", 6, False, -8, 6)),
            ]
            for name, code in cases:
                r = json.loads(text(await s.call_tool("eval", {"dsl": code})))
                shake = next((e for e in r["events"] if e["type"] == "shake"), {})
                print(f"\n== {name} == passed={r['passed']} committed={r.get('committed')}")
                print(f"   shake effective={shake.get('effective')} threshold={shake.get('threshold')} "
                      f"margin={shake.get('margin_ratio')} triggered={shake.get('triggered')}")
                for l in r["lint"]:
                    print(f"   lint {l['rule']}[{l['severity']}]: {'PASS' if l['ok'] else 'FAIL'} {l['detail']}")
                print(f"   landing={r.get('landing')} unsupported={r['unsupported']}")

            print("\nTX snapshot:", text(await s.call_tool("tx", {"action": "snapshot", "name": "s1"})))
            print("TX list:", text(await s.call_tool("tx", {"action": "list"})))
            out = os.path.join(HERE, "export_timeline.json")
            print("EXPORT:", text(await s.call_tool("export", {"path": out})))
            insp = json.loads(text(await s.call_tool("inspect", {})))
            print("INSPECT preset:", insp["preset"], "entities:", insp["entities"])
            print("TX restore:", text(await s.call_tool("tx", {"action": "restore", "name": "s1"})))
            vp = json.loads(text(await s.call_tool("vector_layer_presets", {})))
            ve = json.loads(text(await s.call_tool(
                "vector_layers_eval", {"preset": "sword_clash", "frames": 48})))
            vc = json.loads(text(await s.call_tool(
                "vector_layers_compile", {"preset": "sword_clash",
                    "scene": json.dumps({"subject_motion": "돌진", "camera_motion": "트래킹"})})))
            print("VECTOR presets:", [p["name"] for p in vp["presets"]],
                  "eval passed:", ve["passed"], "compile double_count ok:",
                  vc["double_count"]["ok"], "ref:", vc["reference_frame"])

asyncio.run(main())
