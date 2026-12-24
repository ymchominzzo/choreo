#!/usr/bin/env python3
"""deformation_guide — 재질별 변형 정도 · 운동 중첩(충격 접지) 지점 변형 가이드.

사용자 지시(원문):
  "[#73776] 변형정도에대한 가이드, 운동중첩(충격 접지)지점변형에 대한 가이드라인도 필요함."

순수 표준 라이브러리(의존성 0) · 결정적 · 부작용 없음. choreo 의 #0 WORLD_LOCK
(설계된 외형 변화만 · 단조 누적) 과 surface_decals 의 `cumulative_damage` 영구 데칼을
같은 규칙으로 잇는 **가이드 계산 모듈**이다(MCP 도구 아님).

1) 재질별 변형 정도 — `MATERIAL_PROFILES`
----------------------------------------
* **소성(plastic, 영구 잔류)** — `metal_shutter`(함몰·칼자국) · `concrete`(균열·파편) ·
  `wood`(쪼개짐). 충격 뒤 복원되지 않고 `residual_compression_m`(잔류 함몰)이 남으며,
  `cumulative_damage` 영구 데칼/흉터(`emits_persistent_scar=True`)를 다음 컷까지 유지한다.
* **탄성(elastic, 복원)** — `skin_muscle`(피부·근육) · `shoe_sole`(신발 밑창) ·
  `cloth_garment`(천·옷자락). 충격 뒤 **2~6프레임 내** 원형으로 복원한다(복원 프레임은
  변형량에 비례, `recovery_frames` = (2, 6)). 영구 데칼을 남기지 않는다.

2) 장르 과장 상한 — `DEFORMATION_GENRE_CAPS`
-------------------------------------------
* `realistic` — 실물 비례 최소(압축률 ≤ 6%).
* `stylized` — 중간(압축률 ≤ 15%).
* `cel` — **부피 보존 스쿼시&스트레치 허용**(압축률 ≤ 35%).

상한은 세 축 모두 **비율(무차원)** 이다: `max_compression`(패치 두께 대비 압축률),
`max_bulge_ratio`(접촉 반지름 대비 접선 팽창률), `max_wave_ratio`(압축 깊이 대비 후폭풍 파동).

3) 운동 중첩·충격 접지 지점 변형 — `compute_impact_overlap()`
-----------------------------------------------------------
**관통(clipping)도 즉시 강체 튕김(instant rigid bounce)도 금지.** 접촉점 중심 **1~3프레임**
(기본 3) 순서로만 변형이 흐른다:

 ① `local_compression` — 닿은 지점만 법선 반대 방향(`-normal`)으로 국소 압축.
 ② `tangential_bulge` — 주변부가 접선 방향으로 미세하게 부풀어 오름(부피 보존:
     `(1+b)^2 * (1-c) = 1`, 즉 `b = 1/sqrt(1-c) - 1`).
 ③ `follow_through` — 충격파가 주변 재질·옷자락으로 전달(파동 진폭) + 소성이면 영구 잔류
     함몰·흉터 플래그(`emits_persistent_scar`).

`frames=2` 는 ②③을 한 프레임(`tangential_bulge` + `wave_amplitude_m`)에 합치고,
`frames=1` 은 ①만 쓴다. 압축률은 항상 `c < 1` 로 상한이 걸려 접지면이 재질을 뚫지 않는다.

공개 API
--------
* 상수: `SCHEMA`, `MATERIAL_PROFILES`, `DEFORMATION_GENRE_CAPS`, `PLASTIC_MATERIALS`,
  `ELASTIC_MATERIALS`, `OVERLAP_STEPS`, `REFERENCE_IMPACT_SPEED_MPS`, `RESIDUAL_FRACTION`,
  `RECOVERY_FRAME_RANGE`(2, 6), `OVERLAP_FRAME_RANGE`(1, 3), `MAX_OVERLAP_FRAMES`.
* `guide_table()` — 재질·장르 상한·단계 표를 JSON 안전 dict 로 반환.
* `material_profile(material)` / `genre_cap(genre)` — 검증된 사본.
* `compute_impact_overlap(material, *, normal, impact_speed, contact_point=..., deformation_scale=1.0,
  genre="stylized", frames=None, contact_radius_m=0.25, patch_thickness_m=None, tangent=None,
  scar_size_m=None)` — 1~3프레임 변형 시퀀스 dict.
* `suggest_decal(result, host_id, *, shot_id=None, size_m=None, opacity=None)` —
  영구 흉터가 있으면 `surface_decals.DecalSystem.add()` 에 그대로 넣을 옵션 dict,
  없으면 `None`.
"""

