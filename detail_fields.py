"""Detail-upscale correction layer: hair, skin pores, micro-asymmetry.

Question (2026-12-18): can detail be raised by representing hair motion,
skin-pore relief and micro-asymmetry as vector-sum fields, and for how
many people?

Answer shape, measured in detail-upscale-simulation-20261218 (same date,
this machine class, Python 3.12): the representation is cheap, the naive
evaluation is not. steel_parallel.deform_points recomputes distance and
sqrt for every point-field pair every frame; caching the weights once
per template (same vector sum, multiply-add per frame) is ~19x faster
in pure Python, and a NumPy batch matmul is ~430x faster than naive.
NumPy is NOT a dependency of this repo; path C numbers are the ceiling
if it ever becomes one, not a current capability.

Tier point counts are declared assumptions, not anatomy:
  hair       guide strands x segments. Full strand counts are
             interpolated from guides in groom systems; strand-strand
             collision is not modelled here.
  skin       face patch grid carrying pore-relief displacement. Real
             rendering would keep pores in a normal/texture field and
             evaluate only a low-resolution stretch field per frame;
             the grid here is the honest worst case.
  asymmetry  face vertices displaced by low-dimensional bias fields.
             The declaration itself is a few millimetre offsets.

Limits: this layer declares and evaluates fields. It does not make a
generative model draw pores or individual hairs, and framecheck cannot
verify pore identity in pixels. Declaration -> visual-language
fragments (compile_detail_fragments) records what was quantized or
dropped, same unsupported convention as prompt_compile.
"""

import math

import steel_parallel as sp

# ------------------------------------------------------------ tier model

TIERS = {
    "light": {"hair": (128 * 12, 4), "skin": (64 * 64, 3),
              "asymmetry": (512, 8)},
    "standard": {"hair": (256 * 16, 4), "skin": (128 * 128, 3),
                 "asymmetry": (1024, 8)},
    "hero": {"hair": (1024 * 24, 4), "skin": (256 * 256, 3),
             "asymmetry": (4096, 8)},
}

# Measured 2026-12-18, ms per person per frame, median of repeats.
# A: steel_parallel.deform_points as-is. B: cached weights, pure Python
# (this module). C: cached weights, NumPy matmul (not a repo dependency).
# Same template reused across people, so multi-person figures are
# optimistic by cache locality; distinct templates cost more bandwidth.
MEASURED_MS_PER_PERSON = {
    "A_naive": {"light": 90.2, "standard": 294.3, "hero": 1348.6},
    "B_cached_python": {"light": 4.5, "standard": 15.7, "hero": 74.6},
    "C_cached_numpy": {"light": 0.2, "standard": 0.7, "hero": 3.0},
}


def tier_points(tier):
    return sum(n for n, _ in TIERS[tier].values())


def tier_field_evals(tier):
    return sum(n * f for n, f in TIERS[tier].values())


