#!/usr/bin/env python3
"""Lens output layer test: projection differences, straight-line curvature,
physics invariance across lenses. Direct engine + MCP export call."""
import asyncio, json, math, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))
sys.path.insert(0, HERE)
from engine import parse, evaluate, build_frames, project, resolve_lens

DSL = """
physics preset=realistic
lens {lens}
actor rider = biped(mass=70)
actor picker = biped(mass=65)
actor bird = avian(mass=1.2)
actor fish1 = aquatic(mass=0.3, exaggerate=1.2, z=1.5)
actor fish2 = aquatic(mass=0.3)
prop train = rigid(mass=40000)
prop car = rigid(mass=1500, break_at=80000)
prop bowl = rigid(mass=2.0, break_at=300)
scene crash {{
  attach(rider, train)
  attach(bowl, rider)
  attach(fish1, bowl)
  attach(fish2, bowl)
  picker at(9,0)
  bird at(18,7)
  over(0..2.0) train | move(dir=+x, speed=12)
  over(0..2.0) car | move(dir=-x, speed=8)
  on collide(train, car) ->
  bowl | shake(from=impulse)
  fish1 | jump_out(vy=2.2, vx_rel=-0.7, height=4.4)
  picker | reach(fish1, window=1.5, run=true, speed=3.0)
  bird | dive(target=fish2, window=0.3..1.2, speed=15)
}}
"""

def main():
    # 1) physics invariance: lens declared in DSL must not change physics
    landings = {}
    for name in ("wide24", "tele85", "fisheye"):
        r = evaluate(parse(DSL.format(lens=name)))
        landings[name] = r["landing"]
        print(f"eval lens={name}: passed={r['passed']} landing={r['landing']} "
              f"unsupported={r['unsupported']}")
    assert len({(v["t"], v["x"]) for v in landings.values()}) == 1, landings
    print("PHYSICS INVARIANT: landing identical across declared lenses")

    # 2) same committed result, three lens exports: screen coords differ
    r = evaluate(parse(DSL.format(lens="standard35")))
    for name in ("wide24", "standard35", "tele85", "fisheye"):
        out = build_frames(r, name)
        last = out["frames"][-1]["entities"]["fish1"]
        first = out["frames"][0]["entities"]["fish1"]
        print(f"export lens={name}: fish1 first screen={first['screen']} "
              f"blur={first['blur_radius_px']}px | landing screen={last['screen']} "
              f"in_frame={last['in_frame']} world={last['world']}")

    # 3) straight world line -> screen curvature.
    # Deviation normalized by chord length: raw px scales with focal length.
    for name in ("tele85", "standard35", "wide24", "fisheye"):
        lens = resolve_lens(name)
        pts = [project((x, 4.4, 0.0), lens)["screen"]
               for x in [i * 1.0 for i in range(-10, 11)]]
        (x0, y0), (x1, y1) = pts[0], pts[-1]
        dev = max(abs((y1 - y0) * px - (x1 - x0) * py + x1 * y0 - y1 * x0)
                  / math.hypot(y1 - y0, x1 - x0) for px, py in pts)
        chord = math.hypot(x1 - x0, y1 - y0)
        print(f"straight line y=4.4 z=0 x=-10..10 lens={name}: "
              f"max chord deviation={dev:.1f}px ({dev / chord * 100:.2f}% of chord) "
              f"endpoints={pts[0]}..{pts[-1]}")

    # 4) depth blur: same x,y at different z, standard35
    lens = resolve_lens("standard35")
    for z in (-10.0, 0.0, 10.0, 30.0):
        p = project((2.0, 2.0, z), lens)
        print(f"blur z={z}: depth={p['depth_m']}m blur_radius={p['blur_radius_px']}px "
              f"screen={p['screen']}")

async def mcp_export():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    params = StdioServerParameters(command=sys.executable,
                                   args=[os.path.join(HERE, "server.py")])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            def text(res):
                return "".join(getattr(c, "text", "") for c in res.content)
            r = json.loads(text(await s.call_tool(
                "eval", {"dsl": DSL.format(lens="wide24")})))
            print(f"\nMCP eval committed={r.get('committed')} landing={r.get('landing')}")
            for name in ("wide24", "tele85", "fisheye"):
                p = json.loads(text(await s.call_tool("export", {"lens": name})))
                last = p["frames"][-1]["entities"]["fish1"]
                print(f"MCP export lens={name}: landing={p['landing']} "
                      f"fish1 landing screen={last['screen']} blur={last['blur_radius_px']}px "
                      f"frames={len(p['frames'])}")

if __name__ == "__main__":
    main()
    asyncio.run(mcp_export())