from __future__ import annotations

import copy
import math

__all__ = [
    "SCHEMA", "MATERIAL_PROFILES", "DEFORMATION_GENRE_CAPS", "PLASTIC_MATERIALS",
    "ELASTIC_MATERIALS", "OVERLAP_STEPS", "REFERENCE_IMPACT_SPEED_MPS",
    "RESIDUAL_FRACTION", "RECOVERY_FRAME_RANGE", "OVERLAP_FRAME_RANGE",
    "MAX_OVERLAP_FRAMES", "guide_table", "material_profile", "genre_cap",
    "compute_impact_overlap", "suggest_decal",
]

SCHEMA = "deformation_guide/1"

# 기준 충격 속도(m/s) — 이 속도에서 base_strain 이 그대로 나온다.
REFERENCE_IMPACT_SPEED_MPS = 6.0
# 충격 속도 계수 상한(과도한 속도로 base_strain 이 무한정 커지지 않게).
MAX_SPEED_FACTOR = 1.5
# 소성 재질의 영구 잔류 비율(피크 압축 깊이 대비).
RESIDUAL_FRACTION = 0.6
# 탄성 재질 복원 프레임 범위(접촉 프레임 기준) — 사용자 지시 "2~6프레임 내 복원".
RECOVERY_FRAME_RANGE = (2, 6)
# 운동 중첩·충격 접지 변형 프레임 범위 — "접촉점 중심 1~3프레임".
OVERLAP_FRAME_RANGE = (1, 3)
MAX_OVERLAP_FRAMES = OVERLAP_FRAME_RANGE[1]
# 물리적 하드 상한 — 압축률이 이 값을 넘으면 재질을 관통한다.
MAX_STRAIN_PHYSICAL = 0.6

OVERLAP_STEPS = (
    ("local_compression", "국소 압축 — 접촉점만 -normal 방향으로 눌림"),
    ("tangential_bulge", "접선 팽창 — 주변부가 접선 방향으로 부피 보존 팽창"),
    ("follow_through", "전파·후폭풍 — 충격파 전달 + 소성은 영구 잔류·흉터 플래그"),
)

# 장르 과장 상한 — 세 값 모두 비율(무차원).
DEFORMATION_GENRE_CAPS = {
    "realistic": {
        "label": "실물 비례 최소",
        "max_compression": 0.06,
        "max_bulge_ratio": 0.035,
        "max_wave_ratio": 0.20,
        "volume_preserving_squash": False,
    },
    "stylized": {
        "label": "중간 과장",
        "max_compression": 0.15,
        "max_bulge_ratio": 0.09,
        "max_wave_ratio": 0.35,
        "volume_preserving_squash": False,
    },
    "cel": {
        "label": "부피 보존 스쿼시&스트레치 허용",
        "max_compression": 0.35,
        "max_bulge_ratio": 0.30,
        "max_wave_ratio": 0.60,
        "volume_preserving_squash": True,
    },
}

