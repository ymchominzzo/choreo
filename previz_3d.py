#!/usr/bin/env python3
"""previz_3d — gnm-pose-track/1 → 경량 BVH 텍스트 (순수 표준 라이브러리, 의존성 0).

`work/choreo-3d-previz-controlnet-spec.md` §2.C "BVH 출력 (순수 텍스트)" 구현.
Blender · Unity · Cascadeur 등에 그대로 끌어다 열 수 있는 BioVision Hierarchical
(BVH) 텍스트(`HIERARCHY` + `MOTION`)를 만든다. NumPy · Pillow · GPU 없음.

회전 소스 두 가지 — 실제 로컬 회전 채널 우선, 위치 복원은 자동 폴백
----------------------------------------------------------------
`gnm_bridge.fk_track()` 은 `gnm-pose-track/1` 에 관절 회전 채널을 담는다(2026-12-24
추가): `local_rotations_xyzw[T][J][4]` 와 `world_rotations_xyzw[T][J][4]` — 단위
쿼터니언 `[x, y, z, w]`, 관례 `world_aligned_local` (GNM 월드/레스트 축 기준,
`W_j = W_parent · R(local_j)`, 루트 `W_root = R(local_root)`, 레스트 포즈에서
`W_j = I`). 트랙에 이 채널이 있으면 `export_bvh()` 는 **그 실제 로컬 회전을 그대로**
BVH `Zrotation Xrotation Yrotation` 오일러로 옮긴다(`rotation_source =
"native_local_rotations"`):

- BVH 레스트 포즈 = `rest_frame`(기본 0)의 월드 관절 위치, 모든 채널 0. 자식 OFFSET =
  레스트 부모→자식 벡터(×scale), 루트 OFFSET = 0(루트 위치는 position 채널이 월드 좌표).
- 좌표 변환: GNM→choreo 점 변환과 같은 직교행렬 `M` (`physical` = diag(1,1,-1),
  `legacy` = diag(-1,1,-1) — `pose_sheet.to_choreo_point` 그대로)로 회전을 켤레
  변환한다: `B_j(k) = M · W_j(k) · W_j(rest)^T · M^T` (BVH 월드 회전),
  `L_bvh_j(k) = B_root(k)`(루트) 또는 `B_p(k)^T · B_j(k)` (BVH 로컬 회전).
  그러면 BVH FK 위치가 `to_choreo_point(world_joints)` 와 정확히 일치하고
  (OFFSET 이 레스트 위치 차이므로), BVH 월드 회전이 원본 월드 회전과 rest_frame
  기준으로 일치한다. `rest_frame` 에서 모든 채널은 0 이 된다. `M` 이 반사(det −1,
  physical)여도 `M · R · M^T` 는 det +1 인 회전이다 — 거울상에서 회전축은 `M a` 로,
  회전각 부호는 `det(M)` 만큼 뒤집힌다(레스트 회전을 뺀 `W · W_rest^T` 로 켤레
  변환하므로 반사가 두 번 들어가 det 는 항상 +1).
- `local_rotations_xyzw` 가 없고 `world_rotations_xyzw` 만 있으면 부모 체인으로
  로컬(= `W_p^T W_j`)을 구해 같은 경로를 쓴다. 채널이 아예 없으면 아래 폴백으로 간다.
- 형식이 깨진 채널(프레임 수·관절 수 불일치, 0 이거나 비단위인 쿼터니언, 비유한값)은
  ValueError 다 — 조용히 폴백하지 않는다.

회전 채널이 없는 예전 트랙 (폴백, `rotation_source = "reconstructed_from_positions"`)
-------------------------------------------------------------------------------
예전 `gnm_bridge.fk_track()` 출력처럼 `world_joints` 뿐인 트랙은 **위치에서 직접
로컬 회전을 복원**한다:

- 루트 회전 = 0. 각 자식 c(부모 p)마다 현재 프레임의 월드 뼈 방향을 부모 누적
  회전 G_p 로 되돌린 로컬 방향과 레스트 뼈 방향 사이의 **최단호(swing) 회전**을
  R_local(c) 로 잡고 G_c = G_p · R_local(c).
- 이렇게 하면 뼈 길이가 일정한(강체 FK) 한 모든 프레임에서 관절 위치가 원본
  world_joints 와 정확히 재현된다(회전 채널만으로). 대신 뼈축 둘레의 **트위스트
  (roll)** 는 최단호 회전이라 0 이다 — 손목/전완 비틀림 같은 roll 은 표현되지 않는다.
  (위치만으로는 roll 을 알 수 없다; 실제 roll 은 회전 채널이나 `gnm_bridge` 입력을
  쓰면 보존된다.)

BVH 관례
--------
- 채널 순서 `Zrotation Xrotation Yrotation` = `R_local = Rz(rz) · Rx(rx) · Ry(ry)`
  (BVH 표준: 채널 나열 순서대로 행렬을 왼쪽부터 곱한다).
- 좌표: `pose_sheet.to_choreo_point()` 로 choreo 월드(x=화면 오른쪽, y=위, z=멀어짐)
  변환. `camera_convention="physical"`(기본) = GNM `+x`(인물 왼쪽) 유지, `"legacy"` 는
  기존 좌우 반전.
- 길이 단위: 미터 × `scale` (기본 100 → 센티미터, BVH 관례).
- 루트 위치 채널 = `(choreo_root(t) + root_offset) × scale`. `root_offset` 은 choreo
  월드 미터의 장면 배치 이동 벡터(전 프레임 루트에 더한다).
- 다중 루트(parents 에 -1 이 여럿)는 첫 루트를 ROOT 로 하고 나머지 루트를 그 밑에
  붙인다. 부모 인덱스가 범위 밖이거나 순환/고아 관절이 있으면 ValueError.

공개 함수
- `export_bvh(track, *, camera_convention="physical", root_offset=None, scale=100.0, rest_frame=0)`
  → BVH 전체 텍스트(str).
- `export_bvh_info(track, *, ...)` → 위 텍스트와 메타데이터
  `{bvh, rotation_source, camera_convention, rest_frame, scale, frames, joints}`.
- `track_rotation_source(track)` → `"native_local_rotations"` 또는
  `"reconstructed_from_positions"`.
- `write_bvh(track, out_path, *, ...)`, `info=dict` → 파일로 저장하고 out_path(str) 반환,
  `info` 를 주면 메타데이터로 채운다.
"""

