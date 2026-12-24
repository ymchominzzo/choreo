#!/usr/bin/env python3
"""surface_decals — 3D 박스 투영 표면 데칼 (순수 표준 라이브러리, 의존성 0).

`LSP-Game-Studio/dream-engine` 의 `packages/engine/src/decals.ts` (MIT) 를
choreo 용도로 이식한 CPU 결정적 투영 데칼 원시 모듈이다. GPU·NumPy·Pillow 없이
동작하고, 시간은 호출자가 넘기는 `dt` 로만 흐른다(결정적).

원본과의 관계
-------------
* 원본: https://github.com/LSP-Game-Studio/dream-engine — `packages/engine/src/decals.ts`
  (commit `1b0c57417eb32482b5a5315c96ce360ece503f1e`, blob `c457758ff71f3c8a46149490a1037f016ebcaa32`)
* 원본의 "盒子把一个贴图从某个方向印到场景上" 방식(정규직교 기저 (normal, direction),
  depth 0.25–1.2m, grow/fade/wet/dry/hard/bump, 1024 링 버퍼)을 그대로 옮기고,
  choreo 의 #0 WORLD_LOCK 에 맞춰 **물리 표면 바인딩**을 필수로 만들었다.

핵심 원칙 — 떠 있는 벽지 데칼 금지 (strict physical surface binding)
-------------------------------------------------------------------
* 모든 데칼은 `host_id`(표면 호스트 id) + `surface_type`
  (`floor|wall|shutter|prop|slope`) 를 **반드시** 가진다. 없거나 잘못되면
  `UnboundDecalError`(ValueError 하위) 로 거부한다. `DecalSystem(allow_unbound=True)`
  면 예외 대신 `decal.unbound = True`, `system.unbound` 에 사유와 함께 **flag** 만
  남기고 렌더 버퍼(`build`)에는 절대 넣지 않는다.
* `DecalSystem(surfaces=[Surface(...), ...])` 로 실제 3D 표면을 등록하면,
  데칼 위치가 그 표면 평면에서 `surface_tolerance`(기본 0.05m) 밖이거나, 법선이
  표면 법선과 어긋나거나(dot < 0.5), 표면 경계(bounds) 밖이면 역시 거부한다.
  → 중간에 떠 있는 데칼, 벽에서 떨어진 데칼은 만들어지지 않는다.
* 캐릭터 제외 마스크 `exclude_characters=True`(기본): 지형/환경 데칼은 경사 돌·
  바닥·셔터에만 붙고 캐릭터에는 찍히지 않는다. 캐릭터 호스트(`character_ids` 또는
  `Surface.is_character=True`, 또는 옵션 `on_character=True`)에는 추가를 거부하고,
  화면 투영(`project_decal_world_to_screen`)에서는 넘겨준 캐릭터 스크린 영역과
  겹치는 데칼을 `character_excluded=True` 로 표시한다(다운스트림 렌더러/ControlNet
  마스크가 캐릭터 픽셀을 뺄 수 있게). `exclude_characters=False` 로 끌 수 있다.
* `persistent=True` (또는 `pinned=True`) — `cumulative_damage` 흉터용. 페이드/만료
  없이, 링 버퍼 용량에 포함되지 않으며, 새 데칼에 밀려나지 않는다(`clear()` 로만 제거).

공개 API
--------
* 상수: `SCHEMA`, `SURFACE_TYPES`, `DECAL_PATTERNS`, `DEPTH_RANGE` (0.25–1.2m),
  `DEFAULT_GROW` (0.45), `DEFAULT_GROW_FROM` (0.45), `DEFAULT_FADE_S` (2.0),
  `DEFAULT_HARD` (0.8), `DEFAULT_BUMP` (0.35), `DEFAULT_WET_DRY_RATIO` (0.25),
  `DEFAULT_CAPACITY` (1024), `INSTANCE_FLOATS` (28).
* `orthonormal_basis(normal, direction=None, rotation=0.0)` → (tangent, normal, bitangent).
* `Surface(host_id, surface_type, point, normal, bounds=None, is_character=False)`.
* `DecalOptions` (dataclass) — `position`, `size`, `depth`, `normal`, `rotation`,
  `direction`, `pattern`, `sprite`, `color`, `core`, `opacity`, `hard`, `wet`, `dry`,
  `dry_to`, `roughness`, `bump`, `grow`, `grow_from`, `life`, `fade_s`, `persistent`,
  `pinned`, `emissive`, `emissive_life`, `host_id`, `surface_type`,
  `exclude_characters`, `on_character`, `shot_id`, `label`.
* `Decal` — 기저 `axes` (tangent, normal, bitangent), `half=(w, depth, h)`,
  `age`, `fade_at`, `fade`, `opacity_mult`, `bound`, `unbound`, `unbound_reason`,
  `world_corners(age=None, apply_grow=True)`, `to_dict()/from_dict()`, `fade_out()`,
  `remove()`.
* `DecalSystem(capacity=1024, exclude_characters=True, surfaces=None, ...)` —
  `add(options)`, `update(dt)`, `build(planes=None)`, `project_to_screen(...)`,
  `to_state()/from_state(data)`, `clone()`, `clear()`, `register_surface()`.
  `build()` 는 원본 GPU 인스턴스 레이아웃(28 floats)과 메타데이터 목록을 함께 준다.
* `project_decal_world_to_screen(decal, *, lens_spec=None, camera=None,
  camera_convention="physical", exclude_characters=None, character_quads=None,
  age=None, apply_grow=True)` — **choreo 의 physical 카메라 규약**으로 데칼의 3D
  코너 4점(UV 순서 (0,0),(1,0),(1,1),(0,1))을 화면 px 로 투영한다. 카메라는 choreo
  `engine.project` 규약(+z 시선, y 위, `pos` [x,y,z])이고, 선택 키 `yaw_deg`(좌우
  팬) · `pitch_deg`(위아래) 를 주면 카메라를 회전시킨다. 데칼은 choreo 월드 미터로
  정의되므로 화면 좌표는 월드에 고정된다 — 카메라가 팬/무브해도 화면에 붙지 않고
  벽·바닥과 함께 움직인다. `camera_convention="legacy"` 는 README 의 `legacy` 관계
  (`px_legacy = 1920 − px_physical`)를 그대로 적용한다(기본 `"physical"`).
* `project_world_point_to_screen(point, *, lens_spec=None, camera=None,
  camera_convention="physical")` — 임의의 choreo 월드 점 하나 투영.
* `sphere_in_frustum(planes, x, y, z, r)` — 선택적 프러스텀 컬링(평면 6개).

MIT License (upstream attribution — required notice)
-----------------------------------------------------
  Portions of this file are ported from LSP-Game-Studio/dream-engine
  (packages/engine/src/decals.ts).
  https://github.com/LSP-Game-Studio/dream-engine

  Copyright (c) 2026 LSP Game Studio

  Permission is hereby granted, free of charge, to any person obtaining a copy
  of this software and associated documentation files (the "Software"), to deal
  in the Software without restriction, including without limitation the rights
  to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
  copies of the Software, and to permit persons to whom the Software is
  furnished to do so, subject to the following conditions:

  The above copyright notice and this permission notice shall be included in all
  copies or substantial portions of the Software.

  THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
  IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
  FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
  AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
  LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
  OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
  SOFTWARE.
"""

from __future__ import annotations

import copy
import math
import os
import sys