# 재질별 변형 정도 표.
#   base_strain      — deformation_scale=1 · 기준 속도에서의 압축률(패치 두께 대비)
#   recovery_frames  — (lo, hi) 복원 프레임 범위. 소성은 (0, 0) = 복원 없음
#   emits_decal      — 영구 흉터 데칼 발행 여부(소성만 True)
#   decal_pattern    — surface_decals.DECAL_PATTERNS 중 하나
#   surface_type     — surface_decals.SURFACE_TYPES 중 하나(데칼 호스트 기본 표면)
MATERIAL_PROFILES = {
    "metal_shutter": {
        "label": "금속 셔터",
        "damage": "함몰·칼자국",
        "compliance": "plastic",
        "base_strain": 0.03,
        "recovery_frames": (0, 0),
        "emits_decal": True,
        "decal_pattern": "crack",
        "decal_label": "dent",
        "surface_type": "shutter",
        "cumulative_damage": True,
    },
    "concrete": {
        "label": "콘크리트",
        "damage": "균열·파편",
        "compliance": "plastic",
        "base_strain": 0.015,
        "recovery_frames": (0, 0),
        "emits_decal": True,
        "decal_pattern": "crack",
        "decal_label": "crack",
        "surface_type": "wall",
        "cumulative_damage": True,
    },
    "wood": {
        "label": "목재",
        "damage": "쪼개짐",
        "compliance": "plastic",
        "base_strain": 0.025,
        "recovery_frames": (0, 0),
        "emits_decal": True,
        "decal_pattern": "crack",
        "decal_label": "split",
        "surface_type": "prop",
        "cumulative_damage": True,
    },
    "skin_muscle": {
        "label": "피부·근육",
        "damage": "눌림 후 복원",
        "compliance": "elastic",
        "base_strain": 0.14,
        "recovery_frames": RECOVERY_FRAME_RANGE,
        "emits_decal": False,
        "decal_pattern": None,
        "decal_label": None,
        "surface_type": None,
        "cumulative_damage": False,
    },
    "shoe_sole": {
        "label": "신발 밑창",
        "damage": "눌림 후 복원",
        "compliance": "elastic",
        "base_strain": 0.10,
        "recovery_frames": RECOVERY_FRAME_RANGE,
        "emits_decal": False,
        "decal_pattern": None,
        "decal_label": None,
        "surface_type": None,
        "cumulative_damage": False,
    },
    "cloth_garment": {
        "label": "천·옷자락",
        "damage": "눌림 후 복원",
        "compliance": "elastic",
        "base_strain": 0.18,
        "recovery_frames": RECOVERY_FRAME_RANGE,
        "emits_decal": False,
        "decal_pattern": None,
        "decal_label": None,
        "surface_type": None,
        "cumulative_damage": False,
    },
}

PLASTIC_MATERIALS = tuple(k for k, v in MATERIAL_PROFILES.items() if v["compliance"] == "plastic")
ELASTIC_MATERIALS = tuple(k for k, v in MATERIAL_PROFILES.items() if v["compliance"] == "elastic")


# ---------------------------------------------------------------------------
# small vector helpers (pure stdlib)
# ---------------------------------------------------------------------------

def _finite(x, name):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise ValueError(f"{name} must be a number")
    x = float(x)
    if not math.isfinite(x):
        raise ValueError(f"{name} must be finite")
    return x


def _vec3(v, name):
    if isinstance(v, (str, bytes)) or not isinstance(v, (list, tuple)) or len(v) != 3:
        raise ValueError(f"{name} must be a 3-vector [x, y, z]")
    return tuple(_finite(c, f"{name}[{i}]") for i, c in enumerate(v))


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _norm(a):
    return math.sqrt(_dot(a, a))


def _scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _unit(v, name):
    n = _norm(v)
    if n <= 1e-12:
        raise ValueError(f"{name} must be non-zero")
    return (v[0] / n, v[1] / n, v[2] / n)


def _round6(v):
    return round(float(v), 6)


def _round_vec(v):
    return [_round6(c) for c in v]


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


# ---------------------------------------------------------------------------
# public helpers
# ---------------------------------------------------------------------------

def material_profile(material):
    """검증된 재질 프로필 사본. 모르는 재질은 ValueError."""
    if not isinstance(material, str) or material not in MATERIAL_PROFILES:
        raise ValueError(
            f"unknown material {material!r}; expected one of {tuple(MATERIAL_PROFILES)}")
    out = copy.deepcopy(MATERIAL_PROFILES[material])
    out["material"] = material
    return out


def genre_cap(genre):
    """검증된 장르 과장 상한 사본. 모르는 장르는 ValueError."""
    if not isinstance(genre, str) or genre not in DEFORMATION_GENRE_CAPS:
        raise ValueError(
            f"unknown genre {genre!r}; expected one of {tuple(DEFORMATION_GENRE_CAPS)}")
    out = copy.deepcopy(DEFORMATION_GENRE_CAPS[genre])
    out["genre"] = genre
    return out