from __future__ import annotations

import math
import os

import pose_sheet

__all__ = [
    "BVH_SCHEMA", "CHANNEL_ORDER", "CHANNEL_STRING", "DEFAULT_SCALE",
    "ROTATION_SOURCE_NATIVE", "ROTATION_SOURCE_RECONSTRUCTED", "ROTATION_SOURCES",
    "LOCAL_ROTATION_FIELD", "WORLD_ROTATION_FIELD",
    "export_bvh", "export_bvh_info", "track_rotation_source", "write_bvh",
]

BVH_SCHEMA = "choreo-previz-bvh/1"
CHANNEL_ORDER = "ZXY"
CHANNEL_STRING = "Zrotation Xrotation Yrotation"
DEFAULT_SCALE = 100.0
_IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

# 회전 채널 (gnm_bridge.fk_track 출력, world_aligned_local 단위 쿼터니언 xyzw)
ROTATION_SOURCE_NATIVE = "native_local_rotations"
ROTATION_SOURCE_RECONSTRUCTED = "reconstructed_from_positions"
ROTATION_SOURCES = (ROTATION_SOURCE_NATIVE, ROTATION_SOURCE_RECONSTRUCTED)
LOCAL_ROTATION_FIELD = "local_rotations_xyzw"
WORLD_ROTATION_FIELD = "world_rotations_xyzw"
_QUAT_NORM_TOLERANCE = 1e-3

# GNM 점 → choreo 월드 점 변환과 같은 직교행렬(pose_sheet.to_choreo_point):
#   legacy   (-x, y, -z) = diag(-1, 1, -1)  (det +1, 180° 요 회전)
#   physical ( x, y, -z) = diag( 1, 1, -1)  (det −1, 좌우 반사)
_CAMERA_MIRRORS = {
    "legacy": ((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)),
    "physical": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)),
}


