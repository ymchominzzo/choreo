#!/usr/bin/env python3
"""gnm_bridge — google/GNM Body 관절 FK → gnm-pose-track/1 (선택 모듈, 2026-12-22).

choreo 코어(engine·motion_chain·prompt_compile 등)는 표준 라이브러리만 쓴다.
이 모듈은 그 원칙 밖의 **선택 모듈**이다. numpy·google-gnm·모델 가중치가
설치된 환경에서만 동작하고, 없으면 설치 안내를 담은 ImportError 를 낸다.
모듈 import 자체는 numpy 없이도 된다 — 무거운 import 는 함수 안에서 한다.

연동 대상(외부, 선택): google/GNM(`github.com/google/GNM`, Apache-2.0)과
HF `google/gnm-v4` `v4_0/gnm_body.npz`(Apache-2.0, gated=false).
choreo 자체 라이선스(PolyForm Noncommercial 1.0.0)는 그대로다 — 이 모듈은
GNM 산출물을 소비하는 브리지이며 GNM 코드·가중치를 재배포하지 않는다.

파이프라인::

    rotations (T,64,3) bone_aligned axis-angle + translation (T,3) + identity (I,)
          │ fk_track()      ← numpy + google-gnm (이 모듈)
          ▼
    gnm-pose-track/1 JSON dict
      {schema, coordinate_frame, rotation_frame, fps, frames,
       joint_names, joint_parents, world_joints, local_angular_speeds,
       rotation_channels, local_rotations_xyzw, world_rotations_xyzw, links}
          ├─ motion_chain.link_peaks(track)  → {pelvis, shoulders, arm, blade_tip: t}
          │      → validate_motion_chain / compile_motion_chain (기존, stdlib)
          ├─ pose_sheet.project_track / render_*  → 2D nodes/edges + 포즈시트 PNG
          └─ previz_3d.export_bvh(track)  → BVH (로컬 회전 채널을 그대로 오일러로)

회전 채널(2026-12-24 추가, 선택 필드 — 기존 필드는 그대로다)::

    local_rotations_xyzw[T][J][4]  관절 로컬 회전 (부모 기준) 단위 쿼터니언 [x, y, z, w]
    world_rotations_xyzw[T][J][4]  관절 월드 회전 W_j = W_parent · R(local_j)

- 관례 이름 `world_aligned_local`: 로컬 회전행렬은 GNM 월드(레스트) 좌표축 기준이고
  `W_j = W_parent · R_local_j`, 루트는 `W_root = R_local_root`, 레스트 포즈(입력 회전 전부 0)
  에서 `W_j = I` 다. bone_aligned 입력 r_bone 은 FK 와 같은 식 `r_world = B_j r_bone` 으로
  옮긴 뒤 지수사상한다. 쿼터니언은 Hamilton `[x, y, z, w]`(glTF 순서), `R(q)` 는 같은 회전을
  벡터에 적용한다(q 와 −q 는 같은 회전).
- 위치만으로는 뼈축 둘레 **트위스트(roll)** 를 복원할 수 없다(같은 자식 위치를 만드는
  회전이 1자유도 남는다). 그래서 fk_track 이 실제 로컬 회전을 함께 내보낸다 — previz_3d 의
  BVH 는 이 채널이 있으면 그대로 쓰고, 없는 예전 트랙만 위치에서 최단호(swing)로 복원한다.
- 관절 한계값·물리 제약 클램프는 넣지 않는다(입력 회전을 그대로 보존한다).
- bone_aligned 에서 팔·다리 관절의 자식 뼈 방향은 로컬 축 2 와 나란하다(실측: left_arm·
  left_elbow·right_elbow·left_hand_middle_1 = ±e2). 따라서 로컬 축 2 둘레 회전이
  뼈축 비틀림(roll)이고, `world_axis_to_bone_aligned(sk, joint, local_axis_world_direction(sk, joint, 2), θ)`
  가 그 회전 벡터다.

설치 (NumPy-only, TensorFlow 불필요)::

    git clone https://github.com/google/GNM && pip install --no-deps ./GNM
    pip install numpy absl-py etils jaxtyping typing_extensions immutabledict scipy

  google-gnm 은 PyPI 에 없다. `pip install .` 는 TensorFlow 를 끌고 오므로
  `--no-deps` 로 설치한다. 모델은 첫 `load_full_model()` 이 HF 에서
  `v4_0/gnm_body.npz`(78.7MB)를 내려받는다(또는 `GNM_CACHE_DIR` 로 위치 지정).

스켈레톤만 필요하면 `load_skeleton()` 이 npz 에서 7키만 읽는다(0.74MB, ~0.02s).
전체 메시가 필요하면 `load_full_model()` / `posed_vertices()` (약 480MB RSS).

실측 함정(2026-12-22 타당성 리포트):
- GNM Body v4 `rotation_frame='bone_aligned'`: 관절 회전 벡터는 관절마다 다른
  뼈 프레임 기준이다. 월드(레스트) 축 `a`, 각도 `θ` 로 돌리려면
  `r_bone = B_j^T (θ a)` — `world_axis_to_bone_aligned()`.
- 루트 `hips` 회전은 자기 원점 기준이라 **루트 위치 속도는 항상 0** 이다.
  자식 관절의 월드 속도에는 부모 기여가 섞인다(엘보 로컬 회전 피크 0.27s 인데
  엘보 월드 위치 속도 피크는 0.117s). 그래서 운동 사슬 피크는 월드 좌표
  속도가 아니라 **자기 채널 로컬 각속도**(`local_angular_speeds`)로 뽑는다.
- GNM 은 정면 +z·인물 왼쪽 +x, choreo 카메라는 −z 에서 +z 를 본다(x 오른쪽·y 위).
  → `world_choreo = (-x_gnm, y_gnm, -z_gnm)` (`gnm_to_choreo_point()`).
"""