def guide_table():
    """재질·장르 상한·중첩 단계 표 전체(JSON 안전 dict)."""
    return {
        "schema": SCHEMA,
        "reference_impact_speed_mps": REFERENCE_IMPACT_SPEED_MPS,
        "residual_fraction": RESIDUAL_FRACTION,
        "recovery_frame_range": list(RECOVERY_FRAME_RANGE),
        "overlap_frame_range": list(OVERLAP_FRAME_RANGE),
        "materials": copy.deepcopy(MATERIAL_PROFILES),
        "plastic_materials": list(PLASTIC_MATERIALS),
        "elastic_materials": list(ELASTIC_MATERIALS),
        "genre_caps": copy.deepcopy(DEFORMATION_GENRE_CAPS),
        "overlap_steps": [{"step": i + 1, "phase": p, "rule": r}
                          for i, (p, r) in enumerate(OVERLAP_STEPS)],
        "rules": {
            "no_clipping": "압축 깊이 < 패치 두께 (압축률 < 1, 상한 max_compression)",
            "no_instant_rigid_bounce": "탄성은 2~6프레임 내 복원, 소성은 잔류 함몰 유지",
            "volume_preservation": "b = 1/sqrt(1-c) - 1  ( (1+b)^2 * (1-c) = 1 )",
            "plastic_scar": "소성 재질은 cumulative_damage 영구 데칼(다음 컷까지 같은 표면·위치)",
        },
    }


def _tangent_basis(normal, tangent=None):
    """normal 에 직교하는 단위 tangent·bitangent (n, t, b) 오른손 기저."""
    n = _unit(_vec3(normal, "normal"), "normal")
    if tangent is None:
        ref = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
        t = _cross(n, ref)
    else:
        t0 = _vec3(tangent, "tangent")
        proj = _dot(t0, n)
        t = (t0[0] - n[0] * proj, t0[1] - n[1] * proj, t0[2] - n[2] * proj)
        if _norm(t) <= 1e-9:
            raise ValueError("tangent must not be parallel to normal")
    t = _unit(t, "tangent")
    b = _unit(_cross(n, t), "bitangent")
    return n, t, b