try:  # choreo 코어(순수 stdlib) — 같은 디렉터리 모듈
    import engine  # type: ignore
except ImportError:  # pragma: no cover
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import engine  # type: ignore

__all__ = [
    "SCHEMA", "QUAD_SCHEMA", "SURFACE_TYPES", "DECAL_PATTERNS", "PATTERN_INDEX",
    "DEPTH_RANGE", "DEFAULT_GROW", "DEFAULT_GROW_FROM", "DEFAULT_FADE_S",
    "DEFAULT_HARD", "DEFAULT_BUMP", "DEFAULT_WET_DRY_RATIO", "DEFAULT_CAPACITY",
    "INSTANCE_FLOATS", "CAMERA_CONVENTIONS", "DEFAULT_CAMERA_CONVENTION",
    "UnboundDecalError", "UnboundDecalFlag", "orthonormal_basis", "Surface",
    "DecalOptions", "Decal", "DecalSystem", "sphere_in_frustum",
    "project_world_point_to_screen", "project_decal_world_to_screen",
    "project_decals_to_screen", "quad_uv_corners", "decal_quad_world",
]

SCHEMA = "choreo-surface-decals/1"
QUAD_SCHEMA = "choreo-decal-screen-quad/1"
SURFACE_TYPES = ("floor", "wall", "shutter", "prop", "slope")
DECAL_PATTERNS = ("splat", "scorch", "crack", "frost")
PATTERN_INDEX = {"splat": -1, "scorch": -2, "crack": -3, "frost": -4}
# projection box half-depth (m) — clamped for every decal (dream-engine decals.ts)
DEPTH_RANGE = (0.25, 1.2)
DEFAULT_GROW = 0.45
DEFAULT_GROW_FROM = 0.45
DEFAULT_FADE_S = 2.0
DEFAULT_HARD = 0.8
DEFAULT_BUMP = 0.35
DEFAULT_WET_DRY_RATIO = 0.25
DEFAULT_CAPACITY = 1024
RING_FADE_HEADROOM = 0.9375  # 1 - 1/16: oldest start fading before eviction
INSTANCE_FLOATS = 28           # decals.ts DECAL_INSTANCE_FLOATS layout
CAMERA_CONVENTIONS = ("legacy", "physical")
DEFAULT_CAMERA_CONVENTION = "physical"
_UV_CORNERS = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))


# ---------------------------------------------------------------------------
# small math helpers
# ---------------------------------------------------------------------------


def _finite(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    return value


def _vec3(value, name="vec"):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{name} must be [x, y, z]")
    return tuple(_finite(v, name) for v in value)


def _v_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _v_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _v_scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _v_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _v_len(a):
    return math.sqrt(_v_dot(a, a))


def _v_norm(a, fallback=None):
    length = _v_len(a)
    if length < 1e-12:
        if fallback is not None:
            return fallback
        raise ValueError("zero-length vector")
    return (a[0] / length, a[1] / length, a[2] / length)


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def orthonormal_basis(normal=(0.0, 1.0, 0.0), direction=None, rotation=0.0):
    """(정규화된 normal, direction) → 데칼 박스의 정규직교 기저 (tangent, normal, bitangent).

    원본 `decals.ts` `Decal` 생성자 그대로:
    * normal 을 정규화한다.
    * direction 이 주어지고 normal 과 평행하지 않으면 그걸 normal 평면에 투영해
      tangent 로 쓴다(rotation 무시). 0 이면 world +x (normal 이 ±x 에 가까우면 +z)를
      normal 평면에 투영하고 rotation(라디안)만큼 tangent·bitangent 를 회전한다.
    * bitangent = tangent × normal. normal +y, tangent +x 면 bitangent = +z.
    반환: (tangent, normal, bitangent), 각각 단위 3-튜플. 직교·오른손 확인 가능.
    """
    n = _v3_unit_or_raise(normal, "normal")
    nx, ny, nz = n
    d = None
    if direction is not None:
        cand = _vec3(direction, "direction")
        cross = (ny * cand[2] - nz * cand[1], nz * cand[0] - nx * cand[2],
                 nx * cand[1] - ny * cand[0])
        if math.sqrt(cross[0] ** 2 + cross[1] ** 2 + cross[2] ** 2) >= 1e-5:
            d = cand
    rotation = _finite(rotation, "rotation")
    s = d if d is not None else ((0.0, 0.0, 1.0) if abs(nx) > 0.9 else (1.0, 0.0, 0.0))
    k = s[0] * nx + s[1] * ny + s[2] * nz
    tx, ty, tz = s[0] - nx * k, s[1] - ny * k, s[2] - nz * k
    tl = math.sqrt(tx * tx + ty * ty + tz * tz) or 1.0
    tx, ty, tz = tx / tl, ty / tl, tz / tl
    # bitangent = tangent × normal  (朝上的面上, 横轴 +x → 纵轴 +z)
    bx = ty * nz - tz * ny
    by = tz * nx - tx * nz
    bz = tx * ny - ty * nx
    r = 0.0 if d is not None else rotation
    if r != 0.0:
        c, q = math.cos(r), math.sin(r)
        ux = tx * c + bx * q
        uy = ty * c + by * q
        uz = tz * c + bz * q
        bx, by, bz = bx * c - tx * q, by * c - ty * q, bz * c - tz * q
        tx, ty, tz = ux, uy, uz
    return (tx, ty, tz), (nx, ny, nz), (bx, by, bz)


def _v3_unit_or_raise(value, name):
    v = _vec3(value, name)
    length = _v_len(v)
    if length < 1e-12:
        raise ValueError(f"{name} must be non-zero")
    return (v[0] / length, v[1] / length, v[2] / length)


def _ease_out(t):
    """원본 easeOut: 1 − (1 − t)³ (洇开 곡선)."""
    t = _clamp(t, 0.0, 1.0)
    return 1.0 - (1.0 - t) ** 3


# ---------------------------------------------------------------------------
# exceptions
# ---------------------------------------------------------------------------


class UnboundDecalError(ValueError):
    """물리 3D 표면 바인딩이 없거나 표면과 맞지 않는 데칼 거부(떠 있는 데칼 금지)."""

    def __init__(self, reason, detail=None):
        self.reason = reason
        self.detail = detail or {}
        message = f"unbound decal rejected: {reason}"
        if detail:
            message += f" ({detail})"
        super().__init__(message)


class UnboundDecalFlag(UserWarning):
    """`allow_unbound=True` 일 때 거부 사유를 예외 대신 플래그로 남길 때의 경고 타입."""


# ---------------------------------------------------------------------------
# Surface — 물리 3D 표면 (평면 + 선택 경계)
# ---------------------------------------------------------------------------


class Surface:
    """데칼/파편이 붙을 실제 3D 표면(평면 + 선택 축 경계).

    * `point`: 표면 위의 한 점(m, choreo 월드).
    * `normal`: 바깥(자유 공간)을 향하는 단위 법선. 예: 바닥 (0,1,0), 셔터 벽 (0,0,-1).
    * `bounds`: 선택. `{"x": (min,max), "y": (...), "z": (...)}` — 준 축만 제한.
    * `is_character`: True 면 캐릭터 표면 — `exclude_characters=True` 인 데칼은 거부.
    """

    __slots__ = ("host_id", "surface_type", "point", "normal", "bounds",
                 "is_character", "label")

    def __init__(self, host_id, surface_type, point, normal, bounds=None,
                 is_character=False, label=None):
        if not isinstance(host_id, str) or not host_id.strip():
            raise ValueError("Surface host_id must be a non-empty string")
        if surface_type not in SURFACE_TYPES:
            raise ValueError(
                f"Surface surface_type must be one of {SURFACE_TYPES}, "
                f"got {surface_type!r}")
        self.host_id = host_id.strip()
        self.surface_type = surface_type
        self.point = _vec3(point, "Surface point")
        self.normal = _v3_unit_or_raise(normal, "Surface normal")
        clean = None
        if bounds is not None:
            if not isinstance(bounds, dict):
                raise ValueError("Surface bounds must be a dict of axis -> (min, max)")
            clean = {}
            for axis in ("x", "y", "z"):
                if axis in bounds and bounds[axis] is not None:
                    pair = bounds[axis]
                    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                        raise ValueError(f"Surface bounds[{axis}] must be (min, max)")
                    lo = _finite(pair[0], f"bounds[{axis}][0]")
                    hi = _finite(pair[1], f"bounds[{axis}][1]")
                    if lo > hi:
                        raise ValueError(f"Surface bounds[{axis}] min > max")
                    clean[axis] = (lo, hi)
        self.bounds = clean
        self.is_character = bool(is_character)
        self.label = label

    # -- geometry ----------------------------------------------------------
    def signed_distance(self, p):
        return _v_dot(_v_sub(tuple(p), self.point), self.normal)

    def project_point(self, p):
        """점을 표면 평면 위로 내린다."""
        p = tuple(p)
        d = self.signed_distance(p)
        return _v_sub(p, _v_scale(self.normal, d))

    def in_bounds(self, p, tol=1e-6):
        if not self.bounds:
            return True
        for i, axis in enumerate(("x", "y", "z")):
            if axis in self.bounds:
                lo, hi = self.bounds[axis]
                if p[i] < lo - tol or p[i] > hi + tol:
                    return False
        return True

    def tangent_frame(self):
        t, n, b = orthonormal_basis(self.normal, None, 0.0)
        return t, b

    def to_dict(self):
        return {
            "host_id": self.host_id,
            "surface_type": self.surface_type,
            "point": list(self.point),
            "normal": list(self.normal),
            "bounds": {k: list(v) for k, v in self.bounds.items()} if self.bounds else None,
            "is_character": self.is_character,
            "label": self.label,
        }

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, Surface):
            return data
        if not isinstance(data, dict):
            raise ValueError("Surface must be a dict")
        return cls(
            host_id=data.get("host_id", ""),
            surface_type=data.get("surface_type"),
            point=data.get("point"),
            normal=data.get("normal", (0.0, 1.0, 0.0)),
            bounds=data.get("bounds"),
            is_character=bool(data.get("is_character", False)),
            label=data.get("label"),
        )

    def __repr__(self):  # pragma: no cover - debug only
        return (f"Surface({self.host_id!r}, {self.surface_type!r}, "
                f"point={self.point}, normal={self.normal})")