from __future__ import annotations

import dataclasses
import json
import math
import os
import zipfile
from pathlib import Path

__all__ = [
    "TRACK_SCHEMA", "SKELETON_KEYS", "DEFAULT_BLADE_LENGTH_M",
    "DEFAULT_MODEL_FILE", "DEFAULT_VERSION_DIR",
    "Skeleton", "resolve_model_path", "load_skeleton", "skeleton_from_model",
    "load_full_model", "posed_vertices",
    "world_axis_to_bone_aligned", "bone_aligned_to_world_aligned",
    "world_aligned_to_bone_aligned", "local_axis_world_direction",
    "local_world_rotation_matrices",
    "rotation_matrices_to_quaternions", "quaternions_to_rotation_matrices",
    "ROTATION_CHANNEL_CONVENTION",
    "gnm_to_choreo_point", "gnm_to_choreo_points", "gnm_to_choreo_array",
    "choreo_to_gnm_point", "choreo_to_gnm_points",
    "local_angular_speeds", "default_links", "fk_track",
    "load_track", "save_track",
]

TRACK_SCHEMA = "gnm-pose-track/1"

# 회전 채널 관례 이름 — `local_rotations_xyzw`/`world_rotations_xyzw` 의 의미.
# world_aligned_local: W_j = W_parent · R(local_j) (루트 W_root = R(local_root)),
# 회전행렬은 GNM 월드(레스트) 축 기준, 쿼터니언은 [x, y, z, w] 단위 쿼터니언.
ROTATION_CHANNEL_CONVENTION = "world_aligned_local"

# gnm_body.npz 에서 스켈레톤 FK 에 필요한 7키 (0.74MB). 전체 npz 는 78.7MB 이고
# 압축 해제 시 372.6MB(vertex_identity_basis·expression_basis 가 대부분)다.
SKELETON_KEYS = (
    "template_joint_positions",               # (64, 3)
    "joint_identity_basis",                   # (352, 64, 3)
    "joint_parent_indices",                   # (64,)  root = -1
    "joint_names",                            # (64,)  str
    "bone_aligned_template_joint_orientations",  # (64, 3, 3)  B_j
    "skeletal_pca_mapping",                   # (61, 61)
    "template_vertex_positions",              # (37105, 3)
)
_META_KEYS = ("version", "variant", "rotation_frame")  # 100B 미만 메타

DEFAULT_MODEL_FILE = "gnm_body.npz"
DEFAULT_VERSION_DIR = "v4_0"
DEFAULT_BLADE_LENGTH_M = 0.9   # 가상 칼끝 거리(가정값, m) — 보고서 프로토타입과 동일

NUMPY_MISSING_MESSAGE = (
    "gnm_bridge 는 NumPy 가 필요합니다(선택 의존성).\n"
    "  pip install numpy\n"
    "choreo 코어 모듈은 표준 라이브러리만으로 계속 동작합니다. "
    "GNM 브리지가 필요 없으면 gnm_bridge 를 import 하지 않으면 됩니다."
)
GNM_MISSING_MESSAGE = (
    "gnm_bridge FK 에는 google-gnm(선택, Apache-2.0)이 필요합니다.\n"
    "  git clone https://github.com/google/GNM && pip install --no-deps ./GNM\n"
    "  pip install numpy absl-py etils jaxtyping typing_extensions immutabledict scipy\n"
    "google-gnm 은 PyPI 에 없고, `pip install .` 는 TensorFlow 를 끌고 오므로 "
    "--no-deps 로 설치하세요. 모델 가중치: HF google/gnm-v4 v4_0/gnm_body.npz "
    "(Apache-2.0, gated=false)."
)


# ------------------------------------------------------------------ lazy imports

def _require_numpy():
    try:
        import numpy as np
    except ImportError as exc:  # noqa: TRY003
        raise ImportError(NUMPY_MISSING_MESSAGE) from exc
    return np


def _require_gnm_common():
    try:
        from gnm.shape import gnm_common
    except ImportError as exc:  # noqa: TRY003
        raise ImportError(GNM_MISSING_MESSAGE) from exc
    return gnm_common


def _is_positive_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and value > 0)


# ------------------------------------------------------- coordinate transform

def gnm_to_choreo_point(point):
    """GNM 월드(x=인물 왼쪽, y=위, z=정면) → choreo 월드(x=화면 오른쪽, y=위, z=카메라에서 멀어짐).

    180° 요 회전 `(-x, y, -z)`. choreo 기본 카메라(0, 2, −20)는 −z 에서 +z 를
    보고 engine.project() 는 +x 를 화면 오른쪽으로 둔다(x=화면 오른쪽, 작은 z 가
    카메라 앞). 그래서 GNM 정면(+z)이 카메라 쪽(−z)을 향하고, 인물 왼손(+x)은
    choreo −x → 화면 왼쪽에 온다 — choreo 기존 월드 규약과 같은 좌우다.
    미터·y-up 그대로다.
    """
    return (-float(point[0]), float(point[1]), -float(point[2]))


def gnm_to_choreo_points(points):
    """`gnm_to_choreo_point` 를 점 목록에 적용한다(stdlib, JSON 좌표용)."""
    return [gnm_to_choreo_point(p) for p in points]


def choreo_to_gnm_point(point):
    """choreo 월드 → GNM 월드(180° 요 회전은 자기 역함수)."""
    return (-float(point[0]), float(point[1]), -float(point[2]))


def choreo_to_gnm_points(points):
    """`choreo_to_gnm_point` 를 점 목록에 적용한다."""
    return [choreo_to_gnm_point(p) for p in points]