def compute_impact_overlap(
    material,
    *,
    normal,
    impact_speed,
    contact_point=(0.0, 0.0, 0.0),
    deformation_scale=1.0,
    genre="stylized",
    frames=None,
    contact_radius_m=0.25,
    patch_thickness_m=None,
    tangent=None,
    scar_size_m=None,
):
    """운동 중첩·충격 접지 지점 변형 시퀀스(접촉점 중심 1~3프레임).

    인자
    ----
    material : `MATERIAL_PROFILES` 키.
    normal : 접촉 표면의 바깥 법선(3벡터) — 압축은 `-normal` 방향.
    impact_speed : 충격 속도(m/s, ≥ 0).
    contact_point : 접촉점 월드 좌표(m).
    deformation_scale : 재질 기준 변형률 배율(≥ 0, 기본 1.0) — 장르 상한으로 클램프.
    genre : `realistic` | `stylized` | `cel`.
    frames : 1~3 (None 이면 3).
    contact_radius_m : 접촉 패치 반지름(m, > 0).
    patch_thickness_m : 변형 층 두께(m, 기본 = contact_radius_m).
    tangent : 접선 방향(선택 — 없으면 normal 에서 직교 기저 생성).
    scar_size_m : 영구 흉터 데칼 반변장(m, 선택).

    반환: `deformation_guide/1` dict.
    """
    prof = material_profile(material)
    cap = genre_cap(genre)

    n, t, b = _tangent_basis(normal, tangent)
    cp = _vec3(contact_point, "contact_point")

    impact_speed = _finite(impact_speed, "impact_speed")
    if impact_speed < 0:
        raise ValueError("impact_speed must be >= 0")
    deformation_scale = _finite(deformation_scale, "deformation_scale")
    if deformation_scale < 0:
        raise ValueError("deformation_scale must be >= 0")

    r = _finite(contact_radius_m, "contact_radius_m")
    if r <= 0:
        raise ValueError("contact_radius_m must be > 0")
    thickness = r if patch_thickness_m is None else _finite(patch_thickness_m, "patch_thickness_m")
    if thickness <= 0:
        raise ValueError("patch_thickness_m must be > 0")

    if frames is None:
        frames = MAX_OVERLAP_FRAMES
    if isinstance(frames, bool) or not isinstance(frames, int) \
            or not (OVERLAP_FRAME_RANGE[0] <= frames <= OVERLAP_FRAME_RANGE[1]):
        raise ValueError(
            f"frames must be an int in {OVERLAP_FRAME_RANGE}, got {frames!r}")

    if scar_size_m is not None:
        scar_size_m = _finite(scar_size_m, "scar_size_m")
        if scar_size_m <= 0:
            raise ValueError("scar_size_m must be > 0")

    # --- 1) 압축률 -----------------------------------------------------------
    speed_factor = _clamp(impact_speed / REFERENCE_IMPACT_SPEED_MPS, 0.0, MAX_SPEED_FACTOR)
    raw_strain = prof["base_strain"] * deformation_scale * speed_factor
    cap_strain = float(cap["max_compression"])
    strain = min(raw_strain, cap_strain, MAX_STRAIN_PHYSICAL)
    capped = raw_strain > cap_strain
    severity = _clamp(strain / cap_strain, 0.0, 1.0) if cap_strain > 0 else 0.0

    depth = strain * thickness                       # 압축 깊이(m)
    # 부피 보존 접선 팽창: (1+b)^2 (1-c) = 1
    bulge_ratio_raw = (1.0 / math.sqrt(1.0 - strain) - 1.0) if strain > 0 else 0.0
    bulge_ratio = min(bulge_ratio_raw, float(cap["max_bulge_ratio"]))
    bulge = bulge_ratio * r
    wave = depth * float(cap["max_wave_ratio"])

    compliant = prof["compliance"] == "plastic"
    residual = depth * RESIDUAL_FRACTION if compliant else 0.0

    # --- 2) 1~3프레임 시퀀스 ------------------------------------------------
    def _frame(i, phase, compression_m, bulge_m, wave_m, residual_m):
        cvec = _scale(n, -compression_m)
        bvecs = ([_round_vec(_scale(t, bulge_m)), _round_vec(_scale(b, bulge_m))]
                 if bulge_m > 0 else [])
        return {
            "frame": i,
            "phase": phase,
            "compression_m": _round6(compression_m),
            "compression_vector": _round_vec(cvec),
            "bulge_m": _round6(bulge_m),
            "bulge_vectors": bvecs,
            "wave_amplitude_m": _round6(wave_m),
            "residual_m": _round6(residual_m),
        }

    if frames == 1:
        seq = [_frame(0, "local_compression", depth, 0.0, 0.0, 0.0)]
    elif frames == 2:
        seq = [
            _frame(0, "local_compression", depth, 0.0, 0.0, 0.0),
            _frame(1, "tangential_bulge", residual, bulge, wave, residual),
        ]
    else:
        seq = [
            _frame(0, "local_compression", depth, 0.0, 0.0, 0.0),
            _frame(1, "tangential_bulge", depth * 0.8, bulge, 0.0, 0.0),
            _frame(2, "follow_through", residual, 0.0, wave, residual),
        ]

    # --- 3) 복원 · 잔류 ------------------------------------------------------
    lo, hi = prof["recovery_frames"]
    if compliant:
        recovery_frame = None
        recovers_by_frame = None
    else:
        actual = int(round(lo + (hi - lo) * severity))
        recovery_frame = max(actual, frames)
        recovers_by_frame = recovery_frame

    # --- 4) 부피 보존 검사 ---------------------------------------------------
    b_eff = bulge_ratio
    vol_before = math.pi * r * r * thickness
    vol_after = math.pi * (r * (1.0 + b_eff)) ** 2 * (thickness * (1.0 - strain))
    vol_err = abs(vol_after - vol_before) / vol_before if vol_before > 0 else 0.0

    # --- 5) 영구 흉터(cumulative_damage 데칼) --------------------------------
    emits_scar = bool(prof["emits_decal"] and compliant and depth > 0.0)
    scar = None
    if emits_scar:
        size = scar_size_m if scar_size_m is not None else r * (0.5 + 0.5 * severity)
        scar = {
            "mode": "cumulative_damage",
            "persistent": True,
            "label": prof["decal_label"],
            "pattern": prof["decal_pattern"],
            "surface_type": prof["surface_type"],
            "host_material": material,
            "position": _round_vec(cp),
            "normal": _round_vec(n),
            "size_m": _round6(size),
            "residual_depth_m": _round6(residual),
            "carry_to_next_shot": True,
        }

    no_clipping = strain < 1.0 and depth < thickness
    no_instant_bounce = (
        (compliant and residual > 0.0)
        or ((not compliant) and recovery_frame is not None and recovery_frame >= RECOVERY_FRAME_RANGE[0])
    )

    return {
        "schema": SCHEMA,
        "material": material,
        "material_label": prof["label"],
        "damage": prof["damage"],
        "compliance": prof["compliance"],
        "genre": genre,
        "genre_label": cap["label"],
        "volume_preserving_squash": bool(cap["volume_preserving_squash"]),
        "deformation_scale": round(deformation_scale, 6),
        "impact_speed_mps": round(impact_speed, 6),
        "speed_factor": round(speed_factor, 6),
        "raw_strain": round(raw_strain, 6),
        "effective_strain": round(strain, 6),
        "strain_cap": round(cap_strain, 6),
        "capped": capped,
        "contact_point": _round_vec(cp),
        "normal": _round_vec(n),
        "tangent": _round_vec(t),
        "bitangent": _round_vec(b),
        "contact_radius_m": round(r, 6),
        "patch_thickness_m": round(thickness, 6),
        "overlap_frame_count": len(seq),
        "overlap_frames": seq,
        "peak_compression_m": _round6(depth),
        "peak_bulge_m": _round6(bulge),
        "wave_amplitude_m": _round6(wave),
        "residual_compression_m": _round6(residual),
        "volume_before_m3": _round6(vol_before),
        "volume_after_m3": _round6(vol_after),
        "volume_preservation_error": float(f"{vol_err:.9g}"),
        "recovery_frames": [lo, hi],
        "recovery_frame": recovery_frame,
        "recovers_by_frame": recovers_by_frame,
        "emits_persistent_scar": emits_scar,
        "persistent_scar": scar,
        "no_clipping": bool(no_clipping),
        "no_instant_bounce": bool(no_instant_bounce),
        "steps": [f["phase"] for f in seq],
    }