# ------------------------------------------------------------------ tiny 3x3 math
def _mat_mul(a, b):
    return tuple(
        tuple(a[i][0] * b[0][j] + a[i][1] * b[1][j] + a[i][2] * b[2][j]
              for j in range(3))
        for i in range(3))


def _mat_vec(a, v):
    return (a[0][0] * v[0] + a[0][1] * v[1] + a[0][2] * v[2],
            a[1][0] * v[0] + a[1][1] * v[1] + a[1][2] * v[2],
            a[2][0] * v[0] + a[2][1] * v[1] + a[2][2] * v[2])


def _mat_transpose(a):
    return ((a[0][0], a[1][0], a[2][0]),
            (a[0][1], a[1][1], a[2][1]),
            (a[0][2], a[1][2], a[2][2]))


def _vec_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vec_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vec_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _vec_norm(v):
    return math.sqrt(_vec_dot(v, v))


def _quat_to_mat(w, x, y, z):
    """단위 쿼터니언 (w,x,y,z) → 회전행렬."""
    return ((1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)),
            (2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)),
            (2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)))


def _shortest_arc(a, b):
    """단위 벡터 a → 단위 벡터 b 최단호(swing) 회전행렬."""
    d = _vec_dot(a, b)
    if d >= 1.0 - 1e-12:
        return _IDENTITY
    if d <= -1.0 + 1e-12:
        # 정확히 반대: a 에 수직인 임의 축으로 180° (Rodrigues: 2uu^T − I)
        ref = (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 1.0, 0.0)
        axis = _vec_cross(a, ref)
        n = _vec_norm(axis)
        u = (axis[0] / n, axis[1] / n, axis[2] / n)
        return tuple(tuple(2.0 * u[i] * u[j] - (1.0 if i == j else 0.0)
                           for j in range(3)) for i in range(3))
    axis = _vec_cross(a, b)
    w = 1.0 + d
    n = math.sqrt(w * w + _vec_dot(axis, axis))
    return _quat_to_mat(w / n, axis[0] / n, axis[1] / n, axis[2] / n)


def _solve_local_rotation(pairs):
    """(rest_dir, local_dir) 쌍들 → rest→local 회전행렬 R (R · rest_dir = local_dir).

    자식이 하나면 최단호(swing, 트위스트 0) 회전. 자식 방향이 둘 이상이고 서로
    평행하지 않으면 두 방향으로 정규직교 프레임 U(rest)·V(local) 를 만들어
    R = V · U^T — 강체 데이터라면 모든 자식을 정확히 맞춘다. 쌍이 없으면 단위행렬.
    """
    if not pairs:
        return _IDENTITY
    u1, v1 = pairs[0]
    r = _shortest_arc(u1, v1)
    for u2, v2 in pairs[1:]:
        if _vec_norm(_vec_cross(u1, u2)) < 1e-3:
            continue
        # u1 에 수직인 u2 성분, v1 에 수직인 v2 성분
        u2o = _vec_sub(u2, tuple(_vec_dot(u2, u1) * x for x in u1))
        v2o = _vec_sub(v2, tuple(_vec_dot(v2, v1) * x for x in v1))
        nu = _vec_norm(u2o)
        nv = _vec_norm(v2o)
        if nu < 1e-6 or nv < 1e-6:
            continue
        u2n = (u2o[0] / nu, u2o[1] / nu, u2o[2] / nu)
        v2n = (v2o[0] / nv, v2o[1] / nv, v2o[2] / nv)
        u3 = _vec_cross(u1, u2n)
        v3 = _vec_cross(v1, v2n)
        # U = [u1 u2 u3] (열벡터), V = [v1 v2 v3] → R = V · U^T
        u_cols = (u1, u2n, u3)
        v_cols = (v1, v2n, v3)
        return tuple(
            tuple(sum(v_cols[a][i] * u_cols[a][j] for a in range(3)) for j in range(3))
            for i in range(3))
    return r