# ---------------------------------------------------------------------------
# DecalOptions
# ---------------------------------------------------------------------------


class DecalOptions:
    """한 데칼의 선언 값(원본 `DecalOptions` 의 Python 판 + 물리 표면 바인딩).

    `size` 는 **반지름(반변장, m)** 이다 — 원본과 같이 한 수면 정사각, [가로, 세로]면
    각각 반변장. `depth` 는 투영 방향 반깊이이며 **항상 0.25–1.2m 로 클램프**된다
    (명시하지 않으면 clamp(max(w,h) × 0.6, 0.25, 1.2)).
    """

    __slots__ = (
        "position", "size", "depth", "normal", "rotation", "direction",
        "pattern", "sprite", "color", "core", "opacity", "hard", "wet",
        "dry", "dry_to", "roughness", "bump", "grow", "grow_from", "life",
        "fade_s", "persistent", "pinned", "emissive", "emissive_life",
        "host_id", "surface_type", "exclude_characters", "on_character",
        "shot_id", "label",
    )

    def __init__(
        self, position, size, *,
        depth=None, normal=(0.0, 1.0, 0.0), rotation=0.0, direction=None,
        pattern="splat", sprite=None, color=(0.075, 0.003, 0.002), core=None,
        opacity=1.0, hard=DEFAULT_HARD, wet=0.0, dry=None, dry_to=None,
        roughness=0.85, bump=DEFAULT_BUMP, grow=DEFAULT_GROW,
        grow_from=DEFAULT_GROW_FROM, life=None, fade_s=DEFAULT_FADE_S,
        persistent=False, pinned=None, emissive=None, emissive_life=None,
        host_id=None, surface_type=None, exclude_characters=None,
        on_character=False, shot_id=None, label=None,
    ):
        self.position = _vec3(position, "position")
        if isinstance(size, (int, float)) and not isinstance(size, bool):
            half_w = _finite(size, "size")
            half_h = half_w
        elif isinstance(size, (list, tuple)) and len(size) == 2:
            half_w = _finite(size[0], "size[0]")
            half_h = _finite(size[1], "size[1]")
        else:
            raise ValueError("size must be a number or [w, h] (half extents, m)")
        # 원본: Math.max(0.01, typeof o.size === 'number' ? o.size : o.size[0])
        half_w = max(0.01, half_w)
        half_h = max(0.01, half_h)
        self.size = (half_w, half_h)

        # depth: 항상 0.25–1.2m 로 클램프 (원본은 명시값을 그대로 썼지만 brief 규격)
        if depth is None:
            raw_depth = max(half_w, half_h) * 0.6
        else:
            raw_depth = _finite(depth, "depth")
        if raw_depth < DEPTH_RANGE[0] or raw_depth > DEPTH_RANGE[1]:
            raw_depth = _clamp(raw_depth, DEPTH_RANGE[0], DEPTH_RANGE[1])
        self.depth = raw_depth

        self.normal = _v3_unit_or_raise(normal, "normal")
        self.rotation = _finite(rotation, "rotation")
        self.direction = None if direction is None else _vec3(direction, "direction")
        if pattern not in DECAL_PATTERNS:
            raise ValueError(
                f"pattern must be one of {DECAL_PATTERNS}, got {pattern!r}")
        self.pattern = pattern
        self.sprite = None if sprite is None else int(sprite)
        self.color = _vec3(color, "color")
        self.core = None if core is None else _vec3(core, "core")
        self.opacity = _finite(opacity, "opacity")
        if self.opacity < 0.0:
            raise ValueError("opacity must be >= 0")
        self.hard = _clamp(_finite(hard, "hard"), 0.0, 1.0)
        self.wet = _clamp(_finite(wet, "wet"), 0.0, 1.0)
        self.dry = None if dry is None else max(0.0, _finite(dry, "dry"))
        self.dry_to = None if dry_to is None else _clamp(
            _finite(dry_to, "dry_to"), 0.0, 1.0)
        self.roughness = _clamp(_finite(roughness, "roughness"), 0.0, 1.0)
        self.bump = _finite(bump, "bump")
        self.grow = max(0.0, _finite(grow, "grow"))
        self.grow_from = _clamp(_finite(grow_from, "grow_from"), 0.0, 1.0)
        self.life = None if life is None else max(0.0, _finite(life, "life"))
        self.fade_s = max(0.0, _finite(fade_s, "fade_s"))
        if pinned is None:
            pinned = bool(persistent)
        self.persistent = bool(persistent or pinned)
        self.pinned = self.persistent
        self.emissive = None if emissive is None else _vec3(emissive, "emissive")
        self.emissive_life = (None if emissive_life is None
                              else max(0.0, _finite(emissive_life, "emissive_life")))
        self.host_id = host_id.strip() if isinstance(host_id, str) else host_id
        self.surface_type = surface_type
        self.exclude_characters = (None if exclude_characters is None
                                   else bool(exclude_characters))
        self.on_character = bool(on_character)
        self.shot_id = None if shot_id is None else str(shot_id)
        self.label = None if label is None else str(label)

    # -- serialization -----------------------------------------------------
    def to_dict(self):
        def _l(v):
            return None if v is None else list(v)
        return {
            "position": list(self.position),
            "size": list(self.size),
            "depth": self.depth,
            "normal": list(self.normal),
            "rotation": self.rotation,
            "direction": _l(self.direction),
            "pattern": self.pattern,
            "sprite": self.sprite,
            "color": list(self.color),
            "core": _l(self.core),
            "opacity": self.opacity,
            "hard": self.hard,
            "wet": self.wet,
            "dry": self.dry,
            "dry_to": self.dry_to,
            "roughness": self.roughness,
            "bump": self.bump,
            "grow": self.grow,
            "grow_from": self.grow_from,
            "life": self.life,
            "fade_s": self.fade_s,
            "persistent": self.persistent,
            "pinned": self.pinned,
            "emissive": _l(self.emissive),
            "emissive_life": self.emissive_life,
            "host_id": self.host_id,
            "surface_type": self.surface_type,
            "exclude_characters": self.exclude_characters,
            "on_character": self.on_character,
            "shot_id": self.shot_id,
            "label": self.label,
        }

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, DecalOptions):
            return data
        if not isinstance(data, dict):
            raise ValueError("DecalOptions must be a dict")
        d = dict(data)
        if "fade" in d and "fade_s" not in d:
            d["fade_s"] = d.pop("fade")
        if "size" not in d and "half" in d:
            d["size"] = d["half"]
        unknown = set(d) - set(cls.__slots__)
        if unknown:
            raise ValueError(f"unknown DecalOptions field(s): {sorted(unknown)}")
        return cls(**d)

    def __repr__(self):  # pragma: no cover - debug only
        return (f"DecalOptions(host_id={self.host_id!r}, "
                f"surface_type={self.surface_type!r}, "
                f"position={self.position}, size={self.size})")