def gnm_to_choreo_array(points):
    """벡터화 gnm→choreo: NumPy 배열 (..., 3) → (..., 3). numpy 필요."""
    np = _require_numpy()
    arr = np.asarray(points, dtype=np.float64)
    if arr.ndim < 1 or arr.shape[-1] != 3:
        raise ValueError(f"points must have shape (..., 3), got {arr.shape}")
    return np.stack([-arr[..., 0], arr[..., 1], -arr[..., 2]], axis=-1)


# ------------------------------------------------------------------ skeleton

@dataclasses.dataclass(frozen=True, eq=False)
class Skeleton:
    """GNM Body 스켈레톤 데이터(관절 64개 + identity 기저 + 본 정렬 행렬 B_j).

    `load_skeleton()` 은 npz 부분 로드로, `skeleton_from_model()` 은 전체 GNM
    모델을 감싸 만든다. 배열 속성은 numpy 배열이다(이 객체는 numpy 환경 전용).
    """
    joint_names: tuple
    joint_parents: tuple
    template_joint_positions: object
    joint_identity_basis: object
    bone_orientations: object
    skeletal_pca_mapping: object = None
    template_vertex_positions: object = None
    rotation_frame: str = "bone_aligned"
    version: str = ""
    variant: str = ""
    source: str = ""

    # ---- lookups
    @property
    def num_joints(self):
        return len(self.joint_names)

    @property
    def identity_dim(self):
        return int(self.joint_identity_basis.shape[0])

    def index(self, joint):
        """관절 이름(str) 또는 인덱스(int) → 인덱스."""
        if isinstance(joint, bool):
            raise TypeError(f"joint must be a name or an index, got {joint!r}")
        if isinstance(joint, int):
            if not 0 <= joint < self.num_joints:
                raise IndexError(f"joint index {joint} out of range 0..{self.num_joints - 1}")
            return joint
        name = str(joint)
        try:
            return self.joint_names.index(name)
        except ValueError as exc:
            raise KeyError(
                f"unknown GNM joint '{name}'; known: {list(self.joint_names)}") from exc

    # ---- axis / frame conversion (bone_aligned ↔ world_aligned)
    def local_axis_world_direction(self, joint, local_axis=2):
        """bone_aligned 로컬 축 k 가 쉬는 자세에서 가리키는 월드 방향 = B_j[:, k]."""
        np = _require_numpy()
        B = np.asarray(self.bone_orientations[self.index(joint)], dtype=np.float64)
        if B.shape != (3, 3):
            raise ValueError(f"bone orientation for joint must be (3, 3), got {B.shape}")
        k = int(local_axis)
        if not 0 <= k < 3:
            raise ValueError(f"local_axis must be 0..2, got {local_axis}")
        return B[:, k].copy()

    def world_axis_to_bone_aligned(self, joint, world_axis, angle_rad):
        """월드(레스트) 축 `a` 로 `angle_rad` 회전하는 bone_aligned 벡터: r_bone = B_j^T (θ a).

        GNM 은 r_world = B_j @ r_bone 이므로, 월드 축 회전 벡터 w = θ·â 를
        `B_j^T w` 로 옮기면 된다. 반환은 (3,) float64 배열.
        """
        np = _require_numpy()
        a = np.asarray(world_axis, dtype=np.float64).reshape(-1)
        if a.shape != (3,):
            raise ValueError(f"world_axis must be 3 numbers, got {world_axis!r}")
        norm = float(np.linalg.norm(a))
        if norm < 1e-12:
            raise ValueError("world_axis must be non-zero")
        theta = float(angle_rad)
        if not math.isfinite(theta):
            raise ValueError(f"angle_rad must be finite, got {angle_rad!r}")
        B = np.asarray(self.bone_orientations[self.index(joint)], dtype=np.float64)
        return B.T @ (theta * a / norm)

    def bone_axis_to_world_aligned(self, joint, rotation_bone):
        """bone_aligned 회전 벡터 → world_aligned 회전 벡터: r_world = B_j @ r_bone."""
        np = _require_numpy()
        r = np.asarray(rotation_bone, dtype=np.float64).reshape(-1)
        if r.shape != (3,):
            raise ValueError(f"rotation_bone must be 3 numbers, got {rotation_bone!r}")
        B = np.asarray(self.bone_orientations[self.index(joint)], dtype=np.float64)
        return B @ r

    def bone_aligned_to_world_rotations(self, rotations):
        """(..., J, 3) bone_aligned → world_aligned: r_world_j = B_j @ r_bone_j.

        google-gnm `GNM.bone_aligned_to_world_aligned_rotations` 와 같은 식
        (`einsum('jmn,...jn->...jm', B, r)`)이다.
        """
        np = _require_numpy()
        R = np.asarray(rotations, dtype=np.float64)
        if R.ndim < 2 or R.shape[-2:] != (self.num_joints, 3):
            raise ValueError(
                f"rotations must have shape (..., {self.num_joints}, 3), got {R.shape}")
        B = np.asarray(self.bone_orientations, dtype=np.float64)
        return np.einsum("jmn,...jn->...jm", B, R)

    def world_aligned_to_bone_aligned_rotations(self, rotations):
        """(..., J, 3) world_aligned → bone_aligned: r_bone_j = B_j^T r_world_j."""
        np = _require_numpy()
        R = np.asarray(rotations, dtype=np.float64)
        if R.ndim < 2 or R.shape[-2:] != (self.num_joints, 3):
            raise ValueError(
                f"rotations must have shape (..., {self.num_joints}, 3), got {R.shape}")
        B = np.asarray(self.bone_orientations, dtype=np.float64)
        return np.einsum("jnm,...jn->...jm", B, R)

    # ---- forward kinematics
    def bind_joints(self, identity=None):
        """identity(없으면 템플릿)로 스케일된 바인드 포즈 관절 (64, 3)."""
        np = _require_numpy()
        gnm_common = _require_gnm_common()
        idn = None if identity is None else np.asarray(identity, dtype=np.float32)
        if idn is not None and idn.shape != (self.identity_dim,):
            raise ValueError(
                f"identity must have shape ({self.identity_dim},), got {idn.shape}")
        return gnm_common.joint_positions_bind_pose(
            idn, self.template_joint_positions, self.joint_identity_basis)

    def fk_transforms(self, rotations, identity=None, translation=None):
        """FK 월드 변환 (..., 64, 4, 4). `[..., :3, 3]` 이 월드 관절 좌표."""
        np = _require_numpy()
        gnm_common = _require_gnm_common()
        R = np.asarray(rotations, dtype=np.float32)
        if R.ndim < 2 or R.shape[-2:] != (self.num_joints, 3):
            raise ValueError(
                f"rotations must have shape (..., {self.num_joints}, 3), got {R.shape}")
        if not np.isfinite(R).all():
            raise ValueError("rotations must be finite numbers")
        if self.rotation_frame == "bone_aligned":
            R = self.bone_aligned_to_world_rotations(R).astype(np.float32)
        bind = self.bind_joints(identity)                          # (J, 3)
        batch = R.shape[:-2]
        joints = np.broadcast_to(bind, batch + (self.num_joints, 3))
        if translation is None:
            trans = np.zeros(batch + (3,), dtype=np.float32)
        else:
            trans = np.asarray(translation, dtype=np.float32)
            if trans.shape != batch + (3,):
                raise ValueError(
                    f"translation must have shape {batch + (3,)}, got {trans.shape}")
            if not np.isfinite(trans).all():
                raise ValueError("translation must be finite numbers")
        return gnm_common.joint_transforms_world(
            joints, R, trans, list(self.joint_parents))

    def fk_world_joints(self, rotations, identity=None, translation=None):
        """FK 월드 관절 좌표 (..., 64, 3) — GNM 월드(+x 왼쪽·+y 위·+z 정면), m."""
        return self.fk_transforms(rotations, identity, translation)[..., :3, 3]