def _mirror_rotation(m, r):
    """직교행렬 m 의 켤레 변환 m · r · m^T (m 이 반사여도 r 이 회전이면 회전)."""
    return _mat_mul(_mat_mul(m, r), _mat_transpose(m))


def _quat_xyzw_to_mat(q):
    """단위 쿼터니언 (x, y, z, w) → 회전행렬."""
    x, y, z, w = q
    return _quat_to_mat(w, x, y, z)


def _parse_quat_frame(raw, field, joints, total):
    """track[field] ([T][J][4] xyzw) 검증 → 프레임별 정규화 쿼터니언 목록."""
    if not isinstance(raw, list) or len(raw) != total:
        got = (f"list of {len(raw)}" if isinstance(raw, list)
               else type(raw).__name__)
        raise ValueError(
            f"track {field} must list {total} frames (one per world_joints frame), "
            f"got {got}")
    out = []
    for k, row in enumerate(raw):
        if not isinstance(row, list) or len(row) != joints:
            raise ValueError(
                f"track {field}[{k}] must list {joints} joint quaternions")
        qs = []
        for j, q in enumerate(row):
            if not isinstance(q, (list, tuple)) or len(q) != 4:
                raise ValueError(f"track {field}[{k}][{j}] must be [x, y, z, w]")
            vals = []
            for v in q:
                if isinstance(v, bool) or not isinstance(v, (int, float)) \
                        or not math.isfinite(v):
                    raise ValueError(
                        f"track {field}[{k}][{j}] must hold 4 finite numbers, got {q!r}")
                vals.append(float(v))
            norm = math.sqrt(sum(v * v for v in vals))
            if abs(norm - 1.0) > _QUAT_NORM_TOLERANCE:
                raise ValueError(
                    f"track {field}[{k}][{j}] is not a unit quaternion "
                    f"(norm {norm:.6f})")
            qs.append((vals[0] / norm, vals[1] / norm, vals[2] / norm, vals[3] / norm))
        out.append(qs)
    return out


def _world_from_local(local, root, cleaned, order):
    """로컬 회전행렬 목록 → 월드 회전행렬 목록 (W_j = W_parent · L_j)."""
    world = [None] * len(local)
    for j in order:
        world[j] = local[j] if j == root else _mat_mul(world[cleaned[j]], local[j])
    return world


def _local_from_world(world, root, cleaned, order):
    """월드 회전행렬 목록 → 로컬 회전행렬 목록 (L_j = W_parent^T · W_j)."""
    local = [None] * len(world)
    for j in order:
        if j == root:
            local[j] = world[j]
        else:
            local[j] = _mat_mul(_mat_transpose(world[cleaned[j]]), world[j])
    return local


def _track_rotation_channels(track, names, root, cleaned, order, total):
    """트랙의 네이티브 회전 채널 → (local_mats, world_mats) 프레임 목록, 없으면 None.

    `local_rotations_xyzw` 우선; 없고 `world_rotations_xyzw` 만 있으면 부모 체인으로
    로컬(= W_parent^T W_j)을 구한다. 둘 다 없으면 None(위치 복원 폴백).
    형식이 깨진 채널은 ValueError.
    """
    joints = len(names)
    local_raw = track.get(LOCAL_ROTATION_FIELD)
    world_raw = track.get(WORLD_ROTATION_FIELD)
    local_q = (_parse_quat_frame(local_raw, LOCAL_ROTATION_FIELD, joints, total)
               if local_raw is not None else None)
    world_q = (_parse_quat_frame(world_raw, WORLD_ROTATION_FIELD, joints, total)
               if world_raw is not None else None)
    if local_q is None and world_q is None:
        return None
    local_all, world_all = [], []
    for k in range(total):
        if local_q is not None:
            local = [_quat_xyzw_to_mat(q) for q in local_q[k]]
            world = _world_from_local(local, root, cleaned, order)
        else:
            world = [_quat_xyzw_to_mat(q) for q in world_q[k]]
            local = _local_from_world(world, root, cleaned, order)
        local_all.append(local)
        world_all.append(world)
    return local_all, world_all