# ---------------------------------------------------------------------------
# Decal
# ---------------------------------------------------------------------------


class Decal:
    """데칼 인스턴스(원본 `Decal` 의 Python 판)."""

    __slots__ = (
        "o", "half", "axes", "radius", "age", "fade", "fade_at",
        "opacity_mult", "removed", "bound", "unbound", "unbound_reason",
        "decal_id", "exclude_characters", "persistent", "surface_normal",
        "evicted",
    )

    def __init__(self, options: DecalOptions, *,
                 depth_override=None, exclude_characters=False,
                 decal_id=None, prevalidated_half=None):
        self.o = options
        if prevalidated_half is not None:
            self.half = tuple(float(v) for v in prevalidated_half)
        else:
            self.half = (options.size[0], float(options.depth), options.size[1])
        self.axes = orthonormal_basis(options.normal, options.direction,
                                      options.rotation)
        self.radius = math.hypot(*self.half)
        self.age = 0.0
        self.fade = max(0.0, options.fade_s)
        self.fade_at = (options.life if options.life is not None and options.life > 0
                        else math.inf)
        self.opacity_mult = 1.0
        self.removed = False
        self.bound = True
        self.unbound = False
        self.unbound_reason = None
        self.decal_id = decal_id
        self.exclude_characters = bool(exclude_characters)
        self.persistent = bool(options.persistent or options.pinned)
        self.surface_normal = self.axes[1]
        self.evicted = False

    # -- basis accessors ---------------------------------------------------
    @property
    def tangent(self):
        return self.axes[0]

    @property
    def normal(self):
        return self.axes[1]

    @property
    def bitangent(self):
        return self.axes[2]

    @property
    def position(self):
        return self.o.position

    @property
    def host_id(self):
        return self.o.host_id

    @property
    def surface_type(self):
        return self.o.surface_type

    # -- lifetime ----------------------------------------------------------
    def fade_out(self, seconds=0.5):
        """지금부터 `seconds` 초에 걸쳐 사라진다."""
        if self.age < self.fade_at:
            self.fade_at = self.age
        self.fade = max(float(seconds), 1e-3)

    def remove(self):
        self.removed = True

    def is_alive(self):
        if self.removed or self.evicted:
            return False
        return self.age < self.fade_at + self.fade

    # -- time-dependent values (원본 build() 계산 그대로) --------------------
    def grow_scale(self, age=None):
        age = self.age if age is None else float(age)
        if self.o.grow is not None and self.o.grow > 0:
            g = _ease_out(min(1.0, age / self.o.grow)) if age > 0 else 0.0
        else:
            g = 1.0
        return self.o.grow_from + (1.0 - self.o.grow_from) * g

    def grow_threshold(self, age=None):
        age = self.age if age is None else float(age)
        if self.o.grow is not None and self.o.grow > 0:
            g = _ease_out(min(1.0, age / self.o.grow)) if age > 0 else 0.0
            return (1.0 - g) * 0.85
        return 0.0

    def current_opacity(self, age=None, system_opacity=1.0):
        age = self.age if age is None else float(age)
        fade = 1.0
        if age > self.fade_at:
            fade = max(0.0, 1.0 - (age - self.fade_at) / max(self.fade, 1e-3))
        return self.o.opacity * self.opacity_mult * system_opacity * fade

    def current_wet(self, age=None):
        age = self.age if age is None else float(age)
        wet = self.o.wet
        dryness = 0.0
        if self.o.dry is not None and self.o.dry > 0:
            dryness = min(1.0, age / self.o.dry)
        dry_to = self.o.dry_to if self.o.dry_to is not None else wet * DEFAULT_WET_DRY_RATIO
        return wet + (dry_to - wet) * dryness

    def current_heat(self, age=None):
        age = self.age if age is None else float(age)
        if self.o.emissive is None:
            return 0.0
        if self.o.emissive_life is not None and self.o.emissive_life > 0:
            return max(0.0, 1.0 - age / self.o.emissive_life) ** 2
        return 1.0

    def sprite_index(self):
        if self.o.sprite is not None and self.o.sprite >= 0:
            return self.o.sprite
        return PATTERN_INDEX[self.o.pattern]

    # -- geometry ----------------------------------------------------------
    def world_corners(self, age=None, apply_grow=True):
        """표면 평면 위 데칼 사각형의 4월드 코너 — UV 순서 (0,0),(1,0),(1,1),(0,1).

        corner(u,v) = position + tangent*(u*2−1)*half_w*scale
                              + bitangent*(v*2−1)*half_h*scale
        `apply_grow=True` 면 현재 나이의 grow 배율을 반영한다.
        """
        age = self.age if age is None else float(age)
        scale = self.grow_scale(age) if apply_grow else 1.0
        t, n, b = self.axes
        cx, cy, cz = self.position
        hw = self.half[0] * scale
        hh = self.half[2] * scale
        out = []
        for u, v in _UV_CORNERS:
            su = (u * 2.0 - 1.0) * hw
            sv = (v * 2.0 - 1.0) * hh
            out.append((cx + t[0] * su + b[0] * sv,
                        cy + t[1] * su + b[1] * sv,
                        cz + t[2] * su + b[2] * sv))
        return out

    def world_box_corners(self, age=None, apply_grow=True):
        """투영 박스 8코너(깊이 ±depth) — 렌더러 디버그/검증용."""
        age = self.age if age is None else float(age)
        scale = self.grow_scale(age) if apply_grow else 1.0
        t, n, b = self.axes
        cx, cy, cz = self.position
        hw = self.half[0] * scale
        hh = self.half[2] * scale
        hd = self.half[1]
        out = []
        for dn in (-hd, hd):
            for u, v in _UV_CORNERS:
                su = (u * 2.0 - 1.0) * hw
                sv = (v * 2.0 - 1.0) * hh
                out.append((cx + t[0] * su + n[0] * dn + b[0] * sv,
                            cy + t[1] * su + n[1] * dn + b[1] * sv,
                            cz + t[2] * su + n[2] * dn + b[2] * sv))
        return out

    # -- serialization -----------------------------------------------------
    def to_dict(self):
        return {
            "options": self.o.to_dict(),
            "half": list(self.half),
            "axes": [list(a) for a in self.axes],
            "radius": self.radius,
            "age": self.age,
            "fade": self.fade,
            "fade_at": None if math.isinf(self.fade_at) else self.fade_at,
            "opacity_mult": self.opacity_mult,
            "removed": self.removed,
            "bound": self.bound,
            "unbound": self.unbound,
            "unbound_reason": self.unbound_reason,
            "decal_id": self.decal_id,
            "exclude_characters": self.exclude_characters,
            "persistent": self.persistent,
            "surface_normal": list(self.surface_normal),
            "evicted": self.evicted,
        }

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, Decal):
            return data
        if not isinstance(data, dict):
            raise ValueError("Decal state must be a dict")
        o = DecalOptions.from_dict(data.get("options", {}))
        d = cls(o, depth_override=None,
                exclude_characters=bool(data.get("exclude_characters", False)),
                decal_id=data.get("decal_id"),
                prevalidated_half=data.get("half"))
        if "axes" in data and data["axes"]:
            try:
                axes = tuple(tuple(float(x) for x in a) for a in data["axes"])
                if len(axes) == 3 and all(len(a) == 3 for a in axes):
                    d.axes = axes
            except (TypeError, ValueError):
                pass
        d.age = float(data.get("age", 0.0))
        d.fade = float(data.get("fade", max(0.0, o.fade_s)))
        fa = data.get("fade_at")
        d.fade_at = math.inf if fa is None else float(fa)
        d.opacity_mult = float(data.get("opacity_mult", 1.0))
        d.removed = bool(data.get("removed", False))
        d.bound = bool(data.get("bound", True))
        d.unbound = bool(data.get("unbound", False))
        d.unbound_reason = data.get("unbound_reason")
        d.persistent = bool(data.get("persistent", o.persistent))
        sn = data.get("surface_normal")
        if isinstance(sn, (list, tuple)) and len(sn) == 3:
            d.surface_normal = tuple(float(x) for x in sn)
        d.evicted = bool(data.get("evicted", False))
        return d

    def __repr__(self):  # pragma: no cover - debug only
        return (f"Decal(id={self.decal_id}, host={self.host_id!r}, "
                f"surface={self.surface_type!r}, pos={self.position})")


