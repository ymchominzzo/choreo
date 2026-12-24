#!/usr/bin/env python3
"""debris_sim — 결정적 고정스텝 탄도 파편 시뮬 + 착지 표면 바인딩 (순수 stdlib, 의존성 0).

`LSP-Game-Studio/dream-engine` 의 `packages/engine/src/debris.ts` (MIT) 를 choreo
용도로 이식한 CPU 파편 원시 모듈이다. GPU·NumPy·Pillow 없이, 전역 `random` 상태
없이(시드 내장 LCG) 동작한다 — 같은 시드·같은 입력이면 언제나 같은 궤적·착지점·데칼.

원본과의 관계
-------------
* 원본: https://github.com/LSP-Game-Studio/dream-engine — `packages/engine/src/debris.ts`
  (commit `1b0c57417eb32482b5a5315c96ce360ece503f1e`, blob `447b2c9eb5a5ce7fe9dd75562dab5688b10afbc9`)
* 원본의 초기 속도 `speed [3, 7]` m/s · `spin 14` rad/s · `gravity 18` m/s² ·
  `bounce 0.32` · `friction 0.62` · `sink 1.5s` · 고정 스텝 `1/60` (한 번에 최대
  12 서브스텝) · 쿼터니언 자전/눕기/잠김(sink) · LCG 시드 PRNG 를 그대로 옮겼다.
* 원본은 높이맵(`ground(x,z)`) 하나로 바닥+계단만 다뤘지만, choreo 판은 **평면 표면
  목록**(`surface_decals.Surface`: 바닥·경사·벽·셔터·소품)에 대해 정확한 충돌점과
  법선을 계산한다.

`on_land` 표면 바인딩 — 진짜 충돌 좌표에만 데칼을 낸다
------------------------------------------------------
* `DebrisSystem(surfaces=[...], decal_system=DecalSystem(...))` 로 실행하면,
  파편이 표면에 부딪힐 때마다(`hits <= 3` 이고 충돌 속도 > 0.8 m/s) **그 순간의
  정확한 충돌점** `contact = center − normal·signed_distance` 과 표면 법선을 계산해
  `on_land(position, speed, normal, surface)` 콜백을 부르고, 첫 유효 착지에서
  **표면에 바인딩된 `SurfaceDecal` 을 자동으로 하나 발행**한다:
  `host_id = surface.host_id`, `surface_type = surface.surface_type`,
  `position = contact`(평면 위 정확한 점), `normal = surface.normal`.
  → 공중에 뜬 데칼은 생기지 않는다. 표면이 등록돼 있지 않거나 캐릭터 표면이면
  (`exclude_characters`) 데칼을 내지 않는다.
* 기본 표면 헬퍼 `alley_surfaces(width_m=3.0, wall_z=2.0, ...)` — `alley_bottleneck`
  골목(폭 3.0m)의 바닥 `y=0`(`alley_floor`) + 셔터 벽 `z=wall_z`(`alley_shutter`) +
  좌우 벽(`alley_wall_left`/`alley_wall_right`). 원하는 지형은 `Surface` 목록으로
  직접 넘기면 된다(경사면 `surface_type="slope"` 포함).

공개 API
--------
* `SCHEMA`, `DEBRIS_KINDS`, `DEBRIS_VARIANTS`, `DEBRIS_HALVES`, `DECAL_PRESETS`,
  `STEP`, `LIE_SECONDS`, `MAX_PIECES`, 기본값 상수 `DEFAULT_SPEED` (3,7),
  `DEFAULT_SPIN` (14), `DEFAULT_GRAVITY` (18), `DEFAULT_BOUNCE` (0.32),
  `DEFAULT_FRICTION` (0.62), `DEFAULT_SINK` (1.5), `DEFAULT_REST` (6.0).
* `CollisionSurface` (= `surface_decals.Surface`), `alley_surfaces(...)`.
* `DebrisOptions` (dataclass) — `kind`, `position`, `count`, `radius`, `direction`,
  `spread`, `speed`, `size`, `half`, `spin`, `gravity`, `bounce`, `friction`,
  `rest`, `sink`, `tint`, `cast_shadow`, `emit_decal`, `decal`, `on_land`,
  `shot_id`, `label`.
* `Piece` — `piece_id`, `kind`, `scale`, `half`, `p`, `v`, `q`(xyzw), `w`, `state`
  (0비행/1눕기/2정지/3잠김), `t`, `hits`, `rest`, `surface_id`, `decal_ids`,
  `instance_matrix()`, `to_dict()`.
* `DebrisSystem(surfaces=None, *, decal_system=None, decal_defaults=None,
  emit_decals=True, decal_min_speed=0.8, decal_max_hits=1, max_pieces=512,
  seed=0x2f6e2b1, ground=None)` — `seed(v)`, `burst(options)`, `update(dt)`,
  `count`, `clear()`, `pieces`, `landing_events`.
  `ground(x, z)` 는 선택 높이맵(원본 호환) — 있으면 `terrain` 표면으로도 충돌한다.

MIT License (upstream attribution — required notice)
-----------------------------------------------------
  Portions of this file are ported from LSP-Game-Studio/dream-engine
  (packages/engine/src/debris.ts).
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

try:
    import surface_decals as sd  # type: ignore
except ImportError:  # pragma: no cover
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import surface_decals as sd  # type: ignore

__all__ = [
    "SCHEMA", "DEBRIS_KINDS", "DEBRIS_VARIANTS", "DEBRIS_HALVES",
    "DECAL_PRESETS", "STEP", "LIE_SECONDS", "MAX_PIECES",
    "DEFAULT_SPEED", "DEFAULT_SPIN", "DEFAULT_GRAVITY", "DEFAULT_BOUNCE",
    "DEFAULT_FRICTION", "DEFAULT_SINK", "DEFAULT_REST", "DEFAULT_RADIUS",
    "DEFAULT_SPREAD", "DEFAULT_SIZE", "DEFAULT_SEED", "ON_LAND_MIN_SPEED",
    "CollisionSurface", "alley_surfaces", "DebrisOptions", "Piece",
    "DebrisSystem", "quat_from_axis_angle",
]

SCHEMA = "choreo-debris-sim/1"
DEBRIS_KINDS = ("stone", "wood", "metal", "bone")
DEBRIS_VARIANTS = 3
# 원본 debrisMesh() 는 각 조각을 긴 변 1m 로 정규화한다 — 종류별 근사 반변장(×(scale m)).
DEBRIS_HALVES = {
    "stone": (0.50, 0.30, 0.34),
    "wood": (0.50, 0.06, 0.09),
    "metal": (0.50, 0.07, 0.28),
    "bone": (0.50, 0.07, 0.07),
}
# 착지 데칼 기본값(종류별). `DebrisOptions.decal` / `DebrisSystem.decal_defaults` 로 덮어쓴다.
DECAL_PRESETS = {
    "stone": {"pattern": "scorch", "color": (0.060, 0.055, 0.050),
              "core": (0.025, 0.023, 0.020), "hard": 0.55, "wet": 0.0,
              "roughness": 0.9, "bump": 0.35},
    "wood": {"pattern": "splat", "color": (0.085, 0.052, 0.030),
             "core": (0.035, 0.020, 0.010), "hard": 0.70, "wet": 0.15,
             "dry": 4.0, "roughness": 0.85, "bump": 0.35},
    "metal": {"pattern": "scorch", "color": (0.045, 0.040, 0.035),
              "core": (0.020, 0.018, 0.016), "hard": 0.60, "wet": 0.0,
              "roughness": 0.8, "bump": 0.35},
    "bone": {"pattern": "splat", "color": (0.075, 0.003, 0.002),
             "core": (0.020, 0.001, 0.001), "hard": 0.85, "wet": 0.80,
             "dry": 6.0, "roughness": 0.65, "bump": 0.35},
}

STEP = 1.0 / 60.0          # 한 서브스텝 최대 시간(초)
LIE_SECONDS = 0.12         # 눕기 전환 시간
MAX_PIECES = 512           # 동시 최대 조각
DEFAULT_SPEED = (3.0, 7.0)  # m/s [min, max]
DEFAULT_SPIN = 14.0        # rad/s
DEFAULT_GRAVITY = 18.0     # m/s² (실제보다 무겁게 — 빠르게 떨어짐)
DEFAULT_BOUNCE = 0.32
DEFAULT_FRICTION = 0.62
DEFAULT_SINK = 1.5         # 초
DEFAULT_REST = 6.0         # 초 (± 30%)
DEFAULT_RADIUS = 0.2       # 생성 구 반경(m)
DEFAULT_SPREAD = 0.9
DEFAULT_SIZE = (0.12, 0.35)  # 긴 변(m)
DEFAULT_SEED = 0x2F6E2B1
ON_LAND_MIN_SPEED = 0.8    # m/s

CollisionSurface = sd.Surface


# ---------------------------------------------------------------------------
# small math / quaternion helpers (debris.ts 그대로)
# ---------------------------------------------------------------------------


def _f(v, name):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{name} must be a number")
    v = float(v)
    if not math.isfinite(v):
        raise ValueError(f"{name} must be finite")
    return v


def _vec3(value, name):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{name} must be [x, y, z]")
    return tuple(_f(x, name) for x in value)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _norm(a):
    return math.sqrt(_dot(a, a))


def _quat_norm(q):
    length = math.sqrt(q[0] ** 2 + q[1] ** 2 + q[2] ** 2 + q[3] ** 2) or 1.0
    return (q[0] / length, q[1] / length, q[2] / length, q[3] / length)


def quat_from_axis_angle(axis, angle):
    """축·각(라디안) → 단위 쿼터니언 [x, y, z, w]."""
    l = math.sqrt(axis[0] ** 2 + axis[1] ** 2 + axis[2] ** 2) or 1.0
    s = math.sin(angle / 2.0) / l
    return _quat_norm((axis[0] * s, axis[1] * s, axis[2] * s,
                       math.cos(angle / 2.0)))


def _quat_mul(a, b):
    return (
        a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
        a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
        a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3],
        a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2],
    )


def _quat_rotate(q, v):
    x, y, z, w = q
    tx = 2.0 * (y * v[2] - z * v[1])
    ty = 2.0 * (z * v[0] - x * v[2])
    tz = 2.0 * (x * v[1] - y * v[0])
    return (v[0] + w * tx + y * tz - z * ty,
            v[1] + w * ty + z * tx - x * tz,
            v[2] + w * tz + x * ty - y * tx)


def _quat_between(a, b):
    """단위 벡터 a → b 최단 회전."""
    q = (a[1] * b[2] - a[2] * b[1],
         a[2] * b[0] - a[0] * b[2],
         a[0] * b[1] - a[1] * b[0],
         1.0 + a[0] * b[0] + a[1] * b[1] + a[2] * b[2])
    return _quat_norm(q)


def _quat_nlerp(a, b, t):
    s = -1.0 if (a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]) < 0 else 1.0
    return _quat_norm(tuple(a[i] + (b[i] * s - a[i]) * t for i in range(4)))


def _spin_by(q, w, dt):
    l = math.sqrt(w[0] ** 2 + w[1] ** 2 + w[2] ** 2)
    if l < 1e-5:
        return q
    return _quat_mul(quat_from_axis_angle(w, l * dt), q)


def _support(q, half, n):
    """자전한 박스가 n 방향으로 얼마나 뻗는가 (회전된 반변장 3축의 |내적| 합)."""
    a = _quat_rotate(q, (half[0], 0.0, 0.0))
    b = _quat_rotate(q, (0.0, half[1], 0.0))
    c = _quat_rotate(q, (0.0, 0.0, half[2]))
    return abs(_dot(a, n)) + abs(_dot(b, n)) + abs(_dot(c, n))


# ---------------------------------------------------------------------------
# 지형 헬퍼 — alley_bottleneck (폭 3.0m) 바닥 y=0 + 셔터 벽 z=wall_z
# ---------------------------------------------------------------------------


def alley_surfaces(width_m=3.0, wall_z=2.0, wall_height=3.0, floor_y=0.0,
                   floor_z=(-2.0, 8.0), side_walls=True, shutter=True,
                   prefix="alley"):
    """골목 표면 목록 반환 — 바닥(y=floor_y) + 셔터 벽(z=wall_z) + 선택 좌우 벽.

    각 `Surface` 는 `surface_decals.Surface` 와 같은 객체라 `DecalSystem(surfaces=...)`
    에 그대로 등록할 수 있다(바인딩 검증·착지 데칼 공용).
    """
    w = _f(width_m, "width_m")
    if w <= 0:
        raise ValueError("width_m must be > 0")
    wz = _f(wall_z, "wall_z")
    wh = _f(wall_height, "wall_height")
    fy = _f(floor_y, "floor_y")
    hw = w / 2.0
    fz = (float(floor_z[0]), float(floor_z[1])) if floor_z else None
    out = [
        CollisionSurface(f"{prefix}_floor", "floor", (0.0, fy, 0.0), (0.0, 1.0, 0.0),
                         bounds={"x": (-hw, hw), "z": fz} if fz else {"x": (-hw, hw)}),
    ]
    if shutter:
        out.append(CollisionSurface(
            f"{prefix}_shutter", "shutter", (0.0, fy, wz), (0.0, 0.0, -1.0),
            bounds={"x": (-hw, hw), "y": (fy, fy + wh)}))
    if side_walls:
        zmid = ((fz[0] + fz[1]) / 2.0) if fz else wz / 2.0
        zspan = ((fz[0], fz[1]) if fz else (-4.0, wz))
        out.append(CollisionSurface(
            f"{prefix}_wall_left", "wall", (-hw, fy, zmid), (1.0, 0.0, 0.0),
            bounds={"y": (fy, fy + wh), "z": zspan}))
        out.append(CollisionSurface(
            f"{prefix}_wall_right", "wall", (hw, fy, zmid), (-1.0, 0.0, 0.0),
            bounds={"y": (fy, fy + wh), "z": zspan}))
    return out


# ---------------------------------------------------------------------------
# DebrisOptions
# ---------------------------------------------------------------------------


class DebrisOptions:
    """한 번의 파편 burst 선언(원본 `DebrisOptions` 의 Python 판)."""

    __slots__ = (
        "kind", "position", "count", "radius", "direction", "spread", "speed",
        "size", "half", "spin", "gravity", "bounce", "friction", "rest",
        "sink", "tint", "cast_shadow", "emit_decal", "decal", "on_land",
        "shot_id", "label",
    )

    def __init__(self, kind="stone", position=None, *, count=1,
                 radius=DEFAULT_RADIUS, direction=(0.0, 1.0, 0.0),
                 spread=DEFAULT_SPREAD, speed=DEFAULT_SPEED, size=None,
                 half=None, spin=DEFAULT_SPIN, gravity=DEFAULT_GRAVITY,
                 bounce=DEFAULT_BOUNCE, friction=DEFAULT_FRICTION,
                 rest=DEFAULT_REST, sink=DEFAULT_SINK, tint=(1.0, 1.0, 1.0),
                 cast_shadow=False, emit_decal=None, decal=None, on_land=None,
                 shot_id=None, label=None):
        if kind not in DEBRIS_KINDS:
            raise ValueError(f"kind must be one of {DEBRIS_KINDS}, got {kind!r}")
        if position is None:
            raise ValueError("position [x, y, z] is required")
        self.kind = kind
        self.position = _vec3(position, "position")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError("count must be an integer >= 1")
        self.count = count
        self.radius = max(0.0, _f(radius, "radius"))
        self.direction = _vec3(direction, "direction")
        self.spread = max(0.0, _f(spread, "spread"))
        if not isinstance(speed, (list, tuple)) or len(speed) != 2:
            raise ValueError("speed must be [min, max]")
        s0, s1 = _f(speed[0], "speed[0]"), _f(speed[1], "speed[1]")
        if s0 < 0 or s1 < s0:
            raise ValueError("speed must satisfy 0 <= min <= max")
        self.speed = (s0, s1)
        if size is None:
            size = DEFAULT_SIZE
        if not isinstance(size, (list, tuple)) or len(size) != 2:
            raise ValueError("size must be [min, max]")
        z0, z1 = _f(size[0], "size[0]"), _f(size[1], "size[1]")
        if z0 <= 0 or z1 < z0:
            raise ValueError("size must satisfy 0 < min <= max")
        self.size = (z0, z1)
        if half is not None:
            h = _vec3(half, "half")
            if min(h) <= 0:
                raise ValueError("half components must be > 0")
            self.half = h
        else:
            self.half = None
        self.spin = max(0.0, _f(spin, "spin"))
        self.gravity = _f(gravity, "gravity")
        self.bounce = _f(bounce, "bounce")
        if not 0.0 <= self.bounce <= 1.0:
            raise ValueError("bounce must be in [0, 1]")
        self.friction = _f(friction, "friction")
        if not 0.0 <= self.friction <= 1.0:
            raise ValueError("friction must be in [0, 1]")
        self.rest = max(0.0, _f(rest, "rest"))
        self.sink = max(1e-3, _f(sink, "sink"))
        self.tint = _vec3(tint, "tint")
        self.cast_shadow = bool(cast_shadow)
        self.emit_decal = None if emit_decal is None else bool(emit_decal)
        if decal is not None and not isinstance(decal, dict):
            raise ValueError("decal must be a dict of DecalOptions overrides or None")
        self.decal = copy.deepcopy(decal) if decal is not None else None
        if on_land is not None and not callable(on_land):
            raise ValueError("on_land must be callable or None")
        self.on_land = on_land
        self.shot_id = None if shot_id is None else str(shot_id)
        self.label = None if label is None else str(label)

    def to_dict(self):
        return {
            "kind": self.kind, "position": list(self.position),
            "count": self.count, "radius": self.radius,
            "direction": list(self.direction), "spread": self.spread,
            "speed": list(self.speed), "size": list(self.size),
            "half": list(self.half) if self.half else None,
            "spin": self.spin, "gravity": self.gravity, "bounce": self.bounce,
            "friction": self.friction, "rest": self.rest, "sink": self.sink,
            "tint": list(self.tint), "cast_shadow": self.cast_shadow,
            "emit_decal": self.emit_decal,
            "decal": copy.deepcopy(self.decal),
            "shot_id": self.shot_id, "label": self.label,
        }

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, DebrisOptions):
            return data
        if not isinstance(data, dict):
            raise ValueError("DebrisOptions must be a dict")
        d = dict(data)
        d.pop("on_land", None)
        unknown = set(d) - set(cls.__slots__)
        if unknown:
            raise ValueError(f"unknown DebrisOptions field(s): {sorted(unknown)}")
        return cls(**d)


# ---------------------------------------------------------------------------
# Piece
# ---------------------------------------------------------------------------


class Piece:
    """파편 한 조각(원본 `Piece` 의 Python 판)."""

    __slots__ = (
        "piece_id", "o", "kind", "scale", "half", "center", "p", "v", "q",
        "w", "state", "t", "hits", "rest", "q0", "q1", "p0", "p1",
        "sink_normal", "surface_id", "decal_ids", "decal_emitted",
        "last_landing", "landings", "tint", "cast_shadow", "spawn_time",
    )

    def __init__(self, piece_id, o: DebrisOptions, kind, scale, half, *,
                 p, v, q, w, rest, tint, cast_shadow, spawn_time=0.0):
        self.piece_id = piece_id
        self.o = o
        self.kind = kind
        self.scale = scale
        self.half = half
        self.center = (0.0, 0.0, 0.0)  # 정규화 메시 중심(원점)
        self.p = [float(p[0]), float(p[1]), float(p[2])]
        self.v = [float(v[0]), float(v[1]), float(v[2])]
        self.q = tuple(float(x) for x in q)  # (x, y, z, w)
        self.w = [float(w[0]), float(w[1]), float(w[2])]
        self.state = 0  # 0 비행, 1 눕기, 2 정지, 3 잠김
        self.t = 0.0
        self.hits = 0
        self.rest = float(rest)
        self.q0 = (0.0, 0.0, 0.0, 1.0)
        self.q1 = (0.0, 0.0, 0.0, 1.0)
        self.p0 = (0.0, 0.0, 0.0)
        self.p1 = (0.0, 0.0, 0.0)
        self.sink_normal = (0.0, 1.0, 0.0)
        self.surface_id = None
        self.decal_ids = []
        self.decal_emitted = False
        self.last_landing = None
        self.landings = []
        self.tint = tint
        self.cast_shadow = cast_shadow
        self.spawn_time = spawn_time

    @property
    def position(self):
        return tuple(self.p)

    @property
    def alive(self):
        return self.state in (0, 1, 2)

    def instance_matrix(self):
        """원본 `write()` 의 4×4 열우선 행렬(16 floats) — 렌더러 인스턴스용."""
        x, y, z, w = self.q
        s = self.scale
        m = [0.0] * 16
        m[0] = (1.0 - 2.0 * (y * y + z * z)) * s
        m[1] = 2.0 * (x * y + z * w) * s
        m[2] = 2.0 * (x * z - y * w) * s
        m[4] = 2.0 * (x * y - z * w) * s
        m[5] = (1.0 - 2.0 * (x * x + z * z)) * s
        m[6] = 2.0 * (y * z + x * w) * s
        m[8] = 2.0 * (x * z + y * w) * s
        m[9] = 2.0 * (y * z - x * w) * s
        m[10] = (1.0 - 2.0 * (x * x + y * y)) * s
        c = self.center
        m[12] = self.p[0] - (m[0] * c[0] + m[4] * c[1] + m[8] * c[2])
        m[13] = self.p[1] - (m[1] * c[0] + m[5] * c[1] + m[9] * c[2])
        m[14] = self.p[2] - (m[2] * c[0] + m[6] * c[1] + m[10] * c[2])
        m[15] = 1.0
        return m

    def to_dict(self):
        return {
            "piece_id": self.piece_id,
            "kind": self.kind,
            "scale": self.scale,
            "half": list(self.half),
            "position": list(self.p),
            "velocity": list(self.v),
            "quaternion_xyzw": list(self.q),
            "angular_velocity": list(self.w),
            "state": self.state,
            "t": self.t,
            "hits": self.hits,
            "rest": self.rest,
            "surface_id": self.surface_id,
            "decal_ids": list(self.decal_ids),
            "last_landing": copy.deepcopy(self.last_landing),
            "tint": list(self.tint),
        }


# ---------------------------------------------------------------------------
# DebrisSystem
# ---------------------------------------------------------------------------


class DebrisSystem:
    """결정적 고정스텝 파편 시스템 + 착지 시 표면 바인딩 데칼 자동 발행."""

    def __init__(self, surfaces=None, *, decal_system=None, decal_defaults=None,
                 emit_decals=True, decal_min_speed=ON_LAND_MIN_SPEED,
                 decal_max_hits=1, max_pieces=MAX_PIECES, seed=DEFAULT_SEED,
                 ground=None):
        if surfaces is None:
            if ground is not None:
                surfaces = []
            else:
                surfaces = [CollisionSurface("ground", "floor",
                                             (0.0, 0.0, 0.0), (0.0, 1.0, 0.0))]
        if isinstance(surfaces, dict):
            surfaces = list(surfaces.values())
        self.surfaces = []
        for s in surfaces:
            self.surfaces.append(sd.Surface.from_dict(s)
                                 if isinstance(s, dict) else s)
            if not isinstance(self.surfaces[-1], sd.Surface):
                raise ValueError("surfaces must be Surface/dict entries")
        self.ground = ground
        self.decal_system = decal_system
        self.decal_defaults = copy.deepcopy(decal_defaults) if decal_defaults else {}
        self.emit_decals = bool(emit_decals)
        self.decal_min_speed = max(0.0, _f(decal_min_speed, "decal_min_speed"))
        self.decal_max_hits = max(0, int(decal_max_hits))
        self.max_pieces = max(1, int(max_pieces))
        self._state = (int(seed) & 0xFFFFFFFF) or 1
        self.time = 0.0
        self.pieces = []
        self.landing_events = []
        self._next_piece_id = 1
        self._emitted_decals = 0

    # -- PRNG --------------------------------------------------------------
    def seed(self, v):
        """시드 설정 — 같은 시드·같은 호출이면 궤적·착지·데칼이 완전히 같다."""
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError("seed must be an int")
        self._state = (int(v) & 0xFFFFFFFF) or 1
        return self

    def _rnd(self):
        self._state = (self._state * 1664525 + 1013904223) & 0xFFFFFFFF
        return self._state / 4294967296.0

    def _ball(self):
        """단위 구 안의 균등한 점(거절 샘플링 — 원본과 같은 순서)."""
        while True:
            a = self._rnd() * 2.0 - 1.0
            b = self._rnd() * 2.0 - 1.0
            c = self._rnd() * 2.0 - 1.0
            if a * a + b * b + c * c <= 1.0:
                return (a, b, c)

    @property
    def count(self):
        return len(self.pieces)

    def clear(self):
        self.pieces.clear()

    # -- burst -------------------------------------------------------------
    def burst(self, options):
        """파편 한 무더기 생성 — 원본 `burst()` 와 같은 난수 소비 순서."""
        o = options if isinstance(options, DebrisOptions) else DebrisOptions.from_dict(options)
        dir_v = o.direction
        dl = _norm(dir_v) or 1.0
        speed = o.speed
        n = min(o.count, self.max_pieces)
        while len(self.pieces) + n > self.max_pieces:
            self.pieces.pop(0)
        created = []
        base_half = o.half if o.half is not None else DEBRIS_HALVES[o.kind]
        for _ in range(n):
            s = o.size[0] + (o.size[1] - o.size[0]) * (self._rnd() ** 2)
            shade = 0.75 + self._rnd() * 0.4
            r = self._ball()
            jitter = self._ball()
            vx = dir_v[0] / dl + jitter[0] * o.spread
            vy = dir_v[1] / dl + jitter[1] * o.spread
            vz = dir_v[2] / dl + jitter[2] * o.spread
            vl = math.sqrt(vx * vx + vy * vy + vz * vz) or 1.0
            k = (speed[0] + (speed[1] - speed[0]) * self._rnd()) / vl
            vx *= k
            vy *= k
            vz *= k
            w_unit = self._ball()
            q_axis = self._ball()
            q = quat_from_axis_angle(q_axis, self._rnd() * 6.283185307179586)
            rest = o.rest * (0.7 + self._rnd() * 0.6)
            tint = (o.tint[0] * shade, o.tint[1] * shade, o.tint[2] * shade)
            half = (base_half[0], base_half[1], base_half[2])
            p = (o.position[0] + r[0] * o.radius,
                 o.position[1] + r[1] * o.radius,
                 o.position[2] + r[2] * o.radius)
            piece = Piece(
                self._next_piece_id, o, o.kind, s, half,
                p=p, v=(vx, vy, vz), q=q,
                w=(w_unit[0] * o.spin, w_unit[1] * o.spin, w_unit[2] * o.spin),
                rest=rest, tint=tint, cast_shadow=o.cast_shadow,
                spawn_time=self.time)
            self._next_piece_id += 1
            self.pieces.append(piece)
            created.append(piece)
        return created

    # -- update ------------------------------------------------------------
    def update(self, dt):
        """시간 진행 — 고정 스텝(최대 1/60s, 한 번에 최대 12 서브스텝).

        이번 호출에서 발생한 착지 이벤트 목록을 반환한다(누적은 `landing_events`).
        """
        dt = _f(dt, "dt")
        if dt <= 0 or not self.pieces:
            return []
        events = []
        steps = min(int(math.ceil(dt / STEP - 1e-6)), 12)
        sub = dt / steps
        alive = []
        for p in self.pieces:
            alive_flag = True
            for i in range(steps):
                if not self._step(p, sub, events, self.time + sub * (i + 1)):
                    alive_flag = False
                    break
            if alive_flag:
                alive.append(p)
        self.pieces = alive
        self.time += dt
        return events

    def _height_at(self, x, z):
        return float(self.ground(x, z)) if self.ground is not None else 0.0

    def _step(self, p: Piece, dt, events, now):
        p.t += dt

        if p.state == 2:  # 정지
            if p.t >= p.rest:
                p.state = 3
                p.t = 0.0
            return True

        if p.state == 3:  # 잠김(표면 속으로)
            sink = max(p.o.sink, 1e-3)
            k = min(1.0, p.t / sink)
            radius = math.hypot(*p.half) * p.scale * 2.0
            n = p.sink_normal
            p.p[0] = p.p1[0] - n[0] * k * k * radius
            p.p[1] = p.p1[1] - n[1] * k * k * radius
            p.p[2] = p.p1[2] - n[2] * k * k * radius
            return p.t < sink

        if p.state == 1:  # 눕기
            k = min(1.0, p.t / LIE_SECONDS)
            p.q = _quat_nlerp(p.q0, p.q1, k)
            p.p[0] = p.p0[0] + (p.p1[0] - p.p0[0]) * k
            p.p[1] = p.p0[1] + (p.p1[1] - p.p0[1]) * k
            p.p[2] = p.p0[2] + (p.p1[2] - p.p0[2]) * k
            if k >= 1.0:
                p.state = 2
                p.t = 0.0
            return True

        # ---- 비행(state 0) ----
        v = p.v
        v[1] -= p.o.gravity * dt
        p.p[0] += v[0] * dt
        p.p[1] += v[1] * dt
        p.p[2] += v[2] * dt
        p.q = _spin_by(p.q, p.w, dt)

        # 평면 충돌 — 가장 깊이 파고든 표면부터 최대 4회 해석
        for _ in range(4):
            best = None
            deepest = 0.0
            for surf in self.surfaces:
                n = surf.normal
                d = surf.signed_distance(p.p)
                reach = _support(p.q, p.half, n) * p.scale * 0.85
                gap = d - reach
                if gap < -1e-9:
                    contact = (p.p[0] - n[0] * d,
                               p.p[1] - n[1] * d,
                               p.p[2] - n[2] * d)
                    if not surf.in_bounds(contact, tol=0.05):
                        continue
                    if -gap > deepest:
                        deepest = -gap
                        best = (surf, d, reach, contact)
            if best is None:
                break
            surf, d, reach, contact = best
            n = surf.normal
            # 중심을 표면에서 support 만큼 띄운 접촉 위치로 보정
            push = reach - d
            p.p[0] += n[0] * push
            p.p[1] += n[1] * push
            p.p[2] += n[2] * push
            vn = v[0] * n[0] + v[1] * n[1] + v[2] * n[2]
            if vn >= 0.0:
                continue  # 이미 표면에서 멀어지는 중 — 밀어내기만
            p.hits += 1
            impact_speed = -vn
            # 접촉점(in bounds 안의 정확한 표면 위 좌표)
            contact = surf.project_point(contact)
            p.surface_id = surf.host_id
            if p.hits <= 3 and impact_speed > ON_LAND_MIN_SPEED:
                self._on_land(p, surf, contact, impact_speed, now, events)
            e = p.o.bounce
            f = p.o.friction
            kick = -vn * e * 0.35
            for i in range(3):
                tangent = v[i] - n[i] * vn
                v[i] = tangent * f - n[i] * vn * e
            # 자체 프레임의 두 접선 방향으로 약한 난반사 kick (원본 x/z kick 의 일반화)
            t1, t2 = surf.tangent_frame()
            k1 = (self._rnd() - 0.5) * kick
            k2 = (self._rnd() - 0.5) * kick
            for i in range(3):
                v[i] += t1[i] * k1 + t2[i] * k2
            vn2 = v[0] * n[0] + v[1] * n[1] + v[2] * n[2]
            flat = math.sqrt(max(0.0, (v[0] ** 2 + v[1] ** 2 + v[2] ** 2) - vn2 * vn2))
            if p.hits > 12 or (impact_speed * e < 0.9 and flat < 1.1):
                self._settle(p, surf, contact, n)
                return True
            # 구르기: 각속도를 n × v / 반지름 쪽으로
            rr = max(reach, 0.03)
            roll = _cross(n, v)
            for i in range(3):
                p.w[i] = max(-25.0, min(25.0, p.w[i] * 0.45 + (roll[i] / rr) * 0.5))
        return True

    def _settle(self, p: Piece, surf, contact, n):
        """정지 자세: 가장 얇은 축을 표면 법선에 맞춰 눕힌다."""
        half = p.half
        if half[0] <= half[1] and half[0] <= half[2]:
            axis = (1.0, 0.0, 0.0)
        elif half[1] <= half[2]:
            axis = (0.0, 1.0, 0.0)
        else:
            axis = (0.0, 0.0, 1.0)
        a = _quat_rotate(p.q, axis)
        s = -1.0 if _dot(a, n) < 0 else 1.0
        p.q0 = p.q
        p.q1 = _quat_mul(_quat_between((a[0] * s, a[1] * s, a[2] * s), n), p.q)
        p.p0 = tuple(p.p)
        h = _support(p.q1, half, n) * p.scale * 0.8
        p.p1 = (contact[0] + n[0] * h, contact[1] + n[1] * h, contact[2] + n[2] * h)
        p.sink_normal = n
        p.state = 1
        p.t = 0.0

    # -- on_land + 표면 바인딩 데칼 발행 ------------------------------------
    def _on_land(self, p: Piece, surf, contact, speed, now, events):
        event = {
            "piece_id": p.piece_id,
            "kind": p.kind,
            "time": round(now, 6),
            "hit": p.hits,
            "position": [round(contact[0], 6), round(contact[1], 6),
                         round(contact[2], 6)],
            "normal": list(surf.normal),
            "surface_id": surf.host_id,
            "surface_type": surf.surface_type,
            "speed": round(speed, 6),
            "decal_id": None,
        }
        p.last_landing = dict(event)
        p.landings.append(dict(event))
        if p.o.on_land is not None:
            p.o.on_land(tuple(contact), float(speed), surf.normal, surf)

        want = self.emit_decals if p.o.emit_decal is None else bool(p.o.emit_decal)
        if (want and self.decal_system is not None
                and p.hits <= self.decal_max_hits
                and speed >= self.decal_min_speed
                and not p.decal_emitted):
            if not (surf.is_character
                    and getattr(self.decal_system, "exclude_characters", True)):
                decal = self._emit_decal(p, surf, contact)
                if decal is not None:
                    art_id = getattr(decal, "decal_id", None)
                    event["decal_id"] = art_id
                    p.decal_ids.append(art_id)
                    p.decal_emitted = True
                    p.last_landing["decal_id"] = art_id
                    p.landings[-1]["decal_id"] = art_id
                    self._emitted_decals += 1
        events.append(event)
        self.landing_events.append(event)
        return event

    def _emit_decal(self, p: Piece, surf, contact):
        """착지점(contact)에 표면 바인딩 SurfaceDecal 하나 발행."""
        merged = {}
        merged.update(DECAL_PRESETS.get(p.kind, {}))
        merged.update(self.decal_defaults)
        if p.o.decal:
            merged.update(p.o.decal)
        size = merged.pop("size", None)
        if size is None:
            side = max(0.06, min(0.5, p.scale * 0.7))
            size = (side, side)
        # 임팩트 속도의 접선 방향(방향성 비산)
        direction = None
        n = surf.normal
        vn = _dot(p.v, n) if hasattr(p, "v") else 0.0
        tx, ty, tz = (p.v[0] - n[0] * vn, p.v[1] - n[1] * vn, p.v[2] - n[2] * vn)
        if math.sqrt(tx * tx + ty * ty + tz * tz) > 1e-6:
            direction = (tx, ty, tz)
        opts = sd.DecalOptions(
            position=tuple(contact),
            size=size,
            normal=n,
            direction=merged.pop("direction", direction),
            host_id=surf.host_id,
            surface_type=surf.surface_type,
            shot_id=p.o.shot_id,
            label=p.o.label or f"debris-{p.kind}-{p.piece_id}",
            **merged,
        )
        try:
            return self.decal_system.add(opts)
        except sd.UnboundDecalError:
            # 바인딩 검증 실패(예: 레지스트리에 없는 호스트) → 데칼 없음(떠 있는 데칼 금지)
            return None