def _euler_zxy_deg(r):
    """R = Rz(rz)·Rx(rx)·Ry(ry) → (rz, rx, ry) 도(°). 짐벌락(rx=±90°)에서도 유한값."""
    m00, m01, m02 = r[0][0], r[0][1], r[0][2]
    m11 = r[1][1]
    m20, m21, m22 = r[2][0], r[2][1], r[2][2]
    sb = max(-1.0, min(1.0, m21))
    rx = math.asin(sb)
    cb = math.cos(rx)
    if abs(cb) > 1e-9:
        rz = math.atan2(-m01, m11)
        ry = math.atan2(-m20, m22)
    else:
        rz = 0.0
        ry = math.atan2(m02, m00)
    return (math.degrees(rz), math.degrees(rx), math.degrees(ry))


def _fmt(value, decimals):
    """-0.0000 이 나오지 않게 0 에 붙은 값을 정돈해 고정 소수점 문자열로."""
    if abs(value) < 0.5 * (10.0 ** -decimals):
        value = 0.0
    return f"{value:.{decimals}f}"


# ------------------------------------------------------------------ hierarchy
def _build_hierarchy(parents):
    """joint_parents → (root, cleaned_parents, children, pre-order order)."""
    n = len(parents)
    roots = []
    cleaned = []
    for j in range(n):
        p = parents[j]
        if isinstance(p, bool) or not isinstance(p, int):
            raise ValueError(f"joint_parents[{j}] must be an int, got {p!r}")
        if p == -1:
            roots.append(j)
            cleaned.append(-1)
        else:
            if p == j or not 0 <= p < n:
                raise ValueError(f"joint_parents[{j}]={p} out of range 0..{n - 1}")
            cleaned.append(p)
    if not roots:
        raise ValueError("joint_parents has no root (-1)")
    root = roots[0]
    for extra in roots[1:]:          # 포레스트 → 추가 루트는 첫 루트에 붙인다
        cleaned[extra] = root
    children = [[] for _ in range(n)]
    for j in range(n):
        if j == root:
            continue
        children[cleaned[j]].append(j)
    order = []
    stack = [root]
    while stack:
        j = stack.pop()
        order.append(j)
        for c in reversed(children[j]):
            stack.append(c)
    if len(order) != n:
        raise ValueError("joint_parents has a cycle or unreachable joints")
    return root, cleaned, children, order


def _bvh_name(name):
    text = str(name).strip() or "joint"
    return "_".join(text.split())