# ---------------------------------------------------------------------------
# DecalSystem
# ---------------------------------------------------------------------------


class DecalSystem:
    """CPU 데칼簿記 — 링 버퍼(cap 기본 1024)·grow/fade/wet/dry·표면 바인딩.

    원본 `decals.ts` `DecalSystem` 의 add/update/build 를 옮기고, choreo 의 물리
    표면 바인딩(host_id + surface_type)과 캐릭터 제외 마스크를 추가했다.
    """

    def __init__(self, capacity=DEFAULT_CAPACITY, exclude_characters=True,
                 surfaces=None, surface_tolerance=0.05, allow_unbound=False,
                 character_ids=None, name=None):
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
            raise ValueError("capacity must be an integer >= 1")
        self.capacity = capacity
        self.opacity = 1.0
        self.exclude_characters = bool(exclude_characters)
        self.surface_tolerance = _finite(surface_tolerance, "surface_tolerance")
        if self.surface_tolerance < 0:
            raise ValueError("surface_tolerance must be >= 0")
        self.allow_unbound = bool(allow_unbound)
        self.character_ids = set(str(c) for c in (character_ids or ()))
        self.name = name
        self._surfaces = {}
        self.live = []        # type: list[Decal]
        self.pinned = []      # type: list[Decal]  (persistent cumulative_damage scars)
        self.unbound = []     # type: list[dict]   (allow_unbound flag log)
        self.rejected_count = 0
        self.evicted_count = 0
        self.evicted_ids = []  # type: list[int]
        self._next_id = 1
        if surfaces is not None:
            self.register_surfaces(surfaces)

    # -- surfaces ----------------------------------------------------------
    def register_surface(self, surface):
        if isinstance(surface, dict):
            surface = Surface.from_dict(surface)
        if not isinstance(surface, Surface):
            raise ValueError("surface must be a Surface or dict")
        self._surfaces[surface.host_id] = surface
        return surface

    def register_surfaces(self, surfaces):
        if isinstance(surfaces, dict):
            surfaces = list(surfaces.values())
        for s in surfaces:
            self.register_surface(s)
        return self

    @property
    def surfaces(self):
        return dict(self._surfaces)

    def get_surface(self, host_id):
        return self._surfaces.get(host_id)

    @property
    def count(self):
        return len(self.live) + len(self.pinned)

    @property
    def unbound_count(self):
        return len(self.unbound)

    def __len__(self):
        return self.count

    # -- validation --------------------------------------------------------
    def _validate_binding(self, o: DecalOptions, effective_exclude: bool):
        """반환: (ok, reason, detail, surface)."""
        host = o.host_id
        if not isinstance(host, str) or not host.strip():
            return False, "missing_host_id", {"host_id": o.host_id}, None
        if o.surface_type not in SURFACE_TYPES:
            return False, "invalid_surface_type", {"surface_type": o.surface_type}, None
        surface = self._surfaces.get(host)
        # 캐릭터 제외 마스크: 캐릭터에 데칼을 찍지 않는다
        if effective_exclude:
            if o.on_character:
                return False, "character_surface", {"host_id": host}, surface
            if host in self.character_ids:
                return False, "character_surface", {"host_id": host}, surface
            if surface is not None and surface.is_character:
                return False, "character_surface", {"host_id": host}, surface
        if surface is not None:
            if surface.surface_type != o.surface_type:
                return False, "surface_type_mismatch", {
                    "host_id": host, "declared": o.surface_type,
                    "registered": surface.surface_type}, surface
            dist = abs(surface.signed_distance(o.position))
            if dist > self.surface_tolerance:
                return False, "off_surface", {
                    "host_id": host, "distance_m": round(dist, 6),
                    "tolerance_m": self.surface_tolerance,
                    "position": list(o.position),
                    "plane_point": list(surface.point),
                    "plane_normal": list(surface.normal)}, surface
            proj = surface.project_point(o.position)
            if not surface.in_bounds(proj, tol=1e-6):
                return False, "out_of_bounds", {
                    "host_id": host, "position": list(o.position)}, surface
            if _v_dot(o.normal, surface.normal) < 0.5:
                return False, "normal_mismatch", {
                    "host_id": host, "decal_normal": list(o.normal),
                    "surface_normal": list(surface.normal)}, surface
        elif self._surfaces:
            # 표면 레지스트리를 쓰는 시스템이면 등록 안 된 호스트는 거부한다
            return False, "unknown_host", {"host_id": host}, None
        return True, None, None, surface

    def _reject(self, o, reason, detail):
        self.rejected_count += 1
        if self.allow_unbound:
            self.unbound.append({
                "reason": reason, "detail": copy.deepcopy(detail or {}),
                "options": o.to_dict(),
            })
            try:
                d = Decal(o, exclude_characters=self.exclude_characters
                          if o.exclude_characters is None else o.exclude_characters,
                          decal_id=0)
            except ValueError:
                d = None
            if d is not None:
                d.bound = False
                d.unbound = True
                d.unbound_reason = reason
            return d
        raise UnboundDecalError(reason, detail)

    # -- add / clear / update ---------------------------------------------
    def add(self, options):
        """데칼 추가. 물리 표면 바인딩이 없으면 `UnboundDecalError`."""
        if isinstance(options, DecalOptions):
            o = options
        elif isinstance(options, dict):
            o = DecalOptions.from_dict(options)
        else:
            raise ValueError("options must be DecalOptions or dict")

        effective_exclude = (self.exclude_characters
                             if o.exclude_characters is None
                             else bool(o.exclude_characters))
        ok, reason, detail, surface = self._validate_binding(o, effective_exclude)
        if not ok:
            return self._reject(o, reason, detail)

        # raw depth: 옵션 생성 시 이미 0.25–1.2m 로 클램프돼 있다
        d = Decal(o, exclude_characters=effective_exclude,
                  decal_id=self._next_id)
        self._next_id += 1
        if surface is not None:
            d.surface_normal = surface.normal
        if o.persistent or o.pinned:
            d.persistent = True
            self.pinned.append(d)
            return d

        live = self.live
        # 원본: 용량의 15/16 를 넘기면 가장 오래된 것부터 미리 페이드 아웃(0.6s)
        over = len(live) - int(math.floor(self.capacity * RING_FADE_HEADROOM))
        for i in range(0, min(over + 1, len(live))):
            old = live[i]
            if old.age < old.fade_at:
                old.fade_out(0.6)
        # 링 버퍼: 용량을 넘으면 가장 오래된 것을 바로 밀어낸다
        while len(live) >= max(1, self.capacity):
            old = live.pop(0)
            old.evicted = True
            self.evicted_count += 1
            self.evicted_ids.append(old.decal_id)
            if len(self.evicted_ids) > 64:
                del self.evicted_ids[:len(self.evicted_ids) - 64]
        live.append(d)
        return d

    def clear(self):
        self.live.clear()
        self.pinned.clear()
        self.unbound.clear()

    def update(self, dt):
        """시간 진행(초). 만료·제거된 데칼을 걷어낸다."""
        dt = _finite(dt, "dt")
        if dt <= 0:
            return
        self._step(self.live, dt)
        self._step(self.pinned, dt)

    @staticmethod
    def _step(entries, dt):
        w = 0
        for i in range(len(entries)):
            d = entries[i]
            d.age += dt
            if d.removed or d.age >= d.fade_at + d.fade:
                continue
            entries[w] = d
            w += 1
        del entries[w:]

    # -- build (GPU instance layout parity) --------------------------------
    def build(self, planes=None):
        """보이는 데칼을 원본 인스턴스 버퍼(28 floats/instance)로 패킹한다.

        `planes`: 선택. 6평면 `(a,b,c,d)` 목록 — `a·x+b·y+c·z+d >= −r` 이면 안쪽.
        반환: {"data": [float...], "count": n, "instances": [dict...]}
        """
        live = ([*self.pinned, *self.live] if self.pinned else self.live)
        if self.opacity <= 0:
            return {"data": [], "count": 0, "instances": []}
        out = []
        instances = []
        n = 0
        for d in live:
            if d.removed or d.unbound:
                continue
            o = d.o
            p = o.position
            if planes is not None and not sphere_in_frustum(
                    planes, p[0], p[1], p[2], d.radius):
                continue
            age = d.age
            opacity = d.current_opacity(age, self.opacity)
            if opacity <= 0:
                continue
            scale = d.grow_scale(age)
            sprite = d.sprite_index()
            wet = d.current_wet(age)
            heat = d.current_heat(age)
            core = o.core if o.core is not None else o.color
            e = o.emissive
            thr = d.grow_threshold(age)
            t, nn, b = d.axes
            base = len(out)
            out.extend([
                p[0], p[1], p[2], d.half[1],
                t[0], t[1], t[2], d.half[0] * scale,
                b[0], b[1], b[2], d.half[2] * scale,
                o.color[0], o.color[1], o.color[2], opacity,
                core[0], core[1], core[2], wet,
                float(sprite), thr, o.bump, o.roughness,
                e[0] * heat if e else 0.0,
                e[1] * heat if e else 0.0,
                e[2] * heat if e else 0.0,
                o.hard,
            ])
            instances.append({
                "decal_id": d.decal_id,
                "host_id": o.host_id,
                "surface_type": o.surface_type,
                "position": list(p),
                "axes": [list(t), list(nn), list(b)],
                "half": list(d.half),
                "scale": scale,
                "opacity": opacity,
                "wet": wet,
                "sprite": sprite,
                "grow_threshold": thr,
                "bump": o.bump,
                "roughness": o.roughness,
                "emissive": [e[0] * heat, e[1] * heat, e[2] * heat] if e else [0.0, 0.0, 0.0],
                "hard": o.hard,
                "color": list(o.color),
                "core": list(core),
                "pattern": o.pattern,
                "persistent": d.persistent,
                "exclude_characters": d.exclude_characters,
                "age": age,
                "offset": base,
            })
            n += 1
        return {"data": out, "count": n, "instances": instances}

    def project_to_screen(self, *, lens_spec=None, camera=None,
                          camera_convention=DEFAULT_CAMERA_CONVENTION,
                          character_quads=None, age=None):
        """모든 살아 있는 데칼을 화면 사각형으로 투영 (project_decal_world_to_screen)."""
        out = []
        for d in (*self.pinned, *self.live):
            if d.removed or d.unbound:
                continue
            out.append(project_decal_world_to_screen(
                d, lens_spec=lens_spec, camera=camera,
                camera_convention=camera_convention,
                exclude_characters=d.exclude_characters,
                character_quads=character_quads, age=age))
        return out

    # -- serialization (world_loop carry-over) -----------------------------
    def to_state(self):
        """JSON 안전 상태 스냅샷 — `world_loop.WorldState.decals` 에 그대로 싣는다."""
        decals = [d.to_dict() for d in self.pinned] + [d.to_dict() for d in self.live]
        return {
            "schema": SCHEMA,
            "capacity": self.capacity,
            "exclude_characters": self.exclude_characters,
            "surface_tolerance": self.surface_tolerance,
            "allow_unbound": self.allow_unbound,
            "character_ids": sorted(self.character_ids),
            "next_id": self._next_id,
            "evicted_count": self.evicted_count,
            "rejected_count": self.rejected_count,
            "decals": decals,
            "unbound": copy.deepcopy(self.unbound),
        }

    snapshot = to_state

    @classmethod
    def from_state(cls, data, *, surfaces=None, capacity=None,
                   exclude_characters=None, surface_tolerance=None,
                   allow_unbound=None, character_ids=None, name=None):
        """`to_state()` (또는 WorldState.decals 리스트/딕트) 로 시스템 복원."""
        if isinstance(data, DecalSystem):
            data = data.to_state()
        if isinstance(data, (list, tuple)):
            data = {"decals": list(data)}
        if not isinstance(data, dict):
            raise ValueError("decal state must be a dict/list/DecalSystem")
        sys_ = cls(
            capacity=capacity if capacity is not None else data.get("capacity", DEFAULT_CAPACITY),
            exclude_characters=(exclude_characters if exclude_characters is not None
                                else data.get("exclude_characters", True)),
            surface_tolerance=(surface_tolerance if surface_tolerance is not None
                               else data.get("surface_tolerance", 0.05)),
            allow_unbound=(allow_unbound if allow_unbound is not None
                           else data.get("allow_unbound", False)),
            character_ids=(character_ids if character_ids is not None
                           else data.get("character_ids", ())),
            name=name,
        )
        if surfaces is not None:
            sys_.register_surfaces(surfaces)
        sys_._next_id = int(data.get("next_id", 1))
        sys_.evicted_count = int(data.get("evicted_count", 0))
        sys_.rejected_count = int(data.get("rejected_count", 0))
        sys_.unbound = copy.deepcopy(data.get("unbound", []))
        for item in data.get("decals", []):
            d = Decal.from_dict(item)
            if d.decal_id is None:
                d.decal_id = sys_._next_id
                sys_._next_id += 1
            else:
                sys_._next_id = max(sys_._next_id, int(d.decal_id) + 1)
            if d.persistent:
                sys_.pinned.append(d)
            else:
                sys_.live.append(d)
        return sys_

    def clone(self):
        return DecalSystem.from_state(self.to_state(),
                                      surfaces=list(self._surfaces.values()))

    def __repr__(self):  # pragma: no cover - debug only
        return (f"DecalSystem(live={len(self.live)}, pinned={len(self.pinned)}, "
                f"capacity={self.capacity})")