# ---------------------------------------------------------------- model files

def resolve_model_path(path=None, cache_dir=None, *,
                       filename=DEFAULT_MODEL_FILE,
                       version_dir=DEFAULT_VERSION_DIR):
    """`gnm_body.npz` 경로 찾기. path(파일/디렉터리) → cache_dir → GNM_CACHE_DIR
    → `~/.cache/gnm/models/v4_0/gnm_body.npz` 순. 없으면 FileNotFoundError."""
    explicit = []
    if path is not None:
        p = Path(path).expanduser()
        if p.is_dir():
            explicit += [p / filename, p / version_dir / filename]
        else:
            explicit.append(p)
    candidates = list(explicit)
    if cache_dir is not None:
        c = Path(cache_dir).expanduser()
        candidates += [c / version_dir / filename, c / filename]
    env = os.environ.get("GNM_CACHE_DIR")
    if env:
        e = Path(env).expanduser()
        candidates += [e / version_dir / filename, e / filename,
                       e / "models" / version_dir / filename]
    candidates.append(Path.home() / ".cache" / "gnm" / "models" / version_dir / filename)
    for c in candidates:
        if c.is_file():
            return str(c)
    looked = ", ".join(str(c) for c in candidates)
    if explicit:
        raise FileNotFoundError(
            f"GNM body model not found at '{path}' (looked: {looked}). "
            f"Fetch '{version_dir}/{filename}' from HF google/gnm-v4 "
            "(Apache-2.0) so that it sits at <cache_dir>/v4_0/gnm_body.npz, "
            "or pass path= to the npz file.")
    raise FileNotFoundError(
        f"GNM body model '{filename}' not found (looked: {looked}). "
        "Download it once with google-gnm "
        "(GNM.from_remote(version=GNMMajorVersion.V4, variant=GNMVariant.BODY, "
        "cache_dir=...)), or fetch "
        f"https://huggingface.co/google/gnm-v4/resolve/main/{version_dir}/{filename} "
        "(Apache-2.0), then set GNM_CACHE_DIR / pass cache_dir= or path=.")


def load_skeleton(path=None, cache_dir=None):
    """gnm_body.npz 에서 스켈레톤 7키만 읽어 `Skeleton` 을 만든다(0.74MB, ~0.02s).

    npz 를 통째로 `np.load` 하지 않고 zipfile 로 해당 `.npy` 멤버만 읽는다.
    전체 모델(78.7MB, 압축 해제 372.6MB)이 필요하면 `load_full_model()`.
    numpy 가 없으면 ImportError. google-gnm 은 FK 를 부를 때만 필요하다.
    """
    np = _require_numpy()
    model_path = resolve_model_path(path, cache_dir)
    arrays, meta = {}, {}
    try:
        with zipfile.ZipFile(model_path) as zf:
            members = set(zf.namelist())

            def read_member(key):
                member = key + ".npy"
                if member not in members:
                    raise ValueError(
                        f"{model_path}: missing '{key}' — not a GNM body npz "
                        f"(expected keys {list(SKELETON_KEYS)})")
                with zf.open(member) as fh:
                    return np.lib.format.read_array(fh)

            for key in SKELETON_KEYS:
                arrays[key] = read_member(key)
            for key in _META_KEYS:
                if key + ".npy" in members:
                    meta[key] = str(read_member(key))
    except zipfile.BadZipFile as exc:
        raise ValueError(f"{model_path} is not a GNM npz archive") from exc
    names = tuple(str(n) for n in arrays["joint_names"])
    parents = tuple(int(p) for p in arrays["joint_parent_indices"])
    if len(names) != len(parents):
        raise ValueError(
            f"joint_names ({len(names)}) and joint_parent_indices ({len(parents)}) differ")
    B = arrays["bone_aligned_template_joint_orientations"]
    if tuple(B.shape) != (len(names), 3, 3):
        raise ValueError(
            f"bone_aligned_template_joint_orientations shape {B.shape} != ({len(names)}, 3, 3)")
    return Skeleton(
        joint_names=names, joint_parents=parents,
        template_joint_positions=arrays["template_joint_positions"],
        joint_identity_basis=arrays["joint_identity_basis"],
        bone_orientations=B,
        skeletal_pca_mapping=arrays["skeletal_pca_mapping"],
        template_vertex_positions=arrays["template_vertex_positions"],
        rotation_frame=meta.get("rotation_frame", "bone_aligned"),
        version=meta.get("version", ""), variant=meta.get("variant", ""),
        source=model_path)


