#!/usr/bin/env python3
"""controlnet_export — gnm-pose-track/1 → 2D ControlNet 가이드 (1단계 OpenPose·Silhouette + 2단계 Z-buffer Depth·Normal·멀티가림).

설계서 `work/choreo-3d-previz-controlnet-spec.md` §2.A / §2.B / §4 의 1·2단계 구현.
`pose_sheet.py` 의 투영(`engine.project` + `to_choreo_point`)을 그대로 이어 쓰므로
투영·키포인트 매핑·검증은 표준 라이브러리만으로 동작하고, PNG 렌더링만 선택적
Pillow(`pip install pillow`)를 쓴다. GPU · NumPy · Blender · Three.js 없음.
(2단계의 GNM 메시 삼각형 Z-버퍼 래스터화만 선택적 NumPy로 가속한다. 메시가 없으면
track 관절 캡슐 폴백이 NumPy 없이 표준 라이브러리만으로 동작한다.)

공개 함수 (1단계)
- `export_openpose_data(track, lens_spec=None, camera=None, frames=None, camera_convention="physical", format="coco18")`
  → 순수 stdlib JSON dict (OpenPose 키포인트, 엔진과 같은 1920×1080 px 좌표).
- `render_openpose_png(track, frame_index, out_path, ..., camera_convention="physical", width=960, height=540, format="coco18")`
  → 검정 배경 + 표준 OpenPose 팔레트 림(0.6 알파) + 관절 원. 무기 선은 섞지 않는다.
- `render_blade_line_png(track, frame_index, out_path, ...)`
  → 무기(`blade_tip` 링크) 선만 따로 그린 별도 레이어. `render_openpose_png(..., weapon_out_path=...)` 로 같이 저장 가능.
- `render_silhouette_png(track, frame_index, out_path, ..., camera_convention="physical", width=960, height=540, silhouette=None, triangles=None, entities=None)`
  → 흰 실루엣 / 검정 배경 이진 마스크(0·255). `silhouette`(GNM 메시 정점)을 넘기면
  삼각형(또는 점) 채우기, 없으면 관절 캡슐(뼈 두께 m) 폴백. `entities=` 를 넘기면
  멀티캐릭터 장면의 합집합 이진 마스크(공유 Z-버퍼 커버리지).

공개 함수 (2단계 — Z-buffer Depth · Normal · 멀티캐릭터 가림)
- `rasterize_scene(track=None, frame_index=0, *, entities=None, lens_spec=None, camera=None,
  camera_convention="physical", width=960, height=540, silhouette=None, triangles=None,
  normal_background=(0, 0, 0))`
  → 하나의 공유 Z-버퍼로 장면 전체를 소프트웨어 래스터화한 데이터 dict
  (`depth_m`(m, 배경=inf) · `normal_rgb`(카메라 공간 법선 → RGB) · `entity_id`(0=배경,
  1..=엔티티 순서) · `near_m`/`far_m`/`depth_min_m`/`depth_max_m` · `camera`/`lens`/
  `camera_convention` · `backend`). NumPy 가 있으면 ndarray, 없으면(캡슐 폴백) 중첩 list.
  엔티티: `{"name", "offset": [x,y,z](GNM 월드 축, m), "vertices", "triangles", "track",
  "frame_index"}`. `vertices`+`triangles` 가 있으면 메시 래스터화(NumPy), `vertices` 만
  있으면 점 구체, 없으면 `track` 관절 캡슐 폴백(순수 stdlib).
- `render_depth_png(track, frame_index, out_path, ..., near_m=None, far_m=None, bit_depth=8, entities=None)`
  → ControlNet Depth 패스. **근거리=흰색(255 / 65535), 원거리=검정(0), 배경=0**.
  `bit_depth=8` 이면 `L`, `16` 이면 `I;16` PNG. `near_m`/`far_m` 생략 시 유효 전경
  깊이 min/max 에서 작은 여유(범위의 2%, 최소 1cm)를 더해 자동 맞춤한다(전경이 배경 0과
  겹치지 않게). 명시하면 near 가 정확히 최대값(흰색)이다.
- `render_normal_png(track, frame_index, out_path, ..., entities=None, background=(0, 0, 0))`
  → ControlNet Normal 패스 RGB. 카메라 공간 삼각형 법선 `(nx, ny, nz)` 를
  `((n + 1) * 127.5)` 로 매핑. 관례: `+X`(화면 오른쪽)=R, `+Y`(위)=G, `+Z`(카메라 쪽)=B
  — 카메라를 정면으로 마주 본 평면은 ≈ `(128, 128, 255)`(파랑 우세), 인물 왼쪽 뺨
  (physical 규약에서는 화면 오른쪽)은 R>128 로 붉은 쪽이다. 법선은 **양면(two-sided)**
  이라 삼각형 감기 방향과 무관하게 항상 카메라를 향하도록 뒤집는다(`dot(n, to_cam)<0`).
  배경은 기본 `(0, 0, 0)` 검정(파라미터로 변경 가능).
- `render_id_mask_png(track, frame_index, out_path, ..., entities=None, palette=None)`
  → 엔티티별 ID 마스크 `L`(0=배경). 앞 엔티티가 공유 Z-버퍼로 뒤 엔티티를 정확히 잘라낸다.
  기본 팔레트는 나열 순서대로 밝은 회색→어두운 회색(2명이면 255, 128).

공개 함수 (3단계 — 멀티캐릭터 OpenPose 가림 · 무기/칼날 Z-버퍼 · 가림 칼날 레이어)
- `export_openpose_scene_data(entities, *, lens_spec=None, camera=None,
  camera_convention="physical", width=960, height=540, format="coco18",
  occlusion_margin_m=0.12, mask_occluded=True)`
  → 멀티캐릭터 장면의 OpenPose 키포인트 JSON dict(순수 stdlib). 공유 Z-버퍼
  (`rasterize_scene`)로 캐릭터별 키포인트를 가린다: 키포인트 화소의 Z-버퍼 최근접
  엔티티가 **다른 엔티티**이고 그 깊이가 `keypoint_depth - occlusion_margin_m` 보다
  가까우면 그 키포인트는 `occluded: true`. `mask_occluded=True`(기본)면 `keypoints`
  배열에서 가린 키포인트를 `None` 으로 바꿔 림/관절을 아예 그리지 않는다(앞사람
  몸통을 뚫고 그려지는 유령 팔다리 방지). `False` 면 엑스레이 디버그(전 좌표 유지,
  `occluded` 플래그만 기록). `keypoints_raw`·`depths_m`·`occluded` 는 항상 원본을 남긴다.
- `render_openpose_scene_png(entities, out_path, *, lens_spec=None, camera=None,
  camera_convention="physical", width=960, height=540, format="coco18",
  occlusion_margin_m=0.12, mask_occluded=True, limb_width=None, joint_radius=None,
  alpha=0.6, supersample=2, blade_out_path=None)`
  → 멀티캐릭터 OpenPose RGB PNG(검정 배경). 앞 엔티티가 가린 키포인트는 그리지 않고,
  `mask_occluded=True` 면 공유 Z-버퍼의 `entity_id` 로 엔티티별 레이어를 픽셀 단위로
  잘라 다른 엔티티가 앞을 막은 픽셀에는 뒤 엔티티의 잉크가 침범하지 못한다.
  `blade_out_path` 를 주면 같은 장면의 가림 칼날 레이어를 함께 저장한다.
- `render_blade_layer_occluded_png(track, frame_index, out_path, *, entities=None,
  lens_spec=None, camera=None, camera_convention="physical", width=960, height=540,
  color=(255,255,255))`
  → 무기/칼날을 공유 Z-버퍼에 넣고 **앞 엔티티(예: 앞사람 몸통)가 가린 픽셀은 지운**
  별도 블레이드 레이어 RGB PNG(검정 배경 + `color`). `entities=[…]` 가 없으면
  `track` 의 `links`(`blade_tip`)으로 지금 프레임의 블레이드 캡슐을 만든다.

무기/칼날의 공유 Z-버퍼 통합(3단계)
- 엔티티 dict 의 선택 필드 `"blade": {"start": [x,y,z], "end": [x,y,z], "radius_m": 0.02}`
  (엔티티 로컬 GNM 월드 좌표 m — `offset` 은 래스터화할 때 더한다). `blade` 가 없어도
  `entities=[…]` 의 엔티티 트랙에 `links.<name>.point.kind == "blade_tip"` 이 있으면
  그 링크의 손 관절→칼끝 점으로 자동 생성한다(`blade_radius_m` 로 굵기 조정 가능).
  단일 `track=`(1·2단계 기존 인터페이스)은 기존 출력을 그대로 보존하려고 블레이드를
  자동으로 넣지 않는다 — 블레이드는 `entities=[…]` 장면에서만 공유 Z-버퍼에 들어간다.
- 블레이드는 원기둥 캡슐(구 분할)로 몸·다른 엔티티와 **같은 Z-버퍼**에 래스터화된다:
  `depth_m`·`normal_rgb`·`entity_id`(소유 엔티티 id)에 반영되고, 별도 `blade_mask`
  (가시 블레이드 픽셀 불리언 맵) · `blade_pixels` · `blade_entity_ids` 가 함께 돌아온다.
  그래서 앞사람 몸통 뒤로 지나가는 칼날은 몸통이 깊이에서 이기는 픽셀에서 정확히 잘린다.

좌표 규약
- 이 모듈의 모든 공개 함수 기본값은 `camera_convention="physical"` (물리 핀홀 카메라).
  카메라를 마주 본 인물의 왼손이 화면 오른쪽(`screen_x > IMAGE_PX[0]/2`)에 온다.
  `"legacy"` 는 `pose_sheet.py` 기존 규약(좌우 반전) 그대로 — 기존 테스트 호환용.
- 반환 좌표계는 `engine.project()` 와 같은 1920×1080 px, 원점 왼쪽 위, y 아래.

OpenPose 키포인트 표 (GNM 64관절 이름 → COCO-18 / BODY_25)
- GNM 실측 관절 이름(npz `joint_names`, 64개)만 쓴다: left_arm=어깨관절, left_elbow=팔꿈치,
  left_hand=손목, left_leg=고관절, left_knee=무릎, left_foot=발목, left_toe_base=엄지발가락 뿌리.
- GNM 에 없는 키포인트(귀, 작은발가락, 뒤꿈치)는 None — 렌더링에서 조용히 건너뛴다.
- 파생 키포인트는 월드 3D 중점을 투영한다: 코 ← 두 눈 중점, 목 ← 두 어깨(left_arm·right_arm)
  중점, BODY_25 MidHip ← 두 고관절(left_leg·right_leg) 중점. `keypoint_sources` 에 기록된다.
- 트랙에 없는 관절 이름은 그 키포인트만 None 이 된다(예: 합성 12관절 트랙).
- 림(뼈대) 쌍과 색: COCO-18 은 OpenPose `POSE_COCO_PAIRS_RENDER_GPU` / ControlNet
  `controlnet_aux` `draw_bodypose` 팔레트, BODY_25 는 OpenPose `POSE_BODY_25_PAIRS_RENDER_GPU`
  와 `POSE_BODY_25_COLORS_RENDER_GPU`. (0-based 인덱스로 저장)
"""

from __future__ import annotations

import array
import math
import os
import sys

import engine
import pose_sheet
from gnm_bridge import gnm_to_choreo_point  # noqa: F401  (문서용 재노출)

__all__ = [
    "SCHEMA", "FORMATS", "CAMERA_CONVENTIONS", "DEFAULT_CAMERA_CONVENTION",
    "PIL_MISSING_MESSAGE", "normalize_format",
    "export_openpose_data", "render_openpose_png", "render_blade_line_png",
    "render_silhouette_png", "CAPSULE_BONES", "CAPSULE_BLOBS",
    "SCENE_SCHEMA", "DEPTH_BIT_DEPTHS", "DEFAULT_NORMAL_BACKGROUND",
    "MESH_REQUIRES_NUMPY_MESSAGE", "rasterize_scene",
    "render_depth_png", "render_normal_png", "render_id_mask_png",
    "OPENPOSE_SCENE_SCHEMA", "DEFAULT_OCCLUSION_MARGIN_M", "BLADE_RADIUS_M",
    "export_openpose_scene_data", "render_openpose_scene_png",
    "render_blade_layer_occluded_png",
]