# ---------------------------------------------------------------------------
# frustum culling (원본 cull.ts sphereInFrustum)
# ---------------------------------------------------------------------------


def sphere_in_frustum(planes, x, y, z, r):
    """6평면 `(a,b,c,d)` 기준 구가 프러스텀 안쪽인지(평면식 >= −r)."""
    for p in planes:
        if len(p) != 4:
            raise ValueError("each frustum plane must be (a, b, c, d)")
        if p[0] * x + p[1] * y + p[2] * z + p[3] < -r:
            return False
    return True


# ---------------------------------------------------------------------------
# projection — choreo physical camera convention
# ---------------------------------------------------------------------------


def _check_camera_convention(camera_convention):
    if camera_convention not in CAMERA_CONVENTIONS:
        raise ValueError(
            f"camera_convention must be one of {CAMERA_CONVENTIONS}, "
            f"got {camera_convention!r}")
    return camera_convention


def _camera_basis(camera):
    """choreo 카메라(+z 시선) + 선택 yaw_deg(좌우 팬) · pitch_deg(상하) → (pos, right, up, forward)."""
    cam = {**engine.DEFAULT_CAMERA, **(camera or {})}
    pos = _vec3(cam.get("pos", engine.DEFAULT_CAMERA["pos"]), "camera.pos")
    yaw = math.radians(_finite(cam.get("yaw_deg", 0.0), "camera.yaw_deg"))
    pitch = math.radians(_finite(cam.get("pitch_deg", 0.0), "camera.pitch_deg"))
    if yaw == 0.0 and pitch == 0.0:
        return pos, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), False
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    forward = (sy * cp, sp, cy * cp)
    right = _v_norm(_v_cross((0.0, 1.0, 0.0), forward), (cy, 0.0, -sy))
    up = _v_cross(forward, right)
    return pos, right, up, forward, True