def skeleton_from_model(model, source=""):
    """전체 google-gnm GNM 모델(gnm_numpy.GNM 등)을 `Skeleton` 으로 감싼다."""
    np = _require_numpy()
    names = tuple(str(n) for n in model.joint_names)
    parents = tuple(int(p) for p in np.asarray(model.joint_parent_indices).reshape(-1))
    return Skeleton(
        joint_names=names, joint_parents=parents,
        template_joint_positions=np.asarray(model.template_joint_positions),
        joint_identity_basis=np.asarray(model.joint_identity_basis),
        bone_orientations=np.asarray(model.bone_aligned_template_joint_orientations),
        skeletal_pca_mapping=getattr(model, "skeletal_pca_mapping", None),
        template_vertex_positions=getattr(model, "template_vertex_positions", None),
        rotation_frame=str(getattr(model, "rotation_frame", "bone_aligned")),
        version=str(getattr(model, "version", "")),
        variant=str(getattr(model, "variant", "")),
        source=source)


def _as_skeleton(obj):
    if isinstance(obj, Skeleton):
        return obj
    if hasattr(obj, "joint_names") and hasattr(obj, "joint_transforms_world"):
        return skeleton_from_model(obj)
    raise TypeError(
        "expected a gnm_bridge.Skeleton (load_skeleton) or a google-gnm GNM "
        f"model, got {type(obj).__name__}")


def load_full_model(path=None, cache_dir=None):
    """전체 GNM body 모델(관절 + 37,105 정점 메시) — `gnm_numpy.GNM` (선택).

    캐시된 `gnm_body.npz` 가 있으면 `GNM.from_custom_file()` 로 읽고(1.6~1.9s,
    약 480MB RSS), 없으면 `GNM.from_remote()` 로 HF google/gnm-v4 에서
    v4_0/gnm_body.npz(78.7MB, Apache-2.0)를 내려받는다. `path` 를 명시했는데
    파일이 없으면 FileNotFoundError.
    """
    try:
        from gnm.shape import gnm_numpy
    except ImportError as exc:  # noqa: TRY003
        raise ImportError(GNM_MISSING_MESSAGE) from exc
    try:
        found = resolve_model_path(path, cache_dir)
    except FileNotFoundError:
        if path is not None:
            raise
        return gnm_numpy.GNM.from_remote(
            version=gnm_numpy.GNMMajorVersion.V4,
            variant=gnm_numpy.GNMVariant.BODY,
            cache_dir=cache_dir)
    return gnm_numpy.GNM.from_custom_file(found)


def posed_vertices(model, rotations, *, identity=None, expression=None,
                   translation=None):
    """전체 메시 정점 좌표 (..., 37105, 3) (GNM 월드, m) — 포즈시트 실루엣용.

    model: `load_full_model()` 이 돌려준 대형 메시 모델. rotations 는 모델의
    rotation_frame(gnm_body v4 는 bone_aligned) 기준 axis-angle.
    """
    np = _require_numpy()
    R = None if rotations is None else np.asarray(rotations, dtype=np.float32)
    idn = None if identity is None else np.asarray(identity, dtype=np.float32)
    expr = None if expression is None else np.asarray(expression, dtype=np.float32)
    trans = None if translation is None else np.asarray(translation, dtype=np.float32)
    return np.asarray(model(identity=idn, expression=expr, rotations=R,
                            translation=trans))


# ---------------------------------------------------- module-level axis helpers

def local_axis_world_direction(skeleton, joint, local_axis=2):
    """`Skeleton.local_axis_world_direction` — B_j[:, k] (월드 레스트 방향)."""
    return _as_skeleton(skeleton).local_axis_world_direction(joint, local_axis)


def world_axis_to_bone_aligned(skeleton, joint, world_axis, angle_rad):
    """`Skeleton.world_axis_to_bone_aligned` — r_bone = B_j^T (θ â)."""
    return _as_skeleton(skeleton).world_axis_to_bone_aligned(
        joint, world_axis, angle_rad)


def bone_aligned_to_world_aligned(skeleton, rotations):
    """`Skeleton.bone_aligned_to_world_rotations` — r_world = B @ r_bone."""
    return _as_skeleton(skeleton).bone_aligned_to_world_rotations(rotations)


def world_aligned_to_bone_aligned(skeleton, rotations):
    """`Skeleton.world_aligned_to_bone_aligned_rotations` — r_bone = B^T r_world."""
    return _as_skeleton(skeleton).world_aligned_to_bone_aligned_rotations(rotations)


