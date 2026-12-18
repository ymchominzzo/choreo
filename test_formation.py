#!/usr/bin/env python3
"""Formation vocabulary tests (kpop-formation grammar): v_shape/line/
circle/two_rows placement, transition crossing verdicts, center_swap,
spacing lint, members mismatch, tempo conversion.
All constants are engine assumptions, not measurements:
default bpm=120 (1 bar=2s at 4 beats/bar), spacing=1.2m, depth=1.0m,
min_spacing floor=0.8m, body diameter floor=0.5m, lane step=0.6m."""
import math
import engine

ACTORS5 = "".join(f"actor D{i} = biped(mass=55, scale=1.0)\n"
                  for i in range(1, 6))
ACTORS6 = ACTORS5 + "actor D6 = biped(mass=55, scale=1.0)\n"


def run(dsl):
    r = engine.evaluate(engine.parse(dsl))
    assert r["unsupported"] == [], r["unsupported"]
    return r


def lint(r, rule):
    return [l for l in r["lint"] if l["rule"] == rule]


def main():
    # 1. 5-person V placement, exact slots in declaration order
    r = run(ACTORS5 + "formation v_shape(members=5, spacing=1.2, depth=1.0)\n")
    assert r["passed"], r["lint"]
    assert r["positions"] == {
        "D1": [0.0, 0.0, 0.0], "D2": [-1.2, 0.0, 1.0], "D3": [1.2, 0.0, 1.0],
        "D4": [-2.4, 0.0, 2.0], "D5": [2.4, 0.0, 2.0]}, r["positions"]
    assert r["formation"]["kind"] == "v_shape"
    assert r["formation"]["slots"]["D4"] == [-2.4, 2.0]
    assert lint(r, "spacing")[0]["ok"]
    print("v_shape 5 placement OK", r["formation"]["slots"])

    # 2. line / circle / two_rows geometry
    r = run(ACTORS5 + "formation line(members=5, spacing=1.2)\n")
    assert [r["positions"][f"D{i}"][0] for i in range(1, 6)] == \
        [-2.4, -1.2, 0.0, 1.2, 2.4]
    assert all(r["positions"][f"D{i}"][2] == 0.0 for i in range(1, 6))
    r = run(ACTORS5 + "formation circle(members=5, spacing=1.2)\n")
    slots = [tuple(r["formation"]["slots"][f"D{i}"]) for i in range(1, 6)]
    radius = 1.2 / (2 * math.sin(math.pi / 5))
    assert abs(slots[0][0]) < 1e-9 and abs(slots[0][1] + radius) < 1e-3, slots
    for i in range(5):  # neighbour chord == spacing
        assert abs(math.dist(slots[i], slots[(i + 1) % 5]) - 1.2) < 2e-3
    r = run(ACTORS6 + "formation two_rows(members=6, spacing=1.2, depth=1.0)\n")
    assert r["formation"]["slots"] == {
        "D1": [-1.2, 0.0], "D2": [0.0, 0.0], "D3": [1.2, 0.0],
        "D4": [-0.6, 1.0], "D5": [0.6, 1.0], "D6": [1.8, 1.0]}, \
        r["formation"]["slots"]  # back row half-slot zigzag offset
    print("line/circle/two_rows geometry OK, circle radius", round(radius, 3))

    # 3. transition V -> line: bars=2 at default 120bpm = 4.0s;
    #    straight paths cross too close (fail), curve lanes separate (pass)
    base = ACTORS5 + "formation v_shape(members=5, spacing=1.2, depth=1.0)\n"
    r = run(base + "over(bars=2) formation | transition(to=line, paths=curve)\n")
    ev = r["transitions"][0]
    assert r["passed"], r["lint"]
    assert ev["duration_s"] == 4.0 and ev["beats"] == 8.0 and ev["bpm"] == 120.0
    assert ev["arrival_error_m"] == 0.0 and ev["min_dist_m"] >= 0.5, ev
    assert len(ev["crossings"]) == 3, ev  # geometric crossings, depth-separated
    assert [r["positions"][f"D{i}"] for i in range(1, 6)] == \
        [[x, 0.0, 0.0] for x in (-2.4, -1.2, 0.0, 1.2, 2.4)]
    assert r["formation"]["final_kind"] == "line"
    print("transition curve OK min_dist", ev["min_dist_m"],
          "crossings", ev["crossings"], "lanes", ev["lanes"])
    r = run(base + "over(bars=2) formation | transition(to=line, paths=straight)\n")
    ev = r["transitions"][0]
    assert not r["passed"] and not lint(r, "crossing")[0]["ok"], r["lint"]
    assert ev["min_dist_m"] == 0.25 and len(ev["crossings"]) == 3, ev
    print("transition straight crossing FAIL as expected min_dist",
          ev["min_dist_m"])

    # tempo override: 60bpm -> 1 bar = 4.0s; too-fast transition timing lint
    r = run("tempo bpm=60\n" + base +
            "over(bars=1) formation | transition(to=line, paths=curve)\n")
    assert r["transitions"][0]["duration_s"] == 4.0, r["transitions"]
    r = run(base + "over(beats=1, bpm=240) formation | "
                   "transition(to=line, paths=curve)\n")
    assert not r["passed"] and not lint(r, "timing")[0]["ok"], r["lint"]
    print("tempo conversion + speed timing lint OK, max_speed",
          r["transitions"][0]["max_speed_mps"], "m/s in 0.25s")

    # 4. center_swap: straight is head-on (min_dist 0, fail),
    #    curve depth lanes pass; beats=4 at 120bpm = 2.0s
    r = run(base + "center_swap(from=D1, to=D3, beats=4)\n")
    ev = r["transitions"][0]
    assert not r["passed"] and ev["min_dist_m"] == 0.0, ev
    assert ev["duration_s"] == 2.0 and ev["crossings"] == [["D1", "D3"]]
    r = run(base + "center_swap(from=D1, to=D3, beats=4, paths=curve)\n")
    ev = r["transitions"][0]
    assert r["passed"], r["lint"]
    assert ev["min_dist_m"] >= 0.5 and ev["lanes"] == {"D1": -0.4, "D3": 0.4}
    assert r["positions"]["D1"] == [1.2, 0.0, 1.0]
    assert r["positions"]["D3"] == [0.0, 0.0, 0.0]
    assert ev["arrival_error_m"] == 0.0
    print("center_swap straight FAIL / curve OK min_dist", ev["min_dist_m"])

    # 5. spacing violation: line spacing 0.5m < 0.8m floor
    r = run(ACTORS5 + "formation line(members=5, spacing=0.5)\n")
    assert not r["passed"] and not lint(r, "spacing")[0]["ok"], r["lint"]
    assert "0.500m" in lint(r, "spacing")[0]["detail"]
    print("spacing violation lint OK:", lint(r, "spacing")[0]["detail"])

    # 6. members mismatch: check() error with line + eval formation lint
    bad = ACTORS5 + "formation v_shape(members=4, spacing=1.2, depth=1.0)\n"
    c = engine.check(bad)
    assert not c["ok"]
    assert any("members=4" in e["reason"] and e["line"] == 6
               for e in c["errors"]), c["errors"]
    r = run(bad)
    assert not r["passed"] and not lint(r, "formation")[0]["ok"], r["lint"]
    # unknown kind / unknown swap target are check errors too
    c = engine.check(ACTORS5 + "formation diamond(members=5)\n")
    assert not c["ok"] and "unknown formation" in c["errors"][0]["reason"]
    c = engine.check(base + "center_swap(from=D1, to=D9, beats=4)\n")
    assert not c["ok"] and any("D9" in e["reason"] for e in c["errors"])
    c = engine.check(base + "over(bars=2) formation | transition(to=line, paths=curve)\n")
    assert c["ok"] and "v_shape" in c["vocabulary"]["formation"], c
    print("members mismatch + unknown kind/target check OK")

    print("ALL PASS")


if __name__ == "__main__":
    main()