SCHEMA = "choreo-controlnet-openpose/1"
SCENE_SCHEMA = "choreo-controlnet-scene/1"
OPENPOSE_SCENE_SCHEMA = "choreo-controlnet-openpose-scene/1"
DEFAULT_OCCLUSION_MARGIN_M = 0.12       # 키포인트 가림 판정 여유(m) — 앞 엔티티 깊이 + 이 여유보다 가까워야 가림
BLADE_RADIUS_M = 0.02                   # 무기/칼날 캡슐 반지름 기본값(m, 가정값)
DEPTH_BIT_DEPTHS = (8, 16)
DEFAULT_NORMAL_BACKGROUND = (0, 0, 0)   # ControlNet Normal 관례: 배경 검정
POINT_RADIUS_M = 0.02                   # 삼각형 없는 정점만 있을 때 점 구체 반경(m, 가정값)
MESH_REQUIRES_NUMPY_MESSAGE = (
    "메시(vertices+triangles) Z-버퍼 래스터화에는 NumPy(선택 의존성)가 필요합니다.\n"
    "  pip install numpy\n"
    "NumPy 없이도 vertices 없이 track 만 넘기면 관절 캡슐 폴백이 표준 라이브러리만으로 동작합니다.")
FORMATS = ("coco18", "body25")
CAMERA_CONVENTIONS = pose_sheet.CAMERA_CONVENTIONS
DEFAULT_CAMERA_CONVENTION = "physical"
DEFAULT_LIMB_ALPHA = 0.6           # OpenPose POSE_DEFAULT_ALPHA_KEYPOINT

PIL_MISSING_MESSAGE = (
    "controlnet_export PNG 렌더링에는 Pillow(선택 의존성)가 필요합니다.\n"
    "  pip install pillow\n"
    "OpenPose 키포인트 데이터(export_openpose_data)는 Pillow 없이 표준 라이브러리만으로 동작합니다.")

_FORMAT_ALIASES = {
    "coco18": "coco18", "coco-18": "coco18", "coco_18": "coco18",
    "body25": "body25", "body-25": "body25", "body_25": "body25",
}

# ------------------------------------------------------------------ keypoint tables
# 각 항목: (키포인트 이름, kind, GNM 관절 이름들)
#   kind="joint"    → 관절 1개 그대로
#   kind="midpoint" → 관절 2개의 월드 중점 (파생 프록시)
#   kind=None       → GNM 에 없음 (항상 None)

_COCO18_SPEC = (
    ("nose",           "midpoint", ("left_eye", "right_eye")),      # 0  프록시: 두 눈 중점
    ("neck",           "midpoint", ("left_arm", "right_arm")),      # 1  프록시: 두 어깨 중점
    ("right_shoulder", "joint",    ("right_arm",)),                 # 2
    ("right_elbow",    "joint",    ("right_elbow",)),               # 3
    ("right_wrist",    "joint",    ("right_hand",)),                # 4
    ("left_shoulder",  "joint",    ("left_arm",)),                  # 5
    ("left_elbow",     "joint",    ("left_elbow",)),                # 6
    ("left_wrist",     "joint",    ("left_hand",)),                 # 7
    ("right_hip",      "joint",    ("right_leg",)),                 # 8
    ("right_knee",     "joint",    ("right_knee",)),                # 9
    ("right_ankle",    "joint",    ("right_foot",)),                # 10
    ("left_hip",       "joint",    ("left_leg",)),                  # 11
    ("left_knee",      "joint",    ("left_knee",)),                 # 12
    ("left_ankle",     "joint",    ("left_foot",)),                 # 13
    ("right_eye",      "joint",    ("right_eye",)),                 # 14
    ("left_eye",       "joint",    ("left_eye",)),                  # 15
    ("right_ear",      None,       ()),                             # 16  GNM 에 귀 관절 없음
    ("left_ear",       None,       ()),                             # 17
)

_BODY25_SPEC = (
    ("nose",            "midpoint", ("left_eye", "right_eye")),     # 0
    ("neck",            "midpoint", ("left_arm", "right_arm")),     # 1
    ("right_shoulder",  "joint",    ("right_arm",)),                # 2
    ("right_elbow",     "joint",    ("right_elbow",)),              # 3
    ("right_wrist",     "joint",    ("right_hand",)),               # 4
    ("left_shoulder",   "joint",    ("left_arm",)),                 # 5
    ("left_elbow",      "joint",    ("left_elbow",)),               # 6
    ("left_wrist",      "joint",    ("left_hand",)),                # 7
    ("mid_hip",         "midpoint", ("left_leg", "right_leg")),     # 8  프록시: 두 고관절 중점
    ("right_hip",       "joint",    ("right_leg",)),                # 9
    ("right_knee",      "joint",    ("right_knee",)),               # 10
    ("right_ankle",     "joint",    ("right_foot",)),               # 11
    ("left_hip",        "joint",    ("left_leg",)),                 # 12
    ("left_knee",       "joint",    ("left_knee",)),                # 13
    ("left_ankle",      "joint",    ("left_foot",)),                # 14
    ("right_eye",       "joint",    ("right_eye",)),                # 15
    ("left_eye",        "joint",    ("left_eye",)),                 # 16
    ("right_ear",       None,       ()),                            # 17
    ("left_ear",        None,       ()),                            # 18
    ("left_big_toe",    "joint",    ("left_toe_base",)),            # 19
    ("left_small_toe",  None,       ()),                            # 20  GNM 에 없음
    ("left_heel",       None,       ()),                            # 21  GNM 에 없음
    ("right_big_toe",   "joint",    ("right_toe_base",)),           # 22
    ("right_small_toe", None,       ()),                            # 23  GNM 에 없음
    ("right_heel",      None,       ()),                            # 24  GNM 에 없음
)

# OpenPose POSE_COCO_PAIRS_RENDER_GPU (1-based) → 0-based
_COCO18_LIMBS = (
    (1, 2), (1, 5), (2, 3), (3, 4), (5, 6), (6, 7), (1, 8), (8, 9), (9, 10),
    (1, 11), (11, 12), (12, 13), (1, 0), (0, 14), (14, 16), (0, 15), (15, 17),
)
# OpenPose POSE_BODY_25_PAIRS_RENDER_GPU (1-based) → 0-based
_BODY25_LIMBS = (
    (1, 8), (1, 2), (1, 5), (2, 3), (3, 4), (5, 6), (6, 7), (8, 9), (9, 10),
    (10, 11), (8, 12), (12, 13), (13, 14), (1, 0), (0, 15), (15, 17), (0, 16),
    (16, 18), (14, 19), (19, 20), (14, 21), (11, 22), (22, 23), (11, 24),
)

# ControlNet controlnet_aux open_pose/util.py draw_bodypose 팔레트 (18색)
_RAINBOW18 = (
    (255, 0, 0), (255, 85, 0), (255, 170, 0), (255, 255, 0), (170, 255, 0),
    (85, 255, 0), (0, 255, 0), (0, 255, 85), (0, 255, 170), (0, 255, 255),
    (0, 170, 255), (0, 85, 255), (0, 0, 255), (85, 0, 255), (170, 0, 255),
    (255, 0, 255), (255, 0, 170), (255, 0, 85),
)
# OpenPose POSE_BODY_25_COLORS_RENDER_GPU (25색, 키포인트 순)
_BODY25_COLORS = (
    (255, 0, 85), (255, 0, 0), (255, 85, 0), (255, 170, 0), (255, 255, 0),
    (170, 255, 0), (85, 255, 0), (0, 255, 0), (255, 0, 0), (0, 255, 85),
    (0, 255, 170), (0, 255, 255), (0, 170, 255), (0, 85, 255), (0, 0, 255),
    (255, 0, 170), (170, 0, 255), (255, 0, 255), (85, 0, 255), (0, 0, 255),
    (0, 0, 255), (0, 0, 255), (0, 255, 255), (0, 255, 255), (0, 255, 255),
)

_TABLES = {
    "coco18": {
        "spec": _COCO18_SPEC,
        "limbs": _COCO18_LIMBS,
        "keypoint_colors": _RAINBOW18,
        "limb_colors": _RAINBOW18[:len(_COCO18_LIMBS)],
    },
    "body25": {
        "spec": _BODY25_SPEC,
        "limbs": _BODY25_LIMBS,
        "keypoint_colors": _BODY25_COLORS,
        "limb_colors": _BODY25_COLORS[:len(_BODY25_LIMBS)],
    },
}

# 실루엣 캡슐 폴백(메시 정점이 없을 때) — GNM 관절 이름, 뼈 두께(m), 실제 성인 치수 가정값
CAPSULE_BONES = (
    ("hips", "spine_1", 0.30), ("spine_1", "spine_2", 0.30), ("spine_2", "spine_3", 0.32),
    ("spine_3", "neck", 0.22), ("neck", "head", 0.12),
    ("spine_3", "left_arm", 0.14), ("spine_3", "right_arm", 0.14),
    ("left_arm", "left_elbow", 0.11), ("left_elbow", "left_hand", 0.09),
    ("right_arm", "right_elbow", 0.11), ("right_elbow", "right_hand", 0.09),
    ("hips", "left_leg", 0.17), ("hips", "right_leg", 0.17),
    ("left_leg", "left_knee", 0.16), ("left_knee", "left_foot", 0.11),
    ("right_leg", "right_knee", 0.16), ("right_knee", "right_foot", 0.11),
    ("left_foot", "left_toe_base", 0.08), ("right_foot", "right_toe_base", 0.08),
)
CAPSULE_BLOBS = (("head", 0.115), ("left_hand", 0.055), ("right_hand", 0.055))


# ------------------------------------------------------------------ validation
def normalize_format(format):
    """'coco18' | 'body25' (하이픈·밑줄 변형 허용) → 정규 이름. 모르면 ValueError."""
    key = str(format).strip().lower().replace(" ", "")
    if key not in _FORMAT_ALIASES:
        raise ValueError(f"unknown OpenPose format {format!r}; known={FORMATS}")
    return _FORMAT_ALIASES[key]


def _check_convention(camera_convention):
    return pose_sheet.check_camera_convention(camera_convention)


def _frame_list(frames, total):
    if frames is None:
        return list(range(total))
    out = [int(k) for k in frames]
    for k in out:
        if not 0 <= k < total:
            raise IndexError(f"frame {k} out of range 0..{total - 1}")
    return out


def _resolve_view(track, lens_spec, camera, frames, camera_convention):
    """(lens, cam, fps, total) — camera None 이면 auto_camera(frames 전체 기준)."""
    _names, _parents, _world, fps, total = pose_sheet._track_parts(track)
    frames = _frame_list(frames, total)
    if lens_spec is None and track.get("lens"):
        lens_spec = track.get("lens")
    lens = engine.resolve_lens(lens_spec)
    if camera is None:
        camera = pose_sheet.auto_camera(track, lens, frames=frames,
                                        camera_convention=camera_convention)
    cam = {**engine.DEFAULT_CAMERA, **camera}
    return lens, cam, fps, total, frames