# --------------------------------------------------------- rotation channels
def local_world_rotation_matrices(skeleton, rotations):
    """입력 회전 (…, J, 3) axis-angle → (local, world) 회전행렬 (…, J, 3, 3) float64.

    FK(`Skeleton.fk_transforms`) 와 같은 식을 쓴다: bone_aligned 입력이면 먼저
    `r_world = B_j r_bone` 으로 옮기고 지수사상한다. `world[j] = W_parent · local[j]`
    (루트는 `local[0] = world[0]`), 모든 로컬 회전이 0 이면 `world[j] = I` 다.
    관절 한계·클램프 없이 입력 회전을 그대로 반영한다.
    """
    np = _require_numpy()
    gnm_common = _require_gnm_common()
    sk = _as_skeleton(skeleton)
    R = np.asarray(rotations, dtype=np.float64)
    if R.ndim < 2 or R.shape[-2:] != (sk.num_joints, 3):
        raise ValueError(
            f"rotations must have shape (..., {sk.num_joints}, 3), got {R.shape}")
    if not np.isfinite(R).all():
        raise ValueError("rotations must be finite numbers")
    if sk.rotation_frame == "bone_aligned":
        R = sk.bone_aligned_to_world_rotations(R)
    local = np.asarray(gnm_common.axis_angle_to_rotation_matrix(R), dtype=np.float64)
    world = np.empty_like(local)
    for j in range(sk.num_joints):
        p = int(sk.joint_parents[j])
        if j == 0 or p < 0:
            world[..., j, :, :] = local[..., j, :, :]
        else:
            world[..., j, :, :] = world[..., p, :, :] @ local[..., j, :, :]
    return local, world


def rotation_matrices_to_quaternions(matrices):
    """(…, 3, 3) 회전행렬 → 단위 쿼터니언 (…, 4) `[x, y, z, w]` (Hamilton, glTF 순서).

    Shepperd 방법(대각합/대각 최댓값으로 분기)으로 수치 안정하게 계산하고, 마지막에
    정규화한다. `quaternions_to_rotation_matrices` 의 역이다(q 와 −q 는 같은 회전).
    """
    np = _require_numpy()
    m = np.asarray(matrices, dtype=np.float64)
    if m.ndim < 2 or m.shape[-2:] != (3, 3):
        raise ValueError(f"matrices must have shape (..., 3, 3), got {m.shape}")
    shape = m.shape[:-2]
    flat = m.reshape(-1, 3, 3)
    out = np.empty((flat.shape[0], 4), dtype=np.float64)
    for i in range(flat.shape[0]):
        a = flat[i]
        t = a[0, 0] + a[1, 1] + a[2, 2]
        if t > 0.0:
            s = math.sqrt(t + 1.0) * 2.0                      # s = 4w
            w = 0.25 * s
            x = (a[2, 1] - a[1, 2]) / s
            y = (a[0, 2] - a[2, 0]) / s
            z = (a[1, 0] - a[0, 1]) / s
        elif a[0, 0] >= a[1, 1] and a[0, 0] >= a[2, 2]:
            s = math.sqrt(1.0 + a[0, 0] - a[1, 1] - a[2, 2]) * 2.0   # s = 4x
            w = (a[2, 1] - a[1, 2]) / s
            x = 0.25 * s
            y = (a[0, 1] + a[1, 0]) / s
            z = (a[0, 2] + a[2, 0]) / s
        elif a[1, 1] >= a[2, 2]:
            s = math.sqrt(1.0 + a[1, 1] - a[0, 0] - a[2, 2]) * 2.0   # s = 4y
            w = (a[0, 2] - a[2, 0]) / s
            x = (a[0, 1] + a[1, 0]) / s
            y = 0.25 * s
            z = (a[1, 2] + a[2, 1]) / s
        else:
            s = math.sqrt(1.0 + a[2, 2] - a[0, 0] - a[1, 1]) * 2.0   # s = 4z
            w = (a[1, 0] - a[0, 1]) / s
            x = (a[0, 2] + a[2, 0]) / s
            y = (a[1, 2] + a[2, 1]) / s
            z = 0.25 * s
        n = math.sqrt(x * x + y * y + z * z + w * w)
        if n < 1e-12:
            out[i] = (0.0, 0.0, 0.0, 1.0)
        else:
            out[i] = (x / n, y / n, z / n, w / n)
    return out.reshape(shape + (4,))


def quaternions_to_rotation_matrices(quaternions):
    """(…, 4) 쿼터니언 `[x, y, z, w]` → (…, 3, 3) 회전행렬 (정규화 후 계산)."""
    np = _require_numpy()
    q = np.asarray(quaternions, dtype=np.float64)
    if q.ndim < 1 or q.shape[-1] != 4:
        raise ValueError(f"quaternions must have shape (..., 4), got {q.shape}")
    if not np.isfinite(q).all():
        raise ValueError("quaternions must be finite numbers")
    norm = np.linalg.norm(q, axis=-1, keepdims=True)
    if (norm < 1e-12).any():
        raise ValueError("quaternion has zero norm")
    q = q / norm
    x = q[..., 0]
    y = q[..., 1]
    z = q[..., 2]
    w = q[..., 3]
    row0 = np.stack([1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w),
                     2.0 * (x * z + y * w)], axis=-1)
    row1 = np.stack([2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z),
                     2.0 * (y * z - x * w)], axis=-1)
    row2 = np.stack([2.0 * (x * z - y * w), 2.0 * (y * z + x * w),
                     1.0 - 2.0 * (x * x + y * y)], axis=-1)
    return np.stack([row0, row1, row2], axis=-2)


# ------------------------------------------------------------- angular speed