# ------------------------------------------------------------------ export
def export_bvh_info(track, *, camera_convention="physical", root_offset=None,
                    scale=DEFAULT_SCALE, rest_frame=0):
    """gnm-pose-track/1 → BVH 텍스트와 메타데이터 dict.

    camera_convention: "physical"(기본, 좌우 비반전) | "legacy" — `pose_sheet.to_choreo_point`.
    root_offset: choreo 월드 미터 [dx, dy, dz] (또는 None) — 전 프레임 루트 위치에 더한다.
    scale: 미터 → BVH 단위 배율(기본 100 = cm).
    rest_frame: BVH 레스트 포즈로 쓸 프레임 인덱스(기본 0).

    반환 dict:
      bvh               BVH 전체 텍스트(str)
      rotation_source   "native_local_rotations"(트랙의 local_rotations_xyzw /
                        world_rotations_xyzw 를 직접 오일러로) |
                        "reconstructed_from_positions"(회전 채널 없는 예전 트랙 —
                        world_joints 위치에서 최단호(swing)로 복원, 트위스트 0)
      camera_convention, rest_frame, scale, frames, joints
    """
    conv = pose_sheet.check_camera_convention(camera_convention)
    names, parents, world, fps, total = pose_sheet._track_parts(track)
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) \
            or not math.isfinite(scale) or scale <= 0:
        raise ValueError(f"scale must be a positive finite number, got {scale!r}")
    scale = float(scale)
    if root_offset is None:
        off = (0.0, 0.0, 0.0)
    else:
        if not isinstance(root_offset, (list, tuple)) or len(root_offset) != 3:
            raise ValueError(f"root_offset must be [x, y, z] (m), got {root_offset!r}")
        vals = []
        for v in root_offset:
            if isinstance(v, bool) or not isinstance(v, (int, float)) \
                    or not math.isfinite(v):
                raise ValueError(f"root_offset must be 3 finite numbers, got {root_offset!r}")
            vals.append(float(v))
        off = tuple(vals)
    rest_frame = int(rest_frame)
    if not 0 <= rest_frame < total:
        raise IndexError(f"rest_frame {rest_frame} out of range 0..{total - 1}")

    n = len(names)
    root, cleaned, children, order = _build_hierarchy(parents)
    # choreo 월드(m) — physical/legacy 규약
    frames = [[pose_sheet.to_choreo_point(world[k][j], conv) for j in range(n)]
              for k in range(total)]
    rest = frames[rest_frame]
    offsets = [None] * n
    rest_dir = [None] * n
    offsets[root] = (0.0, 0.0, 0.0)
    for j in order:
        if j == root:
            continue
        p = cleaned[j]
        d = _vec_sub(rest[j], rest[p])
        offsets[j] = (d[0] * scale, d[1] * scale, d[2] * scale)
        length = _vec_norm(d)
        if length > 1e-9:
            rest_dir[j] = (d[0] / length, d[1] / length, d[2] / length)

    rot_frames = []
    native = _track_rotation_channels(track, names, root, cleaned, order, total)
    if native is not None:
        # 실제 로컬 회전 채널 → BVH 월드 회전 B_j(k) = M · W_j(k) · W_j(rest)^T · M^T,
        # BVH 로컬 회전 L_bvh_j = B_root (루트) 또는 B_p^T · B_j.
        rotation_source = ROTATION_SOURCE_NATIVE
        _local_all, world_all = native
        mirror = _CAMERA_MIRRORS[conv]
        rest_world_t = [_mat_transpose(world_all[rest_frame][j]) for j in range(n)]
        for k in range(total):
            pts = frames[k]
            b = [_mirror_rotation(mirror, _mat_mul(world_all[k][j], rest_world_t[j]))
                 for j in range(n)]
            rot = [(0.0, 0.0, 0.0)] * n
            for j in order:
                if j == root:
                    r_local = b[j]
                else:
                    r_local = _mat_mul(_mat_transpose(b[cleaned[j]]), b[j])
                rot[j] = _euler_zxy_deg(r_local)
            root_pos = tuple((pts[root][i] + off[i]) * scale for i in range(3))
            rot_frames.append((root_pos, rot))
    else:
        # 회전 채널 없는 예전 트랙 — 위치에서 최단호(swing)로 복원, 트위스트 0.
        rotation_source = ROTATION_SOURCE_RECONSTRUCTED
        for k in range(total):
            pts = frames[k]
            g = [None] * n
            rot = [(0.0, 0.0, 0.0)] * n
            for j in order:
                g_parent = _IDENTITY if j == root else g[cleaned[j]]
                # BVH: 자식 c 의 위치 = pos(j) + G_j · offset_c (G_j = 부모 누적 회전 · R_local_j)
                # → 자식 뼈 방향들로 R_local_j 를 푼다: R_local_j · rest_dir_c = G_parent^T · wdir(j→c)
                pairs = []
                gp_t = _mat_transpose(g_parent)
                for c in children[j]:
                    rd = rest_dir[c]
                    if rd is None:
                        continue
                    d = _vec_sub(pts[c], pts[j])
                    length = _vec_norm(d)
                    if length <= 1e-9:
                        continue
                    wdir = (d[0] / length, d[1] / length, d[2] / length)
                    pairs.append((rd, _mat_vec(gp_t, wdir)))
                r_local = _solve_local_rotation(pairs)
                g[j] = _mat_mul(g_parent, r_local)
                rot[j] = _euler_zxy_deg(r_local)
            root_pos = tuple((pts[root][i] + off[i]) * scale for i in range(3))
            rot_frames.append((root_pos, rot))

    lines = ["HIERARCHY"]

    def emit(j, depth):
        ind = "  " * depth
        if j == root:
            lines.append(f"{ind}ROOT {_bvh_name(names[j])}")
        else:
            lines.append(f"{ind}JOINT {_bvh_name(names[j])}")
        lines.append(f"{ind}{{")
        if j == root:
            lines.append(f"{ind}  OFFSET 0.000000 0.000000 0.000000")
            lines.append(f"{ind}  CHANNELS 6 Xposition Yposition Zposition {CHANNEL_STRING}")
        else:
            o = offsets[j]
            lines.append(f"{ind}  OFFSET {_fmt(o[0], 6)} {_fmt(o[1], 6)} {_fmt(o[2], 6)}")
            lines.append(f"{ind}  CHANNELS 3 {CHANNEL_STRING}")
        for c in children[j]:
            emit(c, depth + 1)
        lines.append(f"{ind}}}")

    emit(root, 0)
    lines.append("MOTION")
    lines.append(f"Frames: {total}")
    lines.append(f"Frame Time: {_fmt(1.0 / fps, 7)}")
    for root_pos, rot in rot_frames:
        vals = [_fmt(root_pos[0], 6), _fmt(root_pos[1], 6), _fmt(root_pos[2], 6)]
        rz, rx, ry = rot[root]
        vals += [_fmt(rz, 4), _fmt(rx, 4), _fmt(ry, 4)]
        for j in order[1:]:
            rz, rx, ry = rot[j]
            vals += [_fmt(rz, 4), _fmt(rx, 4), _fmt(ry, 4)]
        lines.append(" ".join(vals))
    return {
        "bvh": "\n".join(lines) + "\n",
        "rotation_source": rotation_source,
        "camera_convention": conv,
        "rest_frame": rest_frame,
        "scale": scale,
        "frames": total,
        "joints": n,
    }