# ------------------------------------------------------------------ OpenPose data
def export_openpose_data(track, lens_spec=None, camera=None, frames=None,
                         camera_convention=DEFAULT_CAMERA_CONVENTION, format="coco18"):
    """gnm-pose-track/1 → OpenPose 키포인트 JSON dict (순수 stdlib, JSON 직렬화 가능).

    반환::

      {"schema": "choreo-controlnet-openpose/1", "format": "coco18"|"body25",
       "camera_convention": "physical"|"legacy", "coordinate_space": "image_px",
       "image_px": [1920, 1080], "fps": ..., "lens": {...}, "camera": {pos, focus_m},
       "keypoint_names": [...],                       # OpenPose 순서
       "keypoint_colors": [[r,g,b], ...],             # 키포인트 순
       "keypoint_sources": [{"keypoint", "kind", "joints"[, "missing_joints"]}, ...],
       "limbs": [[a, b], ...], "limb_colors": [[r,g,b], ...],   # limbs 순
       "frames": [{"frame": k, "t": k/fps, "keypoints": [[x, y]|None, ...]}]}

    keypoints 는 OpenPose 순서의 1920×1080 px 좌표 [x, y] 이며, GNM 에 없거나
    트랙에 없는 관절·카메라 뒤의 점은 None 이다(예외 없음).
    camera=None 이면 render_openpose_png 와 같은 auto_camera 로 프레이밍한다.
    """
    fmt = normalize_format(format)
    conv = _check_convention(camera_convention)
    names, _parents, world, fps, total = pose_sheet._track_parts(track)
    lens, cam, fps, total, frames = _resolve_view(track, lens_spec, camera, frames, conv)
    idx = {n: i for i, n in enumerate(names)}
    table = _TABLES[fmt]
    spec = table["spec"]

    sources = []
    for kp_name, kind, src in spec:
        entry = {"keypoint": kp_name, "kind": kind or "missing", "joints": list(src)}
        if kind is not None:
            missing = [s for s in src if s not in idx]
            if missing:
                entry["kind"] = "missing"
                entry["missing_joints"] = missing
        sources.append(entry)

    # 프레임마다 쓸 GNM 월드 점 (있는 관절만)
    pos_idx = [(name, kind, [idx[s] for s in src] if kind is not None
                and all(s in idx for s in src) else None)
               for name, kind, src in spec]

    out_frames = []
    for k in frames:
        joints = world[k]
        kps = []
        for _name, kind, jidx in pos_idx:
            if jidx is None:
                kps.append(None)
                continue
            px = sum(joints[j][0] for j in jidx) / len(jidx)
            py = sum(joints[j][1] for j in jidx) / len(jidx)
            pz = sum(joints[j][2] for j in jidx) / len(jidx)
            proj = engine.project(pose_sheet.to_choreo_point((px, py, pz), conv), lens, cam)
            kps.append(proj["screen"])
        out_frames.append({"frame": k, "t": round(k / fps, 6), "keypoints": kps})

    return {
        "schema": SCHEMA,
        "format": fmt,
        "camera_convention": conv,
        "coordinate_space": "image_px",
        "image_px": list(engine.IMAGE_PX),
        "fps": fps,
        "lens": {**lens, "sensor_mm": list(engine.SENSOR_MM),
                 "image_px": list(engine.IMAGE_PX)},
        "camera": {"pos": list(cam["pos"]), "focus_m": cam.get("focus_m")},
        "keypoint_names": [s[0] for s in spec],
        "keypoint_colors": [list(c) for c in table["keypoint_colors"]],
        "keypoint_sources": sources,
        "limbs": [list(p) for p in table["limbs"]],
        "limb_colors": [list(c) for c in table["limb_colors"]],
        "frames": out_frames,
    }


# ------------------------------------------------------------------ PIL helpers
def _require_pil():
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:  # noqa: TRY003
        raise ImportError(PIL_MISSING_MESSAGE) from exc
    return Image, ImageDraw


def _ensure_parent(path):
    parent = os.path.dirname(os.path.abspath(str(path)))
    if parent:
        os.makedirs(parent, exist_ok=True)


def _blade_segments(track, frame_index, lens, cam, camera_convention):
    """blade_tip 링크 → (손 화면점, 칼끝 화면점) 목록 (1920×1080 px)."""
    names, _parents, world, _fps, total = pose_sheet._track_parts(track)
    idx = {n: i for i, n in enumerate(names)}
    k = int(frame_index)
    segs = []
    for _link, entry in (track.get("links") or {}).items():
        spec = entry.get("point") if isinstance(entry, dict) else None
        pts = entry.get("points") if isinstance(entry, dict) else None
        if not isinstance(spec, dict) or spec.get("kind") != "blade_tip":
            continue
        if not isinstance(pts, list) or k >= len(pts):
            continue
        hand = spec.get("hand")
        if hand not in idx:
            continue
        hand_p = engine.project(
            pose_sheet.to_choreo_point(world[k][idx[hand]], camera_convention),
            lens, cam)["screen"]
        tip_p = engine.project(
            pose_sheet.to_choreo_point(pts[k], camera_convention), lens, cam)["screen"]
        if hand_p is None or tip_p is None:
            continue
        segs.append((hand_p, tip_p))
    return segs


# ------------------------------------------------------------------ OpenPose PNG
def render_openpose_png(track, frame_index, out_path, *, lens_spec=None, camera=None,
                        camera_convention=DEFAULT_CAMERA_CONVENTION, width=960, height=540,
                        format="coco18", limb_width=None, joint_radius=None,
                        alpha=DEFAULT_LIMB_ALPHA, weapon_out_path=None, supersample=2):
    """OpenPose RGB PNG (검정 배경). 반환: out_path.

    - 림: OpenPose/ControlNet `draw_bodypose` 와 같은 팔레트·굵기 비율(512px 기준 두께 8px
      = half-width 4 → 960px 에서 15px), 알파 alpha(0.6) 합성.
    - 관절: 불투명 원, 512px 기준 반지름 4px → 960px 에서 8px.
    - 무기(blade_tip) 선은 그리지 않는다. weapon_out_path 를 주면 `render_blade_line_png`
      로 별도 레이어 파일을 함께 저장한다.
    - supersample 배로 그린 뒤 LANCZOS 로 줄여 계단 현상을 줄인다.
    """
    Image, ImageDraw = _require_pil()
    fmt = normalize_format(format)
    conv = _check_convention(camera_convention)
    k = int(frame_index)
    data = export_openpose_data(track, lens_spec, camera, frames=[k],
                                camera_convention=conv, format=fmt)
    kps = data["frames"][0]["keypoints"]
    limbs = data["limbs"]
    limb_colors = data["limb_colors"]
    kp_colors = data["keypoint_colors"]

    ss = max(1, int(supersample))
    W, H = int(width) * ss, int(height) * ss
    sx, sy = W / float(engine.IMAGE_PX[0]), H / float(engine.IMAGE_PX[1])
    thick = limb_width if limb_width is not None else max(2.0, 8.0 * width / 512.0)
    tw = max(1.0, round(float(thick) * ss))
    a = max(0, min(255, round(255 * float(alpha))))

    base = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    r = tw / 2.0
    for i, (a_idx, b_idx) in enumerate(limbs):
        pa, pb = kps[a_idx], kps[b_idx]
        if pa is None or pb is None:
            continue
        col = limb_colors[i % len(limb_colors)]
        rgba = (col[0], col[1], col[2], a)
        p1 = (pa[0] * sx, pa[1] * sy)
        p2 = (pb[0] * sx, pb[1] * sy)
        try:
            od.line([p1, p2], fill=rgba, width=int(round(tw)), joint="curve")
        except TypeError:  # 아주 오래된 Pillow — round cap 없이
            od.line([p1, p2], fill=rgba, width=int(round(tw)))
        for x, y in (p1, p2):  # 둥근 끝단
            od.ellipse([x - r, y - r, x + r, y + r], fill=rgba)
    img = Image.alpha_composite(base, overlay).convert("RGB")
    draw = ImageDraw.Draw(img)

    jr = joint_radius if joint_radius is not None else max(2.0, 4.0 * width / 512.0)
    jr *= ss
    for j, p in enumerate(kps):
        if p is None:
            continue
        col = kp_colors[j % len(kp_colors)]
        x, y = p[0] * sx, p[1] * sy
        draw.ellipse([x - jr, y - jr, x + jr, y + jr], fill=(col[0], col[1], col[2]))
    if ss > 1:
        img = img.resize((int(width), int(height)), Image.LANCZOS)
    _ensure_parent(out_path)
    img.save(out_path)
    if weapon_out_path is not None:
        render_blade_line_png(track, k, weapon_out_path, lens_spec=lens_spec,
                              camera=data["camera"], camera_convention=conv,
                              width=width, height=height, supersample=ss)
    return str(out_path)


def render_blade_line_png(track, frame_index, out_path, *, lens_spec=None, camera=None,
                          camera_convention=DEFAULT_CAMERA_CONVENTION, width=960, height=540,
                          color=(255, 255, 255), line_width=None, supersample=2):
    """무기(blade_tip) 선만 그린 별도 레이어 PNG (검정 배경). 반환: out_path.

    OpenPose 본체 PNG 와 섞지 않아 ControlNet 이 팔·무기를 혼동하지 않게 한다.
    blade_tip 링크가 없으면 빈 검정 이미지를 저장한다.
    """
    Image, ImageDraw = _require_pil()
    conv = _check_convention(camera_convention)
    lens, cam, _fps, total, _frames = _resolve_view(track, lens_spec, camera,
                                                    [int(frame_index)], conv)
    k = int(frame_index)
    if not 0 <= k < total:
        raise IndexError(f"frame {k} out of range 0..{total - 1}")
    ss = max(1, int(supersample))
    W, H = int(width) * ss, int(height) * ss
    sx, sy = W / float(engine.IMAGE_PX[0]), H / float(engine.IMAGE_PX[1])
    img = Image.new("RGB", (W, H), (0, 0, 0))
    draw = ImageDraw.Draw(img)
    lw = line_width if line_width is not None else max(2.0, 6.0 * width / 512.0)
    lw = max(1.0, round(float(lw) * ss))
    for hand_p, tip_p in _blade_segments(track, k, lens, cam, conv):
        p1 = (hand_p[0] * sx, hand_p[1] * sy)
        p2 = (tip_p[0] * sx, tip_p[1] * sy)
        try:
            draw.line([p1, p2], fill=tuple(color), width=int(lw), joint="curve")
        except TypeError:
            draw.line([p1, p2], fill=tuple(color), width=int(lw))
        r = lw / 2.0
        for x, y in (p1, p2):
            draw.ellipse([x - r, y - r, x + r, y + r], fill=tuple(color))
    if ss > 1:
        img = img.resize((int(width), int(height)), Image.LANCZOS)
    _ensure_parent(out_path)
    img.save(out_path)
    return str(out_path)


# ------------------------------------------------------------------ Silhouette PNG
def _draw_capsule_figure(draw, track, frame_index, lens, cam, camera_convention, sx, sy):
    """메시 정점 없을 때: 관절 캡슐(뼈 두께 m → 초점 거리 비례 px)로 흰 몸 실루엣.

    sx, sy: 1920×1080 px → (슈퍼샘플) 캔버스 배율. sx = ss * width / 1920.
    """
    names, _parents, world, _fps, total = pose_sheet._track_parts(track)
    idx = {n: i for i, n in enumerate(names)}
    joints = world[int(frame_index)]
    # 1920px 화소 기준 초점 거리 px (f_mm / 센서 폭 mm * 1920)
    focal_px = float(lens["focal_mm"]) / float(engine.SENSOR_MM[0]) * float(engine.IMAGE_PX[0])

    def proj(name):
        if name not in idx:
            return None
        return engine.project(pose_sheet.to_choreo_point(joints[idx[name]], camera_convention),
                              lens, cam)

    def cap(a_p, b_p, thickness_m):
        if a_p is None or b_p is None or a_p["screen"] is None or b_p["screen"] is None:
            return
        depth = max(0.05, (a_p["depth_m"] + b_p["depth_m"]) / 2.0)
        w = max(2.0, thickness_m * focal_px / depth * sx)
        r = w / 2.0
        p1 = (a_p["screen"][0] * sx, a_p["screen"][1] * sy)
        p2 = (b_p["screen"][0] * sx, b_p["screen"][1] * sy)
        try:
            draw.line([p1, p2], fill=255, width=int(round(w)), joint="curve")
        except TypeError:
            draw.line([p1, p2], fill=255, width=int(round(w)))
        for x, y in (p1, p2):
            draw.ellipse([x - r, y - r, x + r, y + r], fill=255)

    for a_name, b_name, thick_m in CAPSULE_BONES:
        cap(proj(a_name), proj(b_name), thick_m)
    for name, radius_m in CAPSULE_BLOBS:
        p = proj(name)
        if p is None or p["screen"] is None:
            continue
        depth = max(0.05, p["depth_m"])
        r = max(2.0, radius_m * focal_px / depth * sx)
        x, y = p["screen"][0] * sx, p["screen"][1] * sy
        draw.ellipse([x - r, y - r, x + r, y + r], fill=255)