def local_angular_speeds(rotations, fps):
    """자기 채널 로컬 각속도 (T, 64) rad/s.

    관절 j 의 입력 회전 벡터 r_j(t)(axis-angle, bone_aligned 또는 world_aligned —
    켤레 변환이라 각도는 불변)가 만드는 로컬 회전행렬 R_j(t) 의 이웃 프레임 간
    측지 각(geodesic angle) / Δt. 내부 프레임은 중심차분
    `angle(R_{k-1}^T R_{k+1}) / (2/fps)`, 양끝은 한쪽차분.

    부모 회전·루트 위치는 들어가지 않는다 — 월드 위치 속도와 달리 관절 자체
    채널의 회전 속도만 본다. 경계에서 `arctan2` 로 계산해 소각 정밀도 손실이 없다.
    """
    np = _require_numpy()
    gnm_common = _require_gnm_common()
    R = np.asarray(rotations, dtype=np.float32)
    if R.ndim < 3 or R.shape[-1] != 3:
        raise ValueError(f"rotations must have shape (T, J, 3), got {R.shape}")
    if not _is_positive_number(fps):
        raise ValueError(f"fps must be a positive number, got {fps!r}")
    if not np.isfinite(R).all():
        raise ValueError("rotations must be finite numbers")
    T = R.shape[0]
    speeds = np.zeros(R.shape[:-1], dtype=np.float64)
    if T < 2:
        return speeds
    M = np.asarray(gnm_common.axis_angle_to_rotation_matrix(R), dtype=np.float64)
    dt = 1.0 / float(fps)

    def angle(A, B):
        # rel = A^T B ∈ SO(3); θ = atan2(||vee(rel - rel^T)||/2, (tr(rel)-1)/2)
        rel = np.einsum("...ij,...ik->...jk", A, B)
        tr = rel[..., 0, 0] + rel[..., 1, 1] + rel[..., 2, 2]
        vee = 0.5 * np.stack([
            rel[..., 2, 1] - rel[..., 1, 2],
            rel[..., 0, 2] - rel[..., 2, 0],
            rel[..., 1, 0] - rel[..., 0, 1]], axis=-1)
        return np.arctan2(np.linalg.norm(vee, axis=-1), 0.5 * (tr - 1.0))

    speeds[0] = angle(M[0], M[1]) / dt
    speeds[-1] = angle(M[-2], M[-1]) / dt
    if T > 2:
        speeds[1:-1] = angle(M[:-2], M[2:]) / (2.0 * dt)
    return np.clip(speeds, 0.0, None)


# ------------------------------------------------------------------- links

def default_links(side="left", blade_length_m=DEFAULT_BLADE_LENGTH_M, blade_aim=None):
    """choreo 운동 사슬 4링크 → GNM 채널 관절 + 월드 대표점 규칙.

    - `channels`: 그 링크의 정점 시각을 재는 **자기 채널 로컬 각속도** 관절들.
      링크 신호 = 채널 각속도의 직교 합 sqrt(Σ s_c²). (link_peaks 가 계산)
    - `point`: 링크를 대표하는 GNM 월드 점(포즈시트·검사용).
      - pelvis: hips 관절 위치(루트).
      - shoulders: 양 어깨 관절의 중점.
      - arm: `{side}_elbow` 관절 위치.
      - blade_tip: 가상 칼끝 = hand + blade_length_m × unit(aim − hand)
        (GNM 에 무기가 없다 — 그립·칼날 길이는 선언값, 기본 0.9m 가정).
    """
    if side not in ("left", "right"):
        raise ValueError(f"side must be 'left' or 'right', got {side!r}")
    if not _is_positive_number(blade_length_m):
        raise ValueError(f"blade_length_m must be positive, got {blade_length_m!r}")
    hand = f"{side}_hand"
    aim = blade_aim or f"{side}_hand_middle_1"
    return {
        "pelvis": {
            "channels": ["hips"],
            "point": {"kind": "joint", "joint": "hips"},
        },
        "shoulders": {
            "channels": ["left_shoulder", "right_shoulder"],
            "point": {"kind": "midpoint",
                      "joints": ["left_shoulder", "right_shoulder"]},
        },
        "arm": {
            "channels": [f"{side}_arm", f"{side}_elbow"],
            "point": {"kind": "joint", "joint": f"{side}_elbow"},
        },
        "blade_tip": {
            "channels": [hand],
            "point": {"kind": "blade_tip", "hand": hand, "aim": aim,
                      "length_m": float(blade_length_m)},
        },
    }


def _link_point(skeleton, world, point):
    """월드 관절 (T, J, 3) → 링크 대표점 (T, 3) (GNM 월드)."""
    np = _require_numpy()
    point = dict(point or {})
    kind = point.get("kind", "joint")
    if kind == "joint":
        if "joint" not in point:
            raise ValueError(f"link point {point!r} needs 'joint'")
        return world[:, skeleton.index(point["joint"]), :]
    if kind == "midpoint":
        joints = point.get("joints")
        if not isinstance(joints, (list, tuple)) or not joints:
            raise ValueError(f"link point {point!r} needs 'joints' (non-empty list)")
        idxs = [skeleton.index(j) for j in joints]
        return world[:, idxs, :].mean(axis=1)
    if kind == "blade_tip":
        hand = world[:, skeleton.index(point["hand"]), :]
        aim_name = point.get("aim")
        if aim_name is None:
            raise ValueError(f"blade_tip point {point!r} needs 'aim'")
        aim = world[:, skeleton.index(aim_name), :]
        length = float(point.get("length_m", DEFAULT_BLADE_LENGTH_M))
        if not math.isfinite(length) or length < 0:
            raise ValueError(f"blade_tip length_m must be >= 0, got {length!r}")
        d = aim - hand
        norm = np.linalg.norm(d, axis=-1, keepdims=True)
        unit = np.divide(d, norm, out=np.zeros_like(d), where=norm > 1e-9)
        return hand + length * unit
    raise ValueError(
        f"unknown link point kind '{kind}' (expected joint/midpoint/blade_tip)")