def _project_point_raw(point, lens, camera):
    """choreo 월드 점 → engine.project() 규격 투영 dict.

    camera 에 yaw_deg/pitch_deg 가 있으면 카메라 로컬 좌표로 돌려 engine.project 에
    넣는다(없으면 engine.project 를 그대로 호출 — choreo 기본 경로와 동치).
    """
    pos, right, up, forward, rotated = _camera_basis(camera)
    p = _vec3(point, "point")
    if not rotated:
        return engine.project(p, lens, camera or {"pos": pos, "focus_m": None})
    d = _v_sub(p, pos)
    local = (_v_dot(d, right), _v_dot(d, up), _v_dot(d, forward))
    proj = engine.project(local, lens, {"pos": (0.0, 0.0, 0.0), "focus_m": 1.0})
    return proj


def project_world_point_to_screen(point, *, lens_spec=None, camera=None,
                                  camera_convention=DEFAULT_CAMERA_CONVENTION):
    """choreo 월드 점 하나(m) → 화면 px (choreo physical 카메라 규약).

    반환: {"screen": [px, py] | None, "depth_m": float, "in_frame": bool,
           "behind_camera": bool, "camera_convention": str}
    `camera_convention="legacy"` 면 README 의 관계 `px_legacy = 1920 − px_physical`.
    """
    conv = _check_camera_convention(camera_convention)
    lens = engine.resolve_lens(lens_spec)
    proj = _project_point_raw(point, lens, camera)
    out = dict(proj)
    if conv == "legacy" and out.get("screen") is not None:
        out["screen"] = [round(engine.IMAGE_PX[0] - out["screen"][0], 1),
                         out["screen"][1]]
    out["camera_convention"] = conv
    return out


def quad_uv_corners():
    """UV 코너 순서 (0,0),(1,0),(1,1),(0,1) — TL, TR, BR, BL."""
    return [list(c) for c in _UV_CORNERS]


def decal_quad_world(decal, *, age=None, apply_grow=True):
    """Decal/DecalOptions/state dict → 표면 위 4월드 코너(UV 순서)."""
    d = _as_decal(decal)
    return d.world_corners(age=age, apply_grow=apply_grow)


def _as_decal(decal):
    if isinstance(decal, Decal):
        return decal
    if isinstance(decal, DecalOptions):
        return Decal(decal)
    if isinstance(decal, dict):
        if "options" in decal:
            return Decal.from_dict(decal)
        return Decal(DecalOptions.from_dict(decal))
    raise ValueError("decal must be Decal, DecalOptions, or dict")


