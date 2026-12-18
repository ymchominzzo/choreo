"""Detail-fields tests. Run: python3 test_detail_fields.py
Exactness claim: cached-weight evaluation == deform_points vector sum.
Capacity figures are the 2026-12-18 measurements recorded in the
module; tests check the arithmetic, not the machine."""
import math
import random

import detail_fields as df
import steel_parallel as sp

fails = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name
          + (f" {detail}" if detail else ""))
    if not cond:
        fails.append(name)


# 1. tier arithmetic
check("tier points", df.tier_points("light") == 6144
      and df.tier_points("standard") == 21504
      and df.tier_points("hero") == 94208)
check("tier evals", df.tier_field_evals("standard") == 73728
      and df.tier_field_evals("hero") == 327680)

# 2. cached template == naive deform_points, exact
rng = random.Random(7)
components, vectors = {}, {}
for comp, (n, f) in {"hair": (300, 4), "skin": (200, 3)}.items():
    points = [(rng.random(), rng.random(), rng.random())
              for _ in range(n)]
    fields = [dict(center=(0.5, 0.5, 0.5),
                   vector=(0.01 * (i + 1), -0.005, 0.002),
                   radius=1.5, falloff=1.0) for i in range(f)]
    components[comp] = (points, fields)
    vectors[comp] = [fld["vector"] for fld in fields]
template = df.DetailTemplate(components)
got = template.evaluate(vectors)
max_err = 0.0
for comp, (points, fields) in components.items():
    want, _ = sp.deform_points(points, fields)
    for a, b in zip(got[comp], want):
        max_err = max(max_err, max(abs(x - y) for x, y in zip(a, b)))
check("cached == naive deform_points", max_err < 1e-12,
      f"max_err={max_err:.2e}")
try:
    template.evaluate({"hair": [(0, 0, 0)], "skin": vectors["skin"]})
    check("vector count enforced", False)
except ValueError:
    check("vector count enforced", True)
people = df.evaluate_people(template, [vectors, vectors])
check("people order/count", len(people) == 2
      and people[0]["hair"] == people[1]["hair"])

# 3. capacity + LOD plan from measured figures
check("capacity B standard 24fps", df.capacity("standard", 41.7) == 2)
check("capacity C standard 24fps",
      df.capacity("standard", 41.7, "C_cached_numpy") == 59)
check("capacity A hero 1s", df.capacity("hero", 1000, "A_naive") == 0)
plan = df.lod_plan(60, budget_ms=41.7)
check("lod 60 within budget",
      sum(plan["counts"].values()) == 60
      and plan["estimated_ms_per_frame"] <= 41.7, str(plan))
plan_c = df.lod_plan(60, budget_ms=41.7, path="C_cached_numpy")
check("lod numpy keeps detail",
      plan_c["counts"]["hero"] == 2
      and plan_c["counts"]["standard"] == 10, str(plan_c["counts"]))
check("lod small cast", df.lod_plan(3, budget_ms=1000)["counts"]
      == {"hero": 2, "standard": 1, "light": 0, "declaration": 0})

# 4. smoothing + hair length correction
sm = df.smooth_vectors([(0, 0, 0)], [(1, 2, 3)], 0.25)
check("smooth", sm == [(0.25, 0.5, 0.75)])
chain = [(0, 0, 0), (0.3, -0.1, 0), (0.7, -0.5, 0), (1.2, -0.6, 0)]
rest = [0.25, 0.25, 0.25]
fixed = df.correct_hair_chain(chain, rest, iterations=8)
lengths = [sp.vnorm(sp.vsub(fixed[i], fixed[i - 1]))
           for i in range(1, len(fixed))]
check("hair lengths restored",
      all(math.isclose(a, b, abs_tol=1e-9)
          for a, b in zip(lengths, rest)), str(lengths))
check("hair root fixed", fixed[0] == (0, 0, 0))

# 5. declaration compile: fragments + recorded losses
out = df.compile_detail_fragments({
    "hair": {"motion": 0.65, "wind_direction": "왼쪽에서 오른쪽"},
    "skin": {"pore_density": 0.7, "pore_depth": 0.8},
    "asymmetry_mm": {"brow": 2.4, "mouth_corner": 0.4, "ear": 3},
    "mystery": 1,
    "trace_id": "beat:1>shot:2>dsl:3>frame:4>check:5"})
check("fragments made", len(out["fragments"]) == 4,
      str(out["fragments"]))
losses = {(u["source"], u["loss"]) for u in out["unsupported"]}
check("losses recorded",
      ("hair.motion", "quantized") in losses
      and ("asymmetry_mm.mouth_corner", "dropped") in losses
      and ("asymmetry_mm.ear", "dropped") in losses
      and ("mystery", "dropped") in losses, str(losses))
check("trace passes", out["trace_id"].startswith("beat:"))
bad = df.compile_detail_fragments({"hair": {"motion": 2.0}})
check("out of range dropped not clamped",
      bad["fragments"] == []
      and bad["unsupported"][0]["loss"] == "dropped")

print("ALL PASS" if not fails else f"FAILURES: {fails}")
raise SystemExit(1 if fails else 0)