def suggest_decal(result, host_id, *, shot_id=None, size_m=None, opacity=None):
    """`compute_impact_overlap` 결과 → `surface_decals.DecalSystem.add()` 옵션 dict.

    영구 흉터가 없으면(탄성 복원 · 충격 0) `None`. 반환 dict 는 물리 표면 바인딩
    (`host_id` + `surface_type`)과 `persistent=True`(cumulative_damage)를 갖는다.
    """
    if not isinstance(result, dict) or result.get("schema") != SCHEMA:
        raise ValueError("result must be a compute_impact_overlap() dict")
    scar = result.get("persistent_scar")
    if not scar:
        return None
    if not isinstance(host_id, str) or not host_id.strip():
        raise ValueError("host_id must be a non-empty string")
    size = scar["size_m"] if size_m is None else _finite(size_m, "size_m")
    if size <= 0:
        raise ValueError("size_m must be > 0")
    out = {
        "position": list(scar["position"]),
        "normal": list(scar["normal"]),
        "size": size,
        "pattern": scar["pattern"],
        "host_id": host_id,
        "surface_type": scar["surface_type"],
        "persistent": True,
        "label": f"deformation:{scar['host_material']}:{scar['label']}",
    }
    if shot_id is not None:
        out["shot_id"] = shot_id
    if opacity is not None:
        out["opacity"] = _clamp(_finite(opacity, "opacity"), 0.0, 1.0)
    return out