def render_silhouette_png(track, frame_index, out_path, *, lens_spec=None, camera=None,
                          camera_convention=DEFAULT_CAMERA_CONVENTION, width=960, height=540,
                          silhouette=None, triangles=None, dot_radius=None, supersample=2,
                          entities=None):
    """이진 실루엣 마스크 PNG (흰 전경 255 / 검정 배경 0, 모드 "L"). 반환: out_path.

    - silhouette + triangles: GNM 메시 정점을 투영해 삼각형을 흰색으로 채운다
      (`gnm_bridge.posed_vertices()` + `model.triangles`). 깊이 순서 없이 합집합 마스크.
    - silhouette 만(삼각형 없음): 정점마다 흰 점.
    - silhouette=None: 관절 캡슐 폴백(`CAPSULE_BONES` — 뼈 두께 m 를 초점 거리·깊이로 px 환산).
    - entities=[…] (2단계): 멀티캐릭터 장면을 공유 Z-버퍼(`rasterize_scene`)로 래스터화한
      합집합 이진 마스크(전경=어느 엔티티든 덮인 픽셀 255). 이때는 `track`·`frame_index`
      대신 각 엔티티의 `frame_index` 를 쓰고 `supersample` 은 적용하지 않는다.
    silhouette 는 그 프레임의 정점 목록 또는 {frame_index: 정점 목록} 둘 다 받는다.
    supersample 후 128 임계값으로 다시 0/255 이진화한다.
    """
    conv = _check_convention(camera_convention)
    if entities is not None:
        Image, _ImageDraw = _require_pil()
        raster = rasterize_scene(None, 0, entities=entities, lens_spec=lens_spec,
                                 camera=camera, camera_convention=conv,
                                 width=width, height=height, silhouette=silhouette,
                                 triangles=triangles)
        ids = raster["entity_id"]
        W, H = raster["width"], raster["height"]
        if isinstance(ids, list):
            raw = bytes(255 if v else 0 for row in ids for v in row)
            img = Image.frombytes("L", (W, H), raw)
        else:
            np = _try_import_numpy()
            img = Image.fromarray(np.where(ids > 0, 255, 0).astype(np.uint8))
        _ensure_parent(out_path)
        img.save(out_path)
        return str(out_path)
    Image, ImageDraw = _require_pil()
    _names, _parents, _world, _fps, total = pose_sheet._track_parts(track)
    k = int(frame_index)
    if not 0 <= k < total:
        raise IndexError(f"frame {k} out of range 0..{total - 1}")
    lens, cam, _fps, total, _frames = _resolve_view(track, lens_spec, camera, [k], conv)
    ss = max(1, int(supersample))
    W, H = int(width) * ss, int(height) * ss
    sx, sy = W / float(engine.IMAGE_PX[0]), H / float(engine.IMAGE_PX[1])
    img = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(img)

    verts = pose_sheet._silhouette_for(silhouette, k)
    if verts is not None:
        pts2d = pose_sheet.project_vertices(verts, lens, cam, camera_convention=conv)
        if triangles is not None:
            for tri in triangles:
                a, b, c = pts2d[int(tri[0])], pts2d[int(tri[1])], pts2d[int(tri[2])]
                if a is None or b is None or c is None:
                    continue
                draw.polygon([(a[0] * sx, a[1] * sy), (b[0] * sx, b[1] * sy),
                              (c[0] * sx, c[1] * sy)], fill=255)
        else:
            r = (dot_radius if dot_radius is not None
                 else max(1.0, 3.0 * width / 1920.0)) * ss
            for p in pts2d:
                if p is None:
                    continue
                x, y = p[0] * sx, p[1] * sy
                draw.ellipse([x - r, y - r, x + r, y + r], fill=255)
    else:
        _draw_capsule_figure(draw, track, k, lens, cam, conv, sx, sy)

    if ss > 1:
        img = img.resize((int(width), int(height)), Image.LANCZOS)
    img = img.point(lambda v: 255 if v >= 128 else 0, mode="L")
    _ensure_parent(out_path)
    img.save(out_path)
    return str(out_path)


# ================================================================== Stage 2
# 공유 Z-buffer 소프트웨어 래스터화 — Depth · Normal · ID 마스크 · 멀티캐릭터 가림
#
# - 메시(vertices + triangles): NumPy 벡터화 래스터화(선택 의존성). 픽셀 중심
#   (x+0.5, y+0.5)에서 바리센트릭 좌표를 평가하고 시선 공간 1/z 를 보간해
#   원근 보정 깊이 z = 1 / (Σ wᵢ / zᵢ) 를 얻는다. 화소 투영은 engine.project 와
#   같은 렌즈 왜곡(k1/k2)을 포함한다.
# - 메시 없음(track 만): 관절 캡슐(CAPSULE_BONES/CAPSULE_BLOBS)을 구 묶음으로 근사하고
#   픽셀별 광선-구 교차(ray-sphere)로 깊이·법선을 계산하는 순수 stdlib 폴백
#   (핀홀 근사 — 방사 왜곡 생략. 프록시 폴백이다).
# - 모든 엔티티는 하나의 공유 깊이 버퍼에 합성된다: 나열 순서와 무관하게 카메라에
#   더 가까운 픽셀이 이긴다(2D 앞/뒤 평면 분리 버그 없음).


def _try_import_numpy():
    try:
        import numpy as np
    except ImportError:
        return None
    return np


def _conv_x_sign(conv):
    """GNM +x(인물 왼쪽) → 투영 월드 x 부호. physical: +1, legacy: -1."""
    return 1.0 if conv == "physical" else -1.0


def _check_rgb(color, name):
    try:
        vals = tuple(int(v) for v in color)
    except TypeError as exc:
        raise ValueError(f"{name} must be 3 ints in 0..255, got {color!r}") from exc
    if len(vals) != 3 or any(not 0 <= v <= 255 for v in vals):
        raise ValueError(f"{name} must be 3 ints in 0..255, got {color!r}")
    return vals


def _check_offset(offset, idx):
    if not isinstance(offset, (list, tuple)) or len(offset) != 3:
        raise ValueError(f"entities[{idx}].offset must be [x, y, z] (m), got {offset!r}")
    vals = []
    for v in offset:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"entities[{idx}].offset must be 3 finite numbers, got {offset!r}")
        vals.append(float(v))
    return tuple(vals)


def _check_point3(value, what):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{what} must be [x, y, z] (m), got {value!r}")
    vals = []
    for v in value:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"{what} must be 3 finite numbers, got {value!r}")
        vals.append(float(v))
    return tuple(vals)