def capacity(tier, budget_ms, path="B_cached_python"):
    """How many people of one tier fit a per-frame detail budget.
    Linear extrapolation from the measured per-person figure; the
    budget is for the detail layer alone, not the whole frame."""
    per = MEASURED_MS_PER_PERSON[path][tier]
    return int(budget_ms // per)


def lod_plan(near_people, budget_ms=41.7, path="B_cached_python"):
    """Assign detail tiers inside the near LOD (cap 60 in engine crowd).

    Priority: up to 2 hero (close-up), up to 10 standard (speaking
    near), the rest light. Over budget, downgrade standard->light,
    then hero->standard, then light->declaration (parameters only,
    no per-frame field evaluation). Returns counts plus estimated
    ms/frame from measured per-person figures."""
    if near_people < 0:
        raise ValueError("near_people must be >= 0")
    counts = {"hero": min(2, near_people),
              "standard": min(10, max(0, near_people - 2)),
              "light": max(0, near_people - 12),
              "declaration": 0}
    if near_people <= 12:
        counts["light"] = 0
        counts["standard"] = max(0, near_people - counts["hero"])

    def est():
        return sum(counts[t] * MEASURED_MS_PER_PERSON[path][t]
                   for t in TIERS)

    downgrades = [("standard", "light"), ("hero", "standard"),
                  ("light", "declaration")]
    for src, dst in downgrades:
        while counts[src] > 0 and est() > budget_ms:
            counts[src] -= 1
            counts[dst] += 1
    return {"counts": counts, "estimated_ms_per_frame": est(),
            "budget_ms": budget_ms, "path": path,
            "kernel": sp.choose_kernel(tier_field_evals("standard"))}


# ------------------------------------------------- cached-weight template

def field_weights(points, fields):
    """Weight matrix rows, same formula as steel_parallel.deform_points:
    max(0, 1 - dist/radius) ** falloff. Computed once per template."""
    rows = []
    for p in points:
        row = []
        for fld in fields:
            radius = float(fld["radius"])
            if radius <= 0:
                raise ValueError("field radius must be > 0")
            d = sp.vnorm(sp.vsub(p, tuple(fld["center"])))
            row.append(max(0.0, 1.0 - d / radius)
                       ** float(fld.get("falloff", 1.0)))
        rows.append(tuple(row))
    return rows


class DetailTemplate:
    """One person's detail geometry with cached field weights.

    components: {name: (points, fields)}; fields carry center/radius/
    falloff, vectors are supplied per frame so the same template serves
    every frame. evaluate() is the identical vector sum to
    deform_points with the declared vectors (verified in tests)."""

    def __init__(self, components):
        self.components = {}
        for name, (points, fields) in components.items():
            self.components[name] = {
                "points": [tuple(p) for p in points],
                "weights": field_weights(points, fields),
                "field_count": len(fields),
            }

    def evaluate(self, vectors_by_component):
        """vectors_by_component: {name: [(x,y,z), ...] per field}.
        Returns {name: deformed points}. Point ranges are processed in
        supernode chunks (scheduling only; result identical)."""
        out = {}
        for name, comp in self.components.items():
            vectors = [tuple(v) for v in vectors_by_component[name]]
            if len(vectors) != comp["field_count"]:
                raise ValueError(
                    f"{name}: {len(vectors)} vectors for "
                    f"{comp['field_count']} fields")
            deformed = [None] * len(comp["points"])
            for start, end in sp.supernode_chunks(len(comp["points"])):
                for i in range(start, end):
                    x, y, z = comp["points"][i]
                    for wi, v in zip(comp["weights"][i], vectors):
                        if wi:
                            x += wi * v[0]
                            y += wi * v[1]
                            z += wi * v[2]
                    deformed[i] = (x, y, z)
            out[name] = deformed
        return out


def evaluate_people(template, people_vectors):
    """Independent people, one template, input order preserved.
    Similar-DOF grouping is trivial here (same tier = same DOF), which
    is the point: keep near-tier people on shared tiers so no warp
    divergence appears in the first place."""
    return [template.evaluate(v) for v in people_vectors]


# ------------------------------------------------------- temporal fixing

def smooth_vectors(previous, current, alpha):
    """Exponential smoothing of field vectors between frames; alpha in
    [0,1] is the weight of the new frame. Micro-asymmetry and hair
    inertia read as flicker without this; alpha itself is an assumption
    to tune per shot, recorded by the caller."""
    if not 0.0 <= alpha <= 1.0:
        raise ValueError("alpha must be in [0, 1]")
    if len(previous) != len(current):
        raise ValueError("vector count changed between frames")
    return [tuple(p[ax] + alpha * (c[ax] - p[ax]) for ax in range(3))
            for p, c in zip(previous, current)]


def correct_hair_chain(points, rest_lengths, iterations=4):
    """Length-constraint correction for one guide strand: iterative
    projection keeping the root fixed. Field displacement alone
    stretches hair; this pulls segment lengths back to rest.
    No collision, no bending stiffness: stated limits."""
    if len(rest_lengths) != len(points) - 1:
        raise ValueError("rest_lengths must be len(points) - 1")
    pts = [tuple(p) for p in points]
    for _ in range(iterations):
        for i in range(1, len(pts)):
            delta = sp.vsub(pts[i], pts[i - 1])
            d = sp.vnorm(delta)
            if d < 1e-12:
                continue
            pts[i] = sp.vadd(pts[i - 1],
                             sp.vscale(delta, rest_lengths[i - 1] / d))
    return pts


# ------------------------------------------- declaration -> visual language

def _band(value, bands):
    for limit, text in bands:
        if value <= limit:
            return text
    return bands[-1][1]


def compile_detail_fragments(spec):
    """Translate a detail declaration into visual-language fragments.

    spec keys (all optional):
      hair: {motion: 0..1, clumping: 0..1, wind_direction: str}
      skin: {pore_density: 0..1, pore_depth: 0..1, roughness: 0..1}
      asymmetry_mm: {brow: mm, mouth_corner: mm, jaw: mm} signed,
                    positive = left side lower/further (declared here)
    Returns {fragments, unsupported}; precision that cannot survive
    translation is recorded, never silently dropped. Sub-millimetre
    asymmetry is below what a prompt can hold: recorded as dropped.
    Unknown keys are dropped-recorded, matching prompt_compile."""
    fragments, unsupported = [], []
    known = {"hair", "skin", "asymmetry_mm", "trace_id"}
    for key in spec:
        if key not in known:
            unsupported.append({"source": key, "value": spec[key],
                                "reason": "unknown detail key",
                                "loss": "dropped"})

    hair = spec.get("hair") or {}
    if "motion" in hair:
        m = float(hair["motion"])
        if not 0.0 <= m <= 1.0:
            unsupported.append({"source": "hair.motion", "value": m,
                                "reason": "outside 0..1", "loss": "dropped"})
        else:
            fragments.append("머리카락이 " + _band(m, [
                (0.2, "거의 흔들리지 않고 가닥이 붙어 있음"),
                (0.5, "바람에 끝부분만 가볍게 흔들림"),
                (0.8, "가닥이 갈라지며 얼굴 옆으로 흩날림"),
                (1.0, "강하게 흩날려 얼굴을 부분적으로 가림")]))
            unsupported.append({"source": "hair.motion", "value": m,
                                "reason": "quantized to motion band",
                                "loss": "quantized"})
    if hair.get("wind_direction"):
        fragments.append(f"머리카락 흐름 방향: {hair['wind_direction']}")

    skin = spec.get("skin") or {}
    if skin:
        depth = float(skin.get("pore_depth", 0.0))
        density = float(skin.get("pore_density", 0.0))
        if not (0.0 <= depth <= 1.0 and 0.0 <= density <= 1.0):
            unsupported.append({"source": "skin", "value": skin,
                                "reason": "outside 0..1", "loss": "dropped"})
        else:
            fragments.append("피부 표면에 " + _band(depth, [
                (0.25, "모공이 거의 보이지 않는 매끈한 질감"),
                (0.6, "가까이서 모공과 미세 요철이 보이는 질감"),
                (1.0, "모공과 요철이 뚜렷하게 드러나는 거친 질감")]))
            unsupported.append(
                {"source": "skin.pore_density/pore_depth",
                 "value": [density, depth],
                 "reason": "pore pattern is texture, not per-pore "
                           "geometry; density/depth quantized to "
                           "texture description",
                 "loss": "quantized"})

    asym = spec.get("asymmetry_mm") or {}
    labels = {"brow": "왼쪽 눈썹", "mouth_corner": "왼쪽 입꼬리",
              "jaw": "턱선 왼쪽"}
    for key, mm in asym.items():
        if key not in labels:
            unsupported.append({"source": f"asymmetry_mm.{key}",
                                "value": mm, "reason": "unknown site",
                                "loss": "dropped"})
            continue
        mm = float(mm)
        if abs(mm) < 1.0:
            unsupported.append(
                {"source": f"asymmetry_mm.{key}", "value": mm,
                 "reason": "sub-millimetre asymmetry cannot be held "
                           "by a prompt", "loss": "dropped"})
        else:
            side = "왼쪽" if mm > 0 else "오른쪽"
            label = labels[key].replace("왼쪽", side)
            fragments.append(
                f"{label}이 반대쪽보다 {abs(mm):.0f}mm쯤 "
                + _band(abs(mm), [(2.0, "미세하게 낮음"),
                                   (4.0, "눈에 띄게 낮음"),
                                   (1e9, "확연히 낮음")]))
            unsupported.append({"source": f"asymmetry_mm.{key}",
                                "value": mm,
                                "reason": "millimetre value rounded, "
                                          "band description only",
                                "loss": "quantized"})

    out = {"schema": "detail-compile/1", "fragments": fragments,
           "unsupported": unsupported}
    if "trace_id" in spec:
        out["trace_id"] = spec["trace_id"]
    return out