def project_decal_world_to_screen(decal, *, lens_spec=None, camera=None,
                                  camera_convention=DEFAULT_CAMERA_CONVENTION,
                                  exclude_characters=None, character_quads=None,
                                  age=None, apply_grow=True):
    """3D 데칼 → 화면 사각형(UV 코너 그대로) — 카메라가 팬/무브해도 월드에 고정.

    카메라는 choreo 규약(`engine.project`: +z 시선, y 위, `pos`)이고 `yaw_deg`/
    `pitch_deg` 를 주면 카메라를 회전시킨다. 반환 dict의 `quad` 는 `corners_uv`
    (0,0),(1,0),(1,1),(0,1) 순서의 화면 px 4점(카메라 뒤면 None), `corners_world`
    는 같은 순서의 choreo 월드 m 4점(카메라와 무관하게 불변 — 3D 락 증명).

    `character_quads` 를 주고 `exclude_characters` 가 참이면, 캐릭터 스크린 영역
    (원 `{"center":[px,py],"radius_px":r}` / 박스 `{"bbox":[x0,y0,x1,y1]}` /
    폴리곤 `{"quad":[[x,y]×4]}`·`{"polygon":[...]}`) 과 겹치는지 검사해
    `character_excluded`·`character_overlaps` 를 채운다 — 캐릭터 픽셀에 데칼을
    찍지 않기 위한 CPU 마스크 정보다.
    """
    conv = _check_camera_convention(camera_convention)
    d = _as_decal(decal)
    lens = engine.resolve_lens(lens_spec)
    age = d.age if age is None else float(age)
    if exclude_characters is None:
        eff_exclude = bool(d.exclude_characters)
    else:
        eff_exclude = bool(exclude_characters)

    scale = d.grow_scale(age) if apply_grow else 1.0
    corners_world = d.world_corners(age=age, apply_grow=apply_grow)
    center_world = d.position

    quad = []
    corner_depth = []
    behind = False
    for cw in corners_world:
        pr = _project_point_raw(cw, lens, camera)
        if pr.get("screen") is None:
            quad.append(None)
            corner_depth.append(pr.get("depth_m"))
            behind = True
        else:
            sx = pr["screen"][0]
            if conv == "legacy":
                sx = round(engine.IMAGE_PX[0] - sx, 1)
            quad.append([sx, pr["screen"][1]])
            corner_depth.append(pr.get("depth_m"))
    cpr = _project_point_raw(center_world, lens, camera)
    center_px = None
    if cpr.get("screen") is not None:
        cx = cpr["screen"][0]
        if conv == "legacy":
            cx = round(engine.IMAGE_PX[0] - cx, 1)
        center_px = [cx, cpr["screen"][1]]
    else:
        behind = True

    if any(p is None for p in quad):
        quad_out = None
        on_screen = False
    else:
        quad_out = quad
        on_screen = any(
            0.0 <= p[0] <= engine.IMAGE_PX[0] and 0.0 <= p[1] <= engine.IMAGE_PX[1]
            for p in quad)

    overlaps = 0
    if character_quads:
        for cq in character_quads:
            if quad_out is not None and _quad_overlaps_character(quad_out, cq):
                overlaps += 1
    character_excluded = bool(eff_exclude and overlaps > 0)

    cam = {**engine.DEFAULT_CAMERA, **(camera or {})}
    return {
        "schema": QUAD_SCHEMA,
        "decal_id": d.decal_id,
        "host_id": d.host_id,
        "surface_type": d.surface_type,
        "pattern": d.o.pattern,
        "color": list(d.o.color),
        "core": list(d.o.core if d.o.core is not None else d.o.color),
        "opacity": d.current_opacity(age),
        "wet": d.current_wet(age),
        "hard": d.o.hard,
        "bump": d.o.bump,
        "depth": d.half[1],
        "half": list(d.half),
        "scale": scale,
        "age": age,
        "persistent": d.persistent,
        "corners_uv": quad_uv_corners(),
        "corners_world": [list(c) for c in corners_world],
        "world_box_corners": [list(c) for c in d.world_box_corners(age=age,
                                                                    apply_grow=apply_grow)],
        "quad": quad_out,
        "center_px": center_px,
        "center_world": list(center_world),
        "corner_depth_m": corner_depth,
        "center_depth_m": cpr.get("depth_m"),
        "on_screen": on_screen,
        "behind_camera": behind,
        "camera": {
            "pos": list(cam.get("pos", engine.DEFAULT_CAMERA["pos"])),
            "yaw_deg": float(cam.get("yaw_deg", 0.0)),
            "pitch_deg": float(cam.get("pitch_deg", 0.0)),
        },
        "camera_convention": conv,
        "lens": {**lens, "sensor_mm": list(engine.SENSOR_MM),
                 "image_px": list(engine.IMAGE_PX)},
        "image_px": list(engine.IMAGE_PX),
        "exclude_characters": eff_exclude,
        "character_overlaps": overlaps,
        "character_excluded": character_excluded,
    }


def project_decals_to_screen(decals, *, lens_spec=None, camera=None,
                             camera_convention=DEFAULT_CAMERA_CONVENTION,
                             exclude_characters=None, character_quads=None,
                             age=None):
    """여러 데칼(Decal/옵션/dict/DecalSystem) → 화면 사각형 목록."""
    if isinstance(decals, DecalSystem):
        return decals.project_to_screen(
            lens_spec=lens_spec, camera=camera,
            camera_convention=camera_convention,
            character_quads=character_quads, age=age)
    if isinstance(decals, Decal):
        decals = [decals]
    out = []
    for item in decals:
        out.append(project_decal_world_to_screen(
            item, lens_spec=lens_spec, camera=camera,
            camera_convention=camera_convention,
            exclude_characters=exclude_characters,
            character_quads=character_quads, age=age))
    return out


# ---------------------------------------------------------------------------
# 2D screen overlap helpers (character exclusion mask)
# ---------------------------------------------------------------------------


def _point_in_poly(pt, poly):
    x, y = pt
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and \
                (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _segments_intersect(a, b, c, d):
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    return ((o1 > 0) != (o2 > 0)) and ((o3 > 0) != (o4 > 0))


def _convex_overlap(poly_a, poly_b):
    """볼록 다각형 SAT 겹침(꼭짓점 포함)."""
    for poly in (poly_a, poly_b):
        n = len(poly)
        for i in range(n):
            p = poly[i]
            q = poly[(i + 1) % n]
            ax, ay = -(q[1] - p[1]), q[0] - p[0]
            la = math.hypot(ax, ay)
            if la < 1e-12:
                continue
            ax, ay = ax / la, ay / la
            pa = [ax * v[0] + ay * v[1] for v in poly_a]
            pb = [ax * v[0] + ay * v[1] for v in poly_b]
            if max(pa) < min(pb) - 1e-9 or max(pb) < min(pa) - 1e-9:
                return False
    return True


def _circle_vs_quad(center, radius, quad):
    cx, cy = center
    for p in quad:
        if math.hypot(p[0] - cx, p[1] - cy) <= radius:
            return True
    # 꼭짓점-변 거리 + 중심이 안이면 겹침
    if _point_in_poly(center, quad):
        return True
    n = len(quad)
    for i in range(n):
        a = quad[i]
        b = quad[(i + 1) % n]
        dx, dy = b[0] - a[0], b[1] - a[1]
        ll = dx * dx + dy * dy
        t = 0.0 if ll < 1e-12 else max(0.0, min(1.0, ((cx - a[0]) * dx + (cy - a[1]) * dy) / ll))
        px, py = a[0] + dx * t, a[1] + dy * t
        if math.hypot(px - cx, py - cy) <= radius:
            return True
    return False


def _quad_overlaps_character(quad, character):
    """데칼 화면 사각형이 캐릭터 스크린 영역과 겹치는가."""
    if character is None:
        return False
    if isinstance(character, (list, tuple)):
        if len(character) == 4 and all(isinstance(p, (list, tuple)) and len(p) == 2
                                       for p in character):
            return _convex_overlap(quad, [tuple(p) for p in character])
        return False
    if not isinstance(character, dict):
        return False
    if "center" in character and "radius_px" in character:
        c = character["center"]
        return _circle_vs_quad((float(c[0]), float(c[1])),
                               float(character["radius_px"]), quad)
    if "bbox" in character:
        x0, y0, x1, y1 = character["bbox"]
        poly = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        return _convex_overlap(quad, poly)
    poly = character.get("quad") or character.get("polygon")
    if poly and len(poly) >= 3:
        return _convex_overlap(quad, [tuple(p) for p in poly])
    return False