def _build_links(skeleton, world, links):
    np = _require_numpy()
    out = {}
    for link, spec in links.items():
        if not isinstance(spec, dict):
            raise TypeError(f"links['{link}'] must be an object with channels/point")
        raw_channels = spec.get("channels")
        if isinstance(raw_channels, (str, int)) and not isinstance(raw_channels, bool):
            raw_channels = [raw_channels]
        if not isinstance(raw_channels, (list, tuple)) or not raw_channels:
            raise ValueError(f"links['{link}'].channels must be a non-empty list of joints")
        channels = [skeleton.joint_names[skeleton.index(c)] for c in raw_channels]
        point = spec.get("point")
        if point is None:
            point = {"kind": "joint", "joint": channels[0]}
        pts = _link_point(skeleton, world, point)
        out[str(link)] = {
            "channels": channels,
            "point": dict(point),
            "points": np.round(pts, 6).tolist(),
        }
    return out


# --------------------------------------------------------------- track export

def fk_track(skeleton, rotations, *, identity=None, translation=None,
             fps=30.0, links=None):
    """FK → `gnm-pose-track/1` JSON dict (json.dump 가능한 순수 list/float).

    skeleton: `load_skeleton()` 의 Skeleton 또는 전체 google-gnm GNM 모델.
    rotations: (T, 64, 3) axis-angle(라디안), GNM rotation_frame 기준
        (gnm_body v4 는 bone_aligned — 월드 축으로 적을 때는
        `world_axis_to_bone_aligned()` 로 변환해 넣는다).
    identity: (352,) identity 계수. None → 템플릿(0).
    translation: (T, 3) 루트(hips) 이동 m. None → 0.
    fps: 초당 프레임 수.
    links: `default_links()` 형식의 링크 사전. None → `default_links("left")`.

    반환 필드: schema, coordinate_frame('gnm_world': +x 인물 왼쪽·+y 위·+z 정면),
    rotation_frame, fps, frames, joint_names(64), joint_parents(64, root −1),
    world_joints[T][64][3] (GNM 월드 m), local_angular_speeds[T][64] (rad/s,
    자기 채널), rotation_channels(관례 메타), local_rotations_xyzw[T][64][4] 와
    world_rotations_xyzw[T][64][4] (단위 쿼터니언 [x, y, z, w], GNM 월드 축 기준
    local: W_j = W_parent · R(local_j), 루트 W_root = R(local_root); world: W_j;
    레스트 포즈에서 W_j = I — 관례 이름 `world_aligned_local`), links{링크:
    {channels, point, points[T][3]}}.

    회전 채널은 입력 회전을 클램프 없이 그대로 옮긴 것이고 쿼터니언은 소수 8자리로
    반올림한다. 위치만으로는 알 수 없는 뼈축 둘레 트위스트(roll)가 여기에 남는다 —
    `previz_3d.export_bvh()` 가 이 채널을 BVH 오일러로 직접 옮긴다.
    """
    np = _require_numpy()
    _require_gnm_common()
    sk = _as_skeleton(skeleton)
    if not _is_positive_number(fps):
        raise ValueError(f"fps must be a positive number, got {fps!r}")
    R = np.asarray(rotations, dtype=np.float32)
    if R.ndim != 3 or R.shape[1:] != (sk.num_joints, 3):
        raise ValueError(
            f"rotations must have shape (T, {sk.num_joints}, 3), got {R.shape}")
    if R.shape[0] < 1:
        raise ValueError("rotations must have at least one frame")
    if links is None:
        links = default_links("left")
    if not isinstance(links, dict) or not links:
        raise ValueError("links must be a non-empty dict (see default_links())")
    transforms = sk.fk_transforms(R, identity=identity, translation=translation)
    world = transforms[..., :3, 3].astype(np.float64)             # (T, 64, 3)
    speeds = local_angular_speeds(R, fps)                         # (T, 64)
    local_mats, world_mats = local_world_rotation_matrices(sk, R)  # (T, 64, 3, 3)
    local_quats = np.round(rotation_matrices_to_quaternions(local_mats), 8)
    world_quats = np.round(rotation_matrices_to_quaternions(world_mats), 8)
    # 반올림·−0.0 정돈 (단위 쿼터니언 성분은 소수 8자리에서 1e-8 오차)
    local_quats[np.abs(local_quats) < 5e-9] = 0.0
    world_quats[np.abs(world_quats) < 5e-9] = 0.0
    return {
        "schema": TRACK_SCHEMA,
        "coordinate_frame": "gnm_world",
        "rotation_frame": sk.rotation_frame,
        "fps": float(fps),
        "frames": int(R.shape[0]),
        "joint_names": list(sk.joint_names),
        "joint_parents": [int(p) for p in sk.joint_parents],
        "world_joints": np.round(world, 6).tolist(),
        "local_angular_speeds": np.round(speeds, 4).tolist(),
        "rotation_channels": {
            "local": "local_rotations_xyzw",
            "world": "world_rotations_xyzw",
            "quaternion_order": "xyzw",
            "convention": ROTATION_CHANNEL_CONVENTION,
        },
        "local_rotations_xyzw": local_quats.tolist(),
        "world_rotations_xyzw": world_quats.tolist(),
        "links": _build_links(sk, world, links),
    }


def save_track(track, path):
    """`gnm-pose-track/1` 을 JSON 파일로 저장한다(stdlib)."""
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(track, fh, ensure_ascii=False)
    return str(path)


def load_track(path):
    """`gnm-pose-track/1` JSON 파일을 읽는다(stdlib)."""
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)