def _check_blade_radius(value, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{what} must be a positive finite number, got {value!r}")
    return float(value)


def _blade_from_track_links(track, names, world, k, radius_m):
    """track.links 의 `blade_tip` 링크 → 손 관절→칼끝 점 블레이드 캡슐(엔티티 로컬 GNM 월드)."""
    links = track.get("links")
    if not isinstance(links, dict):
        return None
    idx = {n: i for i, n in enumerate(names)}
    for _link, entry in links.items():
        if not isinstance(entry, dict):
            continue
        spec = entry.get("point")
        pts = entry.get("points")
        if not isinstance(spec, dict) or spec.get("kind") != "blade_tip":
            continue
        hand = spec.get("hand")
        if hand not in idx or not isinstance(pts, list) or k >= len(pts):
            continue
        hand_p = world[k][idx[hand]]
        tip_p = pts[k]
        start = _check_point3(hand_p, f"track.links[{_link!r}] hand joint")
        end = _check_point3(tip_p, f"track.links[{_link!r}].points[{k}]")
        return {"start": start, "end": end, "radius_m": radius_m}
    return None


def _normalize_scene_entities(track, frame_index, silhouette, triangles, entities):
    """단일 캐릭터 인자(track/silhouette/triangles) 또는 entities=[…] → 정규 엔티티 목록.

    엔티티 dict: `{name, offset:[x,y,z], vertices, triangles, track, frame_index,
    blade:{start,end,radius_m}, blade_radius_m}`. `blade` 가 없어도 `entities=[…]` 의
    엔티티 트랙에 `blade_tip` 링크가 있으면 그 링크로 블레이드를 만든다.
    단일 `track=` 인터페이스는 블레이드를 자동으로 만들지 않는다(기존 출력 보존).
    """
    if entities is not None:
        if not isinstance(entities, (list, tuple)) or not entities:
            raise ValueError("entities must be a non-empty list of entity dicts")
        out = []
        for i, e in enumerate(entities):
            if not isinstance(e, dict):
                raise TypeError(f"entities[{i}] must be a dict, got {type(e).__name__}")
            name = str(e.get("name", f"entity_{i}"))
            offset = _check_offset(e.get("offset", (0.0, 0.0, 0.0)), i)
            k = e.get("frame_index")
            k = 0 if k is None else int(k)
            verts = e.get("vertices")
            tris = e.get("triangles")
            trk = e.get("track")
            if verts is None and trk is None:
                raise ValueError(
                    f"entity {name!r} needs 'vertices' (mesh/points) or 'track' (capsule fallback)")
            if tris is not None and verts is None:
                raise ValueError(f"entity {name!r}: 'triangles' given without 'vertices'")
            track_info = None
            if trk is not None:
                names, _parents, world, _fps, total = pose_sheet._track_parts(trk)
                if not 0 <= k < total:
                    raise IndexError(f"entity {name!r}: frame {k} out of range 0..{total - 1}")
                track_info = (names, world, k)
            radius_default = _check_blade_radius(
                e.get("blade_radius_m", BLADE_RADIUS_M), f"entities[{i}].blade_radius_m")
            explicit = e.get("blade")
            if explicit is not None:
                if not isinstance(explicit, dict):
                    raise ValueError(
                        f"entities[{i}].blade must be a dict with start/end/radius_m, got {explicit!r}")
                blade = {
                    "start": _check_point3(explicit.get("start"), f"entities[{i}].blade.start"),
                    "end": _check_point3(explicit.get("end"), f"entities[{i}].blade.end"),
                    "radius_m": _check_blade_radius(
                        explicit.get("radius_m", radius_default), f"entities[{i}].blade.radius_m"),
                }
            elif track_info is not None:
                blade = _blade_from_track_links(trk, track_info[0], track_info[1], k,
                                                radius_default)
            else:
                blade = None
            out.append({"name": name, "offset": offset, "vertices": verts,
                        "triangles": tris, "track": trk, "frame_index": k,
                        "blade": blade})
        return out
    if track is None:
        raise ValueError("rasterize_scene needs a track (single character) or entities=…")
    _names, _parents, _world, _fps, total = pose_sheet._track_parts(track)
    k = int(frame_index)
    if not 0 <= k < total:
        raise IndexError(f"frame {k} out of range 0..{total - 1}")
    return [{"name": "gnm", "offset": (0.0, 0.0, 0.0), "vertices": silhouette,
             "triangles": triangles, "track": track, "frame_index": k,
             "blade": None}]


def _entity_vertices_for_frame(entity):
    verts = entity["vertices"]
    if verts is None:
        return None
    return pose_sheet._silhouette_for(verts, entity["frame_index"])


def _entity_joints(entity):
    """(joint_names, joints_at_frame, total) — track 필수."""
    trk = entity["track"]
    if trk is None:
        raise ValueError(f"entity {entity['name']!r} has no track")
    names, _parents, world, _fps, total = pose_sheet._track_parts(trk)
    k = entity["frame_index"]
    if not 0 <= k < total:
        raise IndexError(f"frame {k} out of range 0..{total - 1}")
    return names, world[k], total


def _scene_lens_spec(specs, lens_spec):
    if lens_spec is not None:
        return lens_spec
    for e in specs:
        trk = e.get("track")
        if isinstance(trk, dict) and trk.get("lens"):
            return trk.get("lens")
    return None


def _scene_points_choreo(specs, conv):
    xs, ys, zs = [], [], []
    for e in specs:
        off = e["offset"]
        verts = _entity_vertices_for_frame(e)
        if verts is not None:
            pts = verts
        else:
            _names, joints, _total = _entity_joints(e)
            pts = joints
        for p in pts:
            x, y, z = pose_sheet.to_choreo_point(
                (float(p[0]) + off[0], float(p[1]) + off[1], float(p[2]) + off[2]), conv)
            xs.append(x)
            ys.append(y)
            zs.append(z)
        blade = e.get("blade")
        if blade is not None:
            for p in (blade["start"], blade["end"]):
                x, y, z = pose_sheet.to_choreo_point(
                    (p[0] + off[0], p[1] + off[1], p[2] + off[2]), conv)
                xs.append(x)
                ys.append(y)
                zs.append(z)
    return xs, ys, zs


def _auto_camera_scene(specs, lens, conv, fill=0.72):
    """장면의 모든 점(정점 또는 관절)이 화면의 fill 비율을 채우도록 카메라 결정.

    `pose_sheet.auto_camera` 와 같은 공식이며, 엔티티 오프셋·camera_convention 을 반영한다.
    """
    if not 0 < fill <= 1:
        raise ValueError(f"fill must be in (0, 1], got {fill!r}")
    xs, ys, zs = _scene_points_choreo(specs, conv)
    if not xs:
        raise ValueError("scene has no points to frame")
    cx = (min(xs) + max(xs)) / 2.0
    cy = (min(ys) + max(ys)) / 2.0
    height = max(max(ys) - min(ys), 0.5)
    width = max(max(xs) - min(xs), 0.5)
    focal = float(lens["focal_mm"])
    dist_v = height / fill * focal / engine.SENSOR_MM[1]
    dist_h = width / fill * focal / engine.SENSOR_MM[0]
    dist = max(dist_v, dist_h, 0.5)
    return {"pos": [round(cx, 4), round(cy, 4), round(min(zs) - dist, 4)], "focus_m": None}


# ------------------------------------------------------------ NumPy mesh path

def _gnm_to_camera_points_np(np, verts, offset, conv, cam_pos):
    """GNM 월드 정점 (+offset, camera_convention) → 엔진 카메라 공간 좌표 (+z 멀어짐)."""
    arr = np.asarray(verts, dtype=np.float64)
    if arr.ndim != 2 or arr.shape[1] != 3:
        raise ValueError(f"vertices must have shape (N, 3), got {arr.shape}")
    sx = _conv_x_sign(conv)
    out = np.empty_like(arr)
    out[:, 0] = sx * (arr[:, 0] + offset[0]) - cam_pos[0]
    out[:, 1] = (arr[:, 1] + offset[1]) - cam_pos[1]
    out[:, 2] = -(arr[:, 2] + offset[2]) - cam_pos[2]
    return out


def _project_camera_np(np, P, lens, W, H):
    """카메라 공간 (N,3) → engine.project 와 같은 화소 좌표(스케일 W×H) + 깊이 zc."""
    xc, yc, zc = P[:, 0], P[:, 1], P[:, 2]
    valid = zc > 0.01
    zs = np.where(valid, zc, 1.0)
    xn = xc / zs
    yn = yc / zs
    r2 = xn * xn + yn * yn
    fac = 1.0 + lens["k1"] * r2 + lens["k2"] * r2 * r2
    f = float(lens["focal_mm"])
    ud = (f * xn * fac) / (engine.SENSOR_MM[0] / 2.0)
    vd = (f * yn * fac) / (engine.SENSOR_MM[1] / 2.0)
    px = (ud + 1.0) / 2.0 * W
    py = (1.0 - vd) / 2.0 * H
    return px, py, zc, valid


def _triangle_normal_rgb_np(np, Pa, Pb, Pc):
    """카메라 공간 삼각형 (Pa,Pb,Pc) → ControlNet Normal RGB uint8 (양면).

    법선이 카메라를 등지면(dot(n, center) > 0) 뒤집어 항상 카메라를 향하게 한다.
    OpenGL/ControlNet 카메라 공간 관례: n_gl = (nx, ny, -nz) — +Z 가 카메라 쪽 →
    카메라를 정면으로 마주 본 평면은 n_gl=(0,0,1) → (128, 128, 255).
    """
    e1 = Pb - Pa
    e2 = Pc - Pa
    n = np.cross(e1, e2)
    norm = np.linalg.norm(n, axis=1)
    safe = norm > 1e-20
    ns = np.zeros_like(n)
    ns[safe] = n[safe] / norm[safe][:, None]
    center = (Pa + Pb + Pc) / 3.0
    flip = np.einsum("ij,ij->i", ns, center) > 0.0
    ns[flip] = -ns[flip]
    ngl = np.stack([ns[:, 0], ns[:, 1], -ns[:, 2]], axis=-1)
    return np.clip(np.rint((ngl + 1.0) * 127.5), 0.0, 255.0).astype(np.uint8)


def _mesh_raster_np(np, camera_pts, tris, lens, W, H, max_pairs=4_000_000):
    """소프트웨어 삼각형 Z-버퍼 래스터화 (NumPy).

    반환 (zbuf (W*H,) float64 inf=배경, tri_of_pixel (W*H,) int32 −1=배경,
          tri_rgb (K,3) uint8 — tri_of_pixel 은 이 배열의 행 인덱스).
    삼각형마다 화소 바운딩 박스를 만들어 바리센트릭 평가를 한 번에 벡터화하고,
    후보 픽셀을 깊이 내림차순으로 정렬해 할당한다(동일 픽셀은 마지막 = 가장 가까운 것이 남는다).
    """
    N = camera_pts.shape[0]
    px, py, zc, valid = _project_camera_np(np, camera_pts, lens, W, H)
    tri = np.asarray(tris)
    if tri.ndim != 2 or tri.shape[1] != 3:
        raise ValueError(f"triangles must have shape (M, 3), got {tri.shape}")
    tri = tri.astype(np.int64, copy=False)
    tri = tri[(tri >= 0).all(axis=1) & (tri < N).all(axis=1)]
    tri = tri[valid[tri[:, 0]] & valid[tri[:, 1]] & valid[tri[:, 2]]]
    zbuf = np.full(W * H, np.inf, dtype=np.float64)
    tri_of_pixel = np.full(W * H, -1, dtype=np.int32)
    if tri.shape[0] == 0:
        return zbuf, tri_of_pixel, np.zeros((0, 3), np.uint8)
    X = px[tri]
    Y = py[tri]
    Z = zc[tri]
    ix0 = np.maximum(0, np.ceil(X.min(axis=1) - 0.5)).astype(np.int64)
    ix1 = np.minimum(W - 1, np.floor(X.max(axis=1) - 0.5)).astype(np.int64)
    iy0 = np.maximum(0, np.ceil(Y.min(axis=1) - 0.5)).astype(np.int64)
    iy1 = np.minimum(H - 1, np.floor(Y.max(axis=1) - 0.5)).astype(np.int64)
    area2 = (X[:, 1] - X[:, 0]) * (Y[:, 2] - Y[:, 0]) - (X[:, 2] - X[:, 0]) * (Y[:, 1] - Y[:, 0])
    keep = (ix1 >= ix0) & (iy1 >= iy0) & (np.abs(area2) > 1e-9)
    if not keep.any():
        return zbuf, tri_of_pixel, np.zeros((0, 3), np.uint8)
    tri = tri[keep]
    X = X[keep]
    Y = Y[keep]
    Z = Z[keep]
    ix0 = ix0[keep]
    ix1 = ix1[keep]
    iy0 = iy0[keep]
    iy1 = iy1[keep]
    area2 = area2[keep]
    neg = area2 < 0
    if neg.any():                      # 화면 공간에서 면적이 양수(반시계)가 되게 정점 1·2 교환
        for arr in (X, Y, Z):
            arr[neg] = arr[neg][:, [0, 2, 1]]
        area2 = np.abs(area2)
    tri_rgb = _triangle_normal_rgb_np(np, camera_pts[tri[:, 0]], camera_pts[tri[:, 1]],
                                      camera_pts[tri[:, 2]])
    invz = 1.0 / Z
    wx = ix1 - ix0 + 1
    wy = iy1 - iy0 + 1
    counts = wx * wy
    K = tri.shape[0]
    start = 0
    while start < K:
        tail = np.cumsum(counts[start:])
        end = start + int(np.searchsorted(tail, max_pairs, side="right"))
        if end <= start:
            end = start + 1
        end = min(end, K)
        cnt = counts[start:end]
        offs = np.cumsum(cnt) - cnt
        total = int(offs[-1] + cnt[-1])
        tid = np.repeat(np.arange(end - start, dtype=np.int64), cnt)
        local = np.arange(total, dtype=np.int64) - np.repeat(offs, cnt)
        w_loc = np.repeat(wx[start:end], cnt)
        lx = local % w_loc
        ly = local // w_loc
        ix0s = ix0[start:end]
        iy0s = iy0[start:end]
        Xs = X[start:end]
        Ys = Y[start:end]
        invzs = invz[start:end]
        As = area2[start:end]
        Px = ix0s[tid] + lx + 0.5
        Py = iy0s[tid] + ly + 0.5
        x0 = Xs[tid, 0]
        x1 = Xs[tid, 1]
        x2 = Xs[tid, 2]
        y0 = Ys[tid, 0]
        y1 = Ys[tid, 1]
        y2 = Ys[tid, 2]
        inv_a = 1.0 / As[tid]
        w0 = ((x1 - Px) * (y2 - Py) - (y1 - Py) * (x2 - Px)) * inv_a
        w1 = ((x2 - Px) * (y0 - Py) - (y2 - Py) * (x0 - Px)) * inv_a
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if inside.any():
            ti = tid[inside]
            iz = (w0[inside] * invzs[ti, 0] + w1[inside] * invzs[ti, 1]
                  + w2[inside] * invzs[ti, 2])
            z = 1.0 / iz
            pix = (iy0s[ti] + ly[inside]) * W + (ix0s[ti] + lx[inside])
            cand = z <= zbuf[pix]
            if cand.any():
                pc = pix[cand]
                zc_ = z[cand]
                tc = ti[cand] + start
                order = np.argsort(-zc_, kind="stable")   # 먼 것 먼저 → 가까운 것이 나중에 덮는다
                zbuf[pc[order]] = zc_[order]
                tri_of_pixel[pc[order]] = tc[order]
        start = end
    return zbuf, tri_of_pixel, tri_rgb


# ------------------------------------------------------- stdlib sphere path
def _sphere_fragments_py(center_cam, radius, f_px, W, H, out):
    """카메라 공간 구(ray-sphere) → out {pixel_index: (z, (r,g,b))} 에 더 가까운 것만 갱신.

    카메라 원점에서 픽셀 중심을 지나는 광선 d = (vx, vy, 1)(핀홀)로 구 표면의
    앞쪽 교점을 구해 깊이 z(축 방향 거리)와 카메라 공간 법선을 기록한다.
    """
    cx, cy, cz = center_cam
    if radius <= 0.0 or cz - radius <= 0.01:
        return
    scx = W / 2.0 + f_px * cx / cz
    scy = H / 2.0 - f_px * cy / cz
    r_px = f_px * radius / cz
    if scx + r_px < 0 or scx - r_px > W - 1 or scy + r_px < 0 or scy - r_px > H - 1:
        return
    x0 = max(0, int(math.floor(scx - r_px)))
    x1 = min(W - 1, int(math.ceil(scx + r_px)))
    y0 = max(0, int(math.floor(scy - r_px)))
    y1 = min(H - 1, int(math.ceil(scy + r_px)))
    if x1 < x0 or y1 < y0:
        return
    r2 = radius * radius
    c2 = cx * cx + cy * cy + cz * cz
    inv_r = 1.0 / radius
    half_w = W / 2.0
    half_h = H / 2.0
    inv_f = 1.0 / f_px
    for py_ in range(y0, y1 + 1):
        vy = -(py_ + 0.5 - half_h) * inv_f
        vy2 = vy * vy + 1.0
        row = py_ * W
        for px_ in range(x0, x1 + 1):
            vx = (px_ + 0.5 - half_w) * inv_f
            dd = vx * vx + vy2
            dc = vx * cx + vy * cy + cz
            disc = dc * dc - dd * (c2 - r2)
            if disc < 0.0:
                continue
            t = (dc - math.sqrt(disc)) / dd
            if t <= 0.0:
                continue
            nx = (t * vx - cx) * inv_r
            ny = (t * vy - cy) * inv_r
            nz = (t - cz) * inv_r
            rr = int(round((nx + 1.0) * 127.5))
            gg = int(round((ny + 1.0) * 127.5))
            bb = int(round((1.0 - nz) * 127.5))      # n_gl_z = −nz
            rr = 0 if rr < 0 else (255 if rr > 255 else rr)
            gg = 0 if gg < 0 else (255 if gg > 255 else gg)
            bb = 0 if bb < 0 else (255 if bb > 255 else bb)
            p = row + px_
            prev = out.get(p)
            if prev is None or t < prev[0]:
                out[p] = (t, (rr, gg, bb))


def _capsule_spheres_py(joints_by_name, offset, conv, cam_pos):
    """관절 캡슐(CAPSULE_BONES + CAPSULE_BLOBS) → [(center_cam, radius_m), …].

    뼈 구간을 반지름의 절반 간격으로 구를 놓아 캡슐(원기둥+양끝 구)을 근사한다.
    좌표는 엔진 카메라 공간(+z 멀어짐).
    """
    sx = _conv_x_sign(conv)
    cpx, cpy, cpz = cam_pos

    def cam_of(name):
        p = joints_by_name.get(name)
        if p is None:
            return None
        gx = float(p[0]) + offset[0]
        gy = float(p[1]) + offset[1]
        gz = float(p[2]) + offset[2]
        return (sx * gx - cpx, gy - cpy, -gz - cpz)

    spheres = []
    for a_name, b_name, thickness in CAPSULE_BONES:
        a = cam_of(a_name)
        b = cam_of(b_name)
        if a is None or b is None:
            continue
        radius = float(thickness) / 2.0
        dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        spacing = max(radius * 0.5, 1e-4)
        steps = max(2, int(math.ceil(length / spacing)) + 1)
        for i in range(steps):
            u = i / float(steps - 1)
            spheres.append(((a[0] + dx * u, a[1] + dy * u, a[2] + dz * u), radius))
    for name, radius in CAPSULE_BLOBS:
        c = cam_of(name)
        if c is not None:
            spheres.append((c, float(radius)))
    return spheres


def _blade_capsule_spheres_py(blade, offset, conv, cam_pos):
    """블레이드 캡슐(시작→끝 원기둥+양끝 반구) → [(center_cam, radius_m), …].

    몸 캡슐(`_capsule_spheres_py`)과 같은 방식으로 반지름의 절반 간격의 구를 놓는다.
    좌표는 엔티티 로컬 GNM 월드 + offset → 엔진 카메라 공간(+z 멀어짐).
    """
    sx = _conv_x_sign(conv)
    cpx, cpy, cpz = cam_pos

    def cam_of(p):
        gx = float(p[0]) + offset[0]
        gy = float(p[1]) + offset[1]
        gz = float(p[2]) + offset[2]
        return (sx * gx - cpx, gy - cpy, -gz - cpz)

    a = cam_of(blade["start"])
    b = cam_of(blade["end"])
    radius = float(blade["radius_m"])
    dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    spacing = max(radius * 0.5, 1e-4)
    steps = max(2, min(40000, int(math.ceil(length / spacing)) + 1))
    spheres = []
    for i in range(steps):
        u = i / float(steps - 1)
        spheres.append(((a[0] + dx * u, a[1] + dy * u, a[2] + dz * u), radius))
    return spheres


# ------------------------------------------------------------- scene raster
def rasterize_scene(track=None, frame_index=0, *, entities=None, lens_spec=None, camera=None,
                    camera_convention=DEFAULT_CAMERA_CONVENTION, width=960, height=540,
                    silhouette=None, triangles=None,
                    normal_background=DEFAULT_NORMAL_BACKGROUND):
    """장면 전체를 하나의 공유 Z-버퍼로 소프트웨어 래스터화 → 데이터 dict.

    단일 캐릭터: `track`(+선택 `silhouette`/`triangles`, `frame_index`).
    멀티 캐릭터: `entities=[{"name", "offset": [x,y,z](GNM 월드 축 m),
    "vertices", "triangles", "track", "frame_index"}, …]` — 나열 순서가 entity_id(1..)가 되고,
    깊이 비교는 순서와 무관하게 카메라에 가까운 쪽이 이긴다.
    `camera=None` 이면 장면 전체를 담는 `_auto_camera_scene` 프레이밍을 쓴다.

    반환::

      {"schema": "choreo-controlnet-scene/1", "width", "height",
       "camera_convention", "lens", "camera": {pos, focus_m},
       "entity_names": [...], "entity_ids": [1..n], "entity_offsets": [[x,y,z]..],
       "foreground_pixels": int, "depth_min_m", "depth_max_m",
       "near_m", "far_m",                 # 자동 맞춤(전경 min/max ± 여유)
       "normal_background": [r,g,b],
       "depth_m": (H,W) float (m, 배경=inf) | 중첩 list,
       "normal_rgb": (H,W,3) uint8 | 중첩 list,
       "entity_id": (H,W) int (0=배경) | 중첩 list,
       "entity_has_blade": [bool, …], "blade_pixels": int,
       "blade_entity_ids": [int, …],
       "blade_mask": (H,W) bool (가시 블레이드 픽셀만 True) | 중첩 list,
       "backend": "numpy"|"stdlib"}

    NumPy 가 있으면 ndarray, 없으면 중첩 Python list 를 돌려준다. 메시 삼각형 래스터화는
    NumPy 가 필요하고(없으면 ImportError), meshes 가 없으면 관절 캡슐 폴백이 NumPy 없이
    동작한다.
    """
    conv = _check_convention(camera_convention)
    W, H = int(width), int(height)
    if W <= 0 or H <= 0:
        raise ValueError(f"width/height must be positive, got {width!r}x{height!r}")
    bg = _check_rgb(normal_background, "normal_background")
    specs = _normalize_scene_entities(track, frame_index, silhouette, triangles, entities)
    lens = engine.resolve_lens(_scene_lens_spec(specs, lens_spec))
    if camera is None:
        cam = {**engine.DEFAULT_CAMERA, **_auto_camera_scene(specs, lens, conv)}
    else:
        cam = {**engine.DEFAULT_CAMERA, **camera}
    cam_pos = tuple(float(v) for v in cam["pos"])
    has_mesh = any(_entity_vertices_for_frame(e) is not None for e in specs)
    np = _try_import_numpy()
    if has_mesh and np is None:
        raise ImportError(MESH_REQUIRES_NUMPY_MESSAGE)
    f_px = float(lens["focal_mm"]) / engine.SENSOR_MM[0] * W

    if np is not None:
        depth = np.full((H, W), np.inf, dtype=np.float64)
        normal = np.zeros((H, W, 3), dtype=np.uint8)
        if bg != (0, 0, 0):
            normal[:, :] = bg
        ids = np.zeros((H, W), dtype=np.int32)
        blade_mask = np.zeros((H, W), dtype=bool)

        def merge_frag(frag, eid, is_blade=False):
            if not frag:
                return
            n_f = len(frag)
            keys = np.fromiter(frag.keys(), dtype=np.int64, count=n_f)
            zs = np.fromiter((v[0] for v in frag.values()), dtype=np.float64, count=n_f)
            rgbs = np.array([v[1] for v in frag.values()], dtype=np.uint8)
            rows = keys // W
            cols = keys % W
            better = zs < depth[rows, cols]
            if better.any():
                r_ = rows[better]
                c_ = cols[better]
                depth[r_, c_] = zs[better]
                normal[r_, c_] = rgbs[better]
                ids[r_, c_] = eid
                blade_mask[r_, c_] = is_blade

        def merge_blade(e, eid):
            blade = e.get("blade")
            if blade is None:
                return
            bfrag = {}
            for center, radius in _blade_capsule_spheres_py(blade, e["offset"], conv, cam_pos):
                _sphere_fragments_py(center, radius, f_px, W, H, bfrag)
            merge_frag(bfrag, eid, True)

        for eid, e in enumerate(specs, start=1):
            verts = _entity_vertices_for_frame(e)
            if verts is not None:
                P = _gnm_to_camera_points_np(np, verts, e["offset"], conv, cam_pos)
                if e["triangles"] is not None:
                    zbuf_l, tri_l, rgb_l = _mesh_raster_np(np, P, e["triangles"], lens, W, H)
                    zbuf_l = zbuf_l.reshape(H, W)
                    tri_l = tri_l.reshape(H, W)
                    cover = zbuf_l < depth
                    if cover.any():
                        depth[cover] = zbuf_l[cover]
                        normal[cover] = rgb_l[tri_l[cover]]
                        ids[cover] = eid
                        blade_mask[cover] = False
                else:
                    frag = {}
                    for p in P:      # 삼각형 없는 정점만 → 작은 점 구체 프록시
                        _sphere_fragments_py((float(p[0]), float(p[1]), float(p[2])),
                                             POINT_RADIUS_M, f_px, W, H, frag)
                    merge_frag(frag, eid)
            else:
                names, joints, _total = _entity_joints(e)
                jn = {n: joints[i] for i, n in enumerate(names)}
                frag = {}
                for center, radius in _capsule_spheres_py(jn, e["offset"], conv, cam_pos):
                    _sphere_fragments_py(center, radius, f_px, W, H, frag)
                merge_frag(frag, eid)
            merge_blade(e, eid)
        fg_mask = np.isfinite(depth)
        fg = int(fg_mask.sum())
        if fg:
            dmin = float(depth[fg_mask].min())
            dmax = float(depth[fg_mask].max())
        else:
            dmin = dmax = None
        blade_pixels = int(blade_mask.sum())
        if blade_pixels:
            blade_ids = sorted({int(v) for v in np.unique(ids[blade_mask])})
        else:
            blade_ids = []
        depth_out, normal_out, ids_out = depth, normal, ids
        blade_out = blade_mask
        backend = "numpy"
    else:
        depth_flat = [math.inf] * (W * H)
        normal_flat = bytearray(bytes(bg) * (W * H)) if bg != (0, 0, 0) else bytearray(W * H * 3)
        ids_flat = [0] * (W * H)
        blade_flat = bytearray(W * H)
        for eid, e in enumerate(specs, start=1):
            names, joints, _total = _entity_joints(e)
            jn = {n: joints[i] for i, n in enumerate(names)}
            frag = {}
            for center, radius in _capsule_spheres_py(jn, e["offset"], conv, cam_pos):
                _sphere_fragments_py(center, radius, f_px, W, H, frag)
            for p, (z, rgb) in frag.items():
                if z < depth_flat[p]:
                    depth_flat[p] = z
                    normal_flat[p * 3:p * 3 + 3] = bytes(rgb)
                    ids_flat[p] = eid
                    blade_flat[p] = 0
            blade = e.get("blade")
            if blade is not None:
                bfrag = {}
                for center, radius in _blade_capsule_spheres_py(blade, e["offset"], conv,
                                                                cam_pos):
                    _sphere_fragments_py(center, radius, f_px, W, H, bfrag)
                for p, (z, rgb) in bfrag.items():
                    if z < depth_flat[p]:
                        depth_flat[p] = z
                        normal_flat[p * 3:p * 3 + 3] = bytes(rgb)
                        ids_flat[p] = eid
                        blade_flat[p] = 1
        fg_idx = [i for i, z in enumerate(depth_flat) if math.isfinite(z)]
        fg = len(fg_idx)
        if fg:
            zs_fg = [depth_flat[i] for i in fg_idx]
            dmin = min(zs_fg)
            dmax = max(zs_fg)
        else:
            dmin = dmax = None
        depth_out = [depth_flat[r * W:(r + 1) * W] for r in range(H)]
        ids_out = [ids_flat[r * W:(r + 1) * W] for r in range(H)]
        normal_out = [[list(normal_flat[(r * W + c) * 3:(r * W + c) * 3 + 3])
                       for c in range(W)] for r in range(H)]
        blade_pixels = sum(blade_flat)
        blade_ids = sorted({ids_flat[i] for i in range(W * H) if blade_flat[i]})
        blade_out = [[bool(blade_flat[r * W + c]) for c in range(W)] for r in range(H)]
        backend = "stdlib"

    if dmin is not None:
        rng = dmax - dmin
        margin = max(0.02 * rng, 0.01) if rng > 0 else 0.05
        near_auto = dmin - margin
        far_auto = dmax + margin
    else:
        near_auto, far_auto = 0.0, 1.0
    return {
        "schema": SCENE_SCHEMA,
        "camera_convention": conv,
        "width": W,
        "height": H,
        "lens": {**lens, "sensor_mm": list(engine.SENSOR_MM),
                 "image_px": list(engine.IMAGE_PX)},
        "camera": {"pos": list(cam_pos), "focus_m": cam.get("focus_m")},
        "entity_names": [e["name"] for e in specs],
        "entity_ids": list(range(1, len(specs) + 1)),
        "entity_offsets": [list(e["offset"]) for e in specs],
        "foreground_pixels": fg,
        "depth_min_m": dmin,
        "depth_max_m": dmax,
        "near_m": near_auto,
        "far_m": far_auto,
        "normal_background": list(bg),
        "depth_m": depth_out,
        "normal_rgb": normal_out,
        "entity_id": ids_out,
        "entity_has_blade": [e.get("blade") is not None for e in specs],
        "blade_mask": blade_out,
        "blade_pixels": blade_pixels,
        "blade_entity_ids": blade_ids,
        "backend": backend,
    }


# ------------------------------------------------------------ PNG writers
def _depth_map_values(raster, near_m, far_m, bit_depth):
    """깊이 버퍼 → 0..maxv 정수. 근거리=최대(흰색), 원거리=0(검정), 배경도 0."""
    maxv = 255 if bit_depth == 8 else 65535
    near = raster["near_m"] if near_m is None else float(near_m)
    far = raster["far_m"] if far_m is None else float(far_m)
    if not (math.isfinite(near) and math.isfinite(far)):
        raise ValueError(f"near_m/far_m must be finite, got near_m={near!r}, far_m={far!r}")
    if far <= near:
        raise ValueError(f"far_m must be greater than near_m, got near_m={near!r}, far_m={far!r}")
    span = far - near
    depth = raster["depth_m"]
    if isinstance(depth, list):
        out = []
        for row in depth:
            vals = []
            for z in row:
                if not math.isfinite(z):
                    vals.append(0)
                    continue
                v = 1.0 - (z - near) / span
                v = 0.0 if v < 0.0 else (1.0 if v > 1.0 else v)
                vals.append(int(round(v * maxv)))
            out.append(vals)
        return out
    np = _try_import_numpy()
    v = 1.0 - (depth - near) / span
    v = np.clip(v, 0.0, 1.0)
    v = np.where(np.isfinite(depth), v, 0.0)
    dtype = np.uint8 if bit_depth == 8 else np.uint16
    return np.rint(v * maxv).astype(dtype)


def render_depth_png(track, frame_index, out_path, *, lens_spec=None, camera=None,
                     camera_convention=DEFAULT_CAMERA_CONVENTION, width=960, height=540,
                     silhouette=None, triangles=None, entities=None,
                     near_m=None, far_m=None, bit_depth=8):
    """ControlNet Depth 패스 PNG. 반환: out_path.

    근거리 = 흰색(255 / 65535), 원거리 = 검정(0), 배경 = 0.
    bit_depth=8 → 모드 "L" 8-bit PNG, bit_depth=16 → 모드 "I;16" 16-bit grayscale PNG.
    near_m/far_m 를 생략하면 `rasterize_scene` 의 자동 맞춤(전경 min/max ± 여유)을 쓰고,
    명시하면 near_m 에서 최대값(흰색)·far_m 에서 0(검정)이 된다.
    단일(track, silhouette, triangles) 또는 멀티(entities=…) 인터페이스.
    """
    if bit_depth not in DEPTH_BIT_DEPTHS:
        raise ValueError(f"bit_depth must be one of {DEPTH_BIT_DEPTHS}, got {bit_depth!r}")
    Image, _ImageDraw = _require_pil()
    raster = rasterize_scene(track, frame_index, entities=entities, lens_spec=lens_spec,
                             camera=camera, camera_convention=camera_convention,
                             width=width, height=height, silhouette=silhouette,
                             triangles=triangles)
    vals = _depth_map_values(raster, near_m, far_m, bit_depth)
    W, H = raster["width"], raster["height"]
    if bit_depth == 8:
        if isinstance(vals, list):
            img = Image.frombytes("L", (W, H), bytes(v for row in vals for v in row))
        else:
            img = Image.fromarray(vals)                    # uint8 2D → "L"
    else:
        if isinstance(vals, list):
            buf = array.array("H", (v for row in vals for v in row))
            if sys.byteorder == "big":
                buf.byteswap()                             # PNG 16-bit 은 빅 엔디언
            img = Image.frombytes("I;16", (W, H), buf.tobytes())
        else:
            img = Image.fromarray(vals)                    # uint16 2D → "I;16"
    _ensure_parent(out_path)
    img.save(out_path)
    return str(out_path)


def render_normal_png(track, frame_index, out_path, *, lens_spec=None, camera=None,
                      camera_convention=DEFAULT_CAMERA_CONVENTION, width=960, height=540,
                      silhouette=None, triangles=None, entities=None,
                      background=DEFAULT_NORMAL_BACKGROUND):
    """ControlNet Normal 패스 RGB PNG. 반환: out_path.

    카메라 공간 법선 (nx, ny, nz) → ((n + 1) * 127.5). +X(화면 오른쪽)=빨강,
    +Y(위)=초록, +Z(카메라 쪽)=파랑. 카메라를 마주 본 평면 ≈ (128, 128, 255).
    법선은 양면(감기 방향 무관하게 카메라를 향하게 뒤집힘). 배경 기본 (0, 0, 0).
    """
    Image, _ImageDraw = _require_pil()
    raster = rasterize_scene(track, frame_index, entities=entities, lens_spec=lens_spec,
                             camera=camera, camera_convention=camera_convention,
                             width=width, height=height, silhouette=silhouette,
                             triangles=triangles, normal_background=background)
    rgb = raster["normal_rgb"]
    W, H = raster["width"], raster["height"]
    if isinstance(rgb, list):
        img = Image.frombytes("RGB", (W, H),
                              bytes(v for row in rgb for px in row for v in px))
    else:
        img = Image.fromarray(rgb)                         # (H, W, 3) uint8 → "RGB"
    _ensure_parent(out_path)
    img.save(out_path)
    return str(out_path)


def _default_id_palette(n):
    """나열 순서대로 밝은→어두운 회색. 2명이면 [255, 128], 1명이면 [255]."""
    return [int(round(255.0 * (n - i) / n)) for i in range(n)]


def render_id_mask_png(track, frame_index, out_path, *, lens_spec=None, camera=None,
                       camera_convention=DEFAULT_CAMERA_CONVENTION, width=960, height=540,
                       silhouette=None, triangles=None, entities=None, palette=None):
    """엔티티별 ID 마스크 PNG (모드 "L", 0=배경). 반환: out_path.

    공유 Z-버퍼로 앞 엔티티가 뒤 엔티티를 정확히 잘라낸다. 픽셀 값은 엔티티 나열
    순서의 `palette[i]`(기본 `_default_id_palette`: 2명이면 255·128).
    """
    Image, _ImageDraw = _require_pil()
    raster = rasterize_scene(track, frame_index, entities=entities, lens_spec=lens_spec,
                             camera=camera, camera_convention=camera_convention,
                             width=width, height=height, silhouette=silhouette,
                             triangles=triangles)
    n = len(raster["entity_names"])
    if palette is None:
        pal = _default_id_palette(n)
    else:
        pal = [int(v) for v in palette]
        if len(pal) < n:
            raise ValueError(f"palette needs {n} values (one per entity), got {len(pal)}")
        for v in pal[:n]:
            if not 1 <= v <= 255:
                raise ValueError(f"palette values must be in 1..255 (0 is background), got {v}")
    ids = raster["entity_id"]
    W, H = raster["width"], raster["height"]
    if isinstance(ids, list):
        raw = bytes(0 if i == 0 else pal[i - 1] for row in ids for i in row)
        img = Image.frombytes("L", (W, H), raw)
    else:
        np = _try_import_numpy()
        lut = np.zeros(n + 1, dtype=np.uint8)
        for i, v in enumerate(pal[:n]):
            lut[i + 1] = v
        img = Image.fromarray(lut[ids])
    _ensure_parent(out_path)
    img.save(out_path)
    return str(out_path)


# ================================================================== Stage 3
# 멀티캐릭터 OpenPose 가림(공유 Z-버퍼) · 가림 칼날 레이어

def _raster_value(buf, y, x):
    """rasterize_scene 버퍼(ndarray 또는 중첩 list)에서 픽셀 값 하나를 읽는다."""
    return buf[y][x]


def _openpose_scene_build(entities, *, lens_spec=None, camera=None,
                          camera_convention=DEFAULT_CAMERA_CONVENTION,
                          width=960, height=540, format="coco18",
                          occlusion_margin_m=DEFAULT_OCCLUSION_MARGIN_M,
                          mask_occluded=True):
    """(data dict, raster dict) — `export_openpose_scene_data` 와 `render_openpose_scene_png` 공통 코어."""
    fmt = normalize_format(format)
    conv = _check_convention(camera_convention)
    if not isinstance(entities, (list, tuple)) or not entities:
        raise ValueError("entities must be a non-empty list of entity dicts")
    if isinstance(occlusion_margin_m, bool) or not isinstance(occlusion_margin_m, (int, float)) \
            or not math.isfinite(occlusion_margin_m) or occlusion_margin_m < 0:
        raise ValueError(f"occlusion_margin_m must be >= 0, got {occlusion_margin_m!r}")
    margin = float(occlusion_margin_m)
    W, H = int(width), int(height)
    if W <= 0 or H <= 0:
        raise ValueError(f"width/height must be positive, got {width!r}x{height!r}")
    specs = _normalize_scene_entities(None, 0, None, None, entities)
    for i, e in enumerate(specs):
        if e["track"] is None:
            raise ValueError(
                f"entity {e['name']!r} needs a 'track' (gnm-pose-track/1) for OpenPose keypoints")
    raster = rasterize_scene(None, 0, entities=entities, lens_spec=lens_spec, camera=camera,
                             camera_convention=conv, width=W, height=H)
    lens = raster["lens"]
    cam = {"pos": tuple(raster["camera"]["pos"]), "focus_m": raster["camera"]["focus_m"]}
    table = _TABLES[fmt]
    spec = table["spec"]

    # keypoint_sources 는 첫 엔티티 트랙 기준(단일 export 와 같은 형식)
    first_names = set(pose_sheet._track_parts(specs[0]["track"])[0])
    sources = []
    for kp_name, kind, src in spec:
        entry = {"keypoint": kp_name, "kind": kind or "missing", "joints": list(src)}
        if kind is not None:
            missing = [s for s in src if s not in first_names]
            if missing:
                entry["kind"] = "missing"
                entry["missing_joints"] = missing
        sources.append(entry)

    entity_entries = []
    warnings = []
    total_kp = 0
    total_occ = 0
    by_entity = []
    for i, e in enumerate(specs):
        eid = i + 1
        trk = e["track"]
        names, _parents, world, _fps, total = pose_sheet._track_parts(trk)
        idx = {n: j for j, n in enumerate(names)}
        k = e["frame_index"]
        joints = world[k]
        ox, oy, oz = e["offset"]
        kps_raw = []
        kps = []
        depths = []
        occluded_flags = []
        occ_count = 0
        behind = 0
        kp_total = 0
        for _name, kind, src in spec:
            jidx = ([idx[s] for s in src]
                    if kind is not None and all(s in idx for s in src) else None)
            if jidx is None:
                kps_raw.append(None)
                kps.append(None)
                depths.append(None)
                occluded_flags.append(False)
                continue
            wx = sum(joints[j][0] for j in jidx) / len(jidx) + ox
            wy = sum(joints[j][1] for j in jidx) / len(jidx) + oy
            wz = sum(joints[j][2] for j in jidx) / len(jidx) + oz
            proj = engine.project(pose_sheet.to_choreo_point((wx, wy, wz), conv), lens, cam)
            scr = proj["screen"]
            kd = proj["depth_m"]
            if scr is None:
                kps_raw.append(None)
                kps.append(None)
                depths.append(None)
                occluded_flags.append(False)
                behind += 1
                continue
            kp_total += 1
            occ = False
            if 0.0 <= scr[0] < engine.IMAGE_PX[0] and 0.0 <= scr[1] < engine.IMAGE_PX[1]:
                ix = min(W - 1, max(0, int(scr[0] * W / float(engine.IMAGE_PX[0]))))
                iy = min(H - 1, max(0, int(scr[1] * H / float(engine.IMAGE_PX[1]))))
                z_buf = float(_raster_value(raster["depth_m"], iy, ix))
                id_buf = int(_raster_value(raster["entity_id"], iy, ix))
                if id_buf != 0 and id_buf != eid and math.isfinite(z_buf) \
                        and z_buf < float(kd) - margin:
                    occ = True
            raw = [float(scr[0]), float(scr[1])]
            kps_raw.append(raw)
            kps.append(None if (occ and mask_occluded) else list(raw))
            depths.append(float(kd))
            occluded_flags.append(occ)
            if occ:
                occ_count += 1
        total_kp += kp_total
        total_occ += occ_count
        if behind:
            warnings.append(f"entity {e['name']!r}: {behind} keypoint(s) behind camera")
        entity_entries.append({
            "id": eid,
            "name": e["name"],
            "frame_index": k,
            "keypoints": kps,
            "keypoints_raw": kps_raw,
            "depths_m": depths,
            "occluded": occluded_flags,
            "occluded_count": occ_count,
            "has_blade": e.get("blade") is not None,
        })
        by_entity.append({"id": eid, "name": e["name"],
                          "keypoints_total": kp_total, "occluded": occ_count})

    data = {
        "schema": OPENPOSE_SCENE_SCHEMA,
        "format": fmt,
        "camera_convention": conv,
        "coordinate_space": "image_px",
        "image_px": list(engine.IMAGE_PX),
        "raster_px": [W, H],
        "occlusion_margin_m": margin,
        "mask_occluded": bool(mask_occluded),
        "occlusion_test": "shared_z_buffer",
        "lens": {**lens, "sensor_mm": list(engine.SENSOR_MM),
                 "image_px": list(engine.IMAGE_PX)},
        "camera": {"pos": list(raster["camera"]["pos"]),
                   "focus_m": raster["camera"]["focus_m"]},
        "entity_names": [e["name"] for e in specs],
        "entity_ids": list(range(1, len(specs) + 1)),
        "entity_frames": [e["frame_index"] for e in specs],
        "keypoint_names": [s[0] for s in spec],
        "keypoint_colors": [list(c) for c in table["keypoint_colors"]],
        "keypoint_sources": sources,
        "limbs": [list(p) for p in table["limbs"]],
        "limb_colors": [list(c) for c in table["limb_colors"]],
        "entities": entity_entries,
        "occlusion": {
            "test": "shared_z_buffer",
            "margin_m": margin,
            "mask_occluded": bool(mask_occluded),
            "keypoints_total": total_kp,
            "keypoints_occluded": total_occ,
            "by_entity": by_entity,
        },
        "blade": {
            "pixels": int(raster.get("blade_pixels", 0)),
            "entity_ids": list(raster.get("blade_entity_ids", [])),
            "entity_has_blade": list(raster.get("entity_has_blade", [])),
        },
        "warnings": warnings,
    }
    return data, raster


def export_openpose_scene_data(entities, *, lens_spec=None, camera=None,
                               camera_convention=DEFAULT_CAMERA_CONVENTION,
                               width=960, height=540, format="coco18",
                               occlusion_margin_m=DEFAULT_OCCLUSION_MARGIN_M,
                               mask_occluded=True):
    """멀티캐릭터 장면의 OpenPose 키포인트 JSON dict (순수 stdlib, JSON 직렬화 가능).

    `entities=[{"name", "track", "offset": [x,y,z](m), "frame_index", "blade", …}, …]`
    각 엔티티의 키포인트를 `rasterize_scene` 공유 Z-버퍼로 가린다. 키포인트 화소의
    최근접 엔티티가 **다른 엔티티**(`entity_id != own_id`)이고 그 깊이가
    `keypoint_depth - occlusion_margin_m` 보다 가까우면 `occluded: true`.
    `mask_occluded=True`(기본)면 `keypoints` 배열의 그 슬롯이 `None` 이 되어
    렌더링에서 림·관절을 아예 그리지 않는다. `False` 면 `keypoints == keypoints_raw`
    (엑스레이 디버그)이고 `occluded` 플래그만 남는다.

    반환::

      {"schema": "choreo-controlnet-openpose-scene/1", "format", "camera_convention",
       "coordinate_space": "image_px", "image_px": [1920, 1080], "raster_px": [W, H],
       "occlusion_margin_m", "mask_occluded", "occlusion_test": "shared_z_buffer",
       "lens", "camera", "entity_names", "entity_ids", "entity_frames",
       "keypoint_names", "keypoint_colors", "keypoint_sources", "limbs", "limb_colors",
       "entities": [{"id", "name", "frame_index", "keypoints", "keypoints_raw",
                     "depths_m", "occluded": [bool…], "occluded_count", "has_blade"}],
       "occlusion": {"test", "margin_m", "mask_occluded", "keypoints_total",
                     "keypoints_occluded", "by_entity": [{id, name, keypoints_total, occluded}]},
       "blade": {"pixels", "entity_ids", "entity_has_blade"},
       "warnings": [...]}
    """
    data, _raster = _openpose_scene_build(
        entities, lens_spec=lens_spec, camera=camera, camera_convention=camera_convention,
        width=width, height=height, format=format, occlusion_margin_m=occlusion_margin_m,
        mask_occluded=mask_occluded)
    return data


def _visible_mask_image(ids, eid, width, height):
    """공유 Z-버퍼 entity_id → 이 엔티티 레이어가 보일 픽셀 마스크 "L"(255 보임 / 0 가림).

    그 픽셀의 최근접 엔티티가 자기 자신(eid) 또는 배경(0)이면 보이고, 다른 엔티티가
    앞을 막았으면 0 이다.
    """
    Image, _ImageDraw = _require_pil()
    if isinstance(ids, list):
        raw = bytes(255 if (int(v) == eid or int(v) == 0) else 0
                    for row in ids for v in row)
        return Image.frombytes("L", (width, height), raw)
    np = _try_import_numpy()
    arr = np.asarray(ids)
    visible = (arr == eid) | (arr == 0)
    return Image.fromarray((visible.astype(np.uint8) * 255))


def _write_blade_layer_from_raster(raster, out_path, color=(255, 255, 255)):
    """raster["blade_mask"] → RGB PNG (검정 배경 + 가시 블레이드 픽셀만 color)."""
    Image, _ImageDraw = _require_pil()
    col = _check_rgb(color, "color")
    mask = raster["blade_mask"]
    W, H = raster["width"], raster["height"]
    if isinstance(mask, list):
        raw = bytes(c for row in mask for v in row
                    for c in (col if v else (0, 0, 0)))
        img = Image.frombytes("RGB", (W, H), raw)
    else:
        np = _try_import_numpy()
        arr = np.zeros((H, W, 3), dtype=np.uint8)
        arr[mask] = col
        img = Image.fromarray(arr)
    _ensure_parent(out_path)
    img.save(out_path)
    return str(out_path)


def render_openpose_scene_png(entities, out_path, *, lens_spec=None, camera=None,
                              camera_convention=DEFAULT_CAMERA_CONVENTION,
                              width=960, height=540, format="coco18",
                              occlusion_margin_m=DEFAULT_OCCLUSION_MARGIN_M,
                              mask_occluded=True, limb_width=None, joint_radius=None,
                              alpha=DEFAULT_LIMB_ALPHA, supersample=2,
                              blade_out_path=None):
    """멀티캐릭터 OpenPose RGB PNG (검정 배경). 반환: out_path.

    `export_openpose_scene_data` 의 가림 처리된 키포인트로 엔티티별 레이어를 그리고,
    `mask_occluded=True` 면 공유 Z-버퍼 `entity_id` 로 픽셀 단위 가림도 적용한다
    (다른 엔티티가 앞을 막은 픽셀에는 이 엔티티의 림·관절 잉크가 침범하지 않는다).
    `camera=None` 이면 장면 자동 카메라(`rasterize_scene`)를 쓴다.
    `blade_out_path` 를 주면 같은 장면·카메라의 가림 칼날 레이어도 저장한다.
    """
    Image, ImageDraw = _require_pil()
    from PIL import ImageChops
    fmt = normalize_format(format)
    conv = _check_convention(camera_convention)
    data, raster = _openpose_scene_build(
        entities, lens_spec=lens_spec, camera=camera, camera_convention=conv,
        width=width, height=height, format=fmt, occlusion_margin_m=occlusion_margin_m,
        mask_occluded=mask_occluded)
    limbs = data["limbs"]
    limb_colors = data["limb_colors"]
    kp_colors = data["keypoint_colors"]
    ss = max(1, int(supersample))
    fw, fh = int(width), int(height)
    W, H = fw * ss, fh * ss
    sx, sy = W / float(engine.IMAGE_PX[0]), H / float(engine.IMAGE_PX[1])
    thick = limb_width if limb_width is not None else max(2.0, 8.0 * fw / 512.0)
    tw = max(1.0, round(float(thick) * ss))
    a = max(0, min(255, round(255 * float(alpha))))
    jr = (joint_radius if joint_radius is not None else max(2.0, 4.0 * fw / 512.0)) * ss
    r_ = tw / 2.0

    base = Image.new("RGBA", (fw, fh), (0, 0, 0, 255))
    ids = raster["entity_id"]
    for ent in data["entities"]:
        eid = ent["id"]
        kps = ent["keypoints"]
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        for i, (a_idx, b_idx) in enumerate(limbs):
            pa, pb = kps[a_idx], kps[b_idx]
            if pa is None or pb is None:
                continue
            col = limb_colors[i % len(limb_colors)]
            rgba = (col[0], col[1], col[2], a)
            p1 = (pa[0] * sx, pa[1] * sy)
            p2 = (pb[0] * sx, pb[1] * sy)
            try:
                ld.line([p1, p2], fill=rgba, width=int(round(tw)), joint="curve")
            except TypeError:
                ld.line([p1, p2], fill=rgba, width=int(round(tw)))
            for x, y in (p1, p2):
                ld.ellipse([x - r_, y - r_, x + r_, y + r_], fill=rgba)
        for j, p in enumerate(kps):
            if p is None:
                continue
            col = kp_colors[j % len(kp_colors)]
            x, y = p[0] * sx, p[1] * sy
            ld.ellipse([x - jr, y - jr, x + jr, y + jr],
                       fill=(col[0], col[1], col[2], 255))
        if ss > 1:
            layer = layer.resize((fw, fh), Image.LANCZOS)
        if mask_occluded:
            vis = _visible_mask_image(ids, eid, fw, fh)
            layer.putalpha(ImageChops.multiply(layer.getchannel("A"), vis))
        base.alpha_composite(layer)
    img = base.convert("RGB")
    _ensure_parent(out_path)
    img.save(out_path)
    if blade_out_path is not None:
        _write_blade_layer_from_raster(raster, blade_out_path)
    return str(out_path)


def render_blade_layer_occluded_png(track, frame_index, out_path, *, entities=None,
                                    lens_spec=None, camera=None,
                                    camera_convention=DEFAULT_CAMERA_CONVENTION,
                                    width=960, height=540, color=(255, 255, 255)):
    """가림 처리된 무기/칼날 레이어 RGB PNG (검정 배경 + 가시 블레이드 `color`).

    블레이드 캡슐을 장면의 공유 Z-buffer 에 래스터화하므로 앞 엔티티(예: 앞사람
    몸통)가 깊이에서 이긴 픽셀은 블레이드가 지워진다 — 몸통이 칼날을 고운 빈자리로
    잘라낸다. `entities=[…]` 가 없으면 `track` 의 `blade_tip` 링크로 지금
    `frame_index` 의 블레이드 캡슐을 만든다. `camera=None` 이면 자동 카메라.
    """
    Image, _ImageDraw = _require_pil()
    conv = _check_convention(camera_convention)
    _check_rgb(color, "color")
    if entities is None:
        if track is None:
            raise ValueError("render_blade_layer_occluded_png needs track or entities")
        ents = [{"name": "gnm", "track": track, "frame_index": int(frame_index)}]
    else:
        ents = entities
    raster = rasterize_scene(None, 0, entities=ents, lens_spec=lens_spec, camera=camera,
                             camera_convention=conv, width=width, height=height)
    return _write_blade_layer_from_raster(raster, out_path, color=color)