def export_bvh(track, *, camera_convention="physical", root_offset=None,
               scale=DEFAULT_SCALE, rest_frame=0):
    """gnm-pose-track/1 → BVH 텍스트(str).

    트랙에 `local_rotations_xyzw`/`world_rotations_xyzw` 가 있으면 그 실제 로컬 회전을
    그대로 오일러로 옮기고(트위스트 보존), 없으면 world_joints 위치에서 최단호(swing)로
    복원한다(트위스트 0). 어느 모드인지는 `export_bvh_info()["rotation_source"]` 또는
    `track_rotation_source(track)` 로 확인한다.
    """
    return export_bvh_info(track, camera_convention=camera_convention,
                           root_offset=root_offset, scale=scale,
                           rest_frame=rest_frame)["bvh"]


def track_rotation_source(track):
    """이 트랙이 BVH 회전 채널을 어디서 얻는지: "native_local_rotations" |
    "reconstructed_from_positions". 형식이 깨진 회전 채널은 ValueError."""
    names, parents, _world, _fps, total = pose_sheet._track_parts(track)
    root, cleaned, _children, order = _build_hierarchy(parents)
    native = _track_rotation_channels(track, names, root, cleaned, order, total)
    return ROTATION_SOURCE_RECONSTRUCTED if native is None else ROTATION_SOURCE_NATIVE


def write_bvh(track, out_path, *, camera_convention="physical", root_offset=None,
              scale=DEFAULT_SCALE, rest_frame=0, info=None):
    """`export_bvh` 결과를 UTF-8 텍스트 파일로 저장하고 out_path(str) 반환.

    info: dict 를 주면 `export_bvh_info` 의 메타데이터(rotation_source 등, bvh 텍스트
    제외)로 채운다 — previz_bundle 매니페스트용.
    """
    if info is not None and not isinstance(info, dict):
        raise TypeError(f"info must be a dict or None, got {type(info).__name__}")
    meta = export_bvh_info(track, camera_convention=camera_convention,
                           root_offset=root_offset, scale=scale, rest_frame=rest_frame)
    text = meta.pop("bvh")
    parent = os.path.dirname(os.path.abspath(str(out_path)))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    if info is not None:
        info.update(meta)
    return str(out_path)
