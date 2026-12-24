# GNM 브리지·포즈시트 명세 (2026-12-22)

출처: 타당성 리포트 `work/gnm-feasibility/REPORT-20261222-gnm-body-numpy-feasibility.md`
(google/GNM main `69a73d4`, google-gnm 3.0.0, HF `google/gnm-v4` `v4_0/gnm_body.npz` 실측).

`gnm_bridge.py`·`pose_sheet.py` 는 choreo 의 **선택 모듈**이다. choreo 코어는 계속 표준
라이브러리만 쓰며, 선택 의존성(numpy·google-gnm·Pillow)이 없어도 기존 테스트 전부 통과한다.
`gnm_bridge` 는 import 시점에 아무 무거운 모듈도 읽지 않고, 필요할 때 설치 안내문이 담긴
`ImportError` 를 낸다.

## 외부 연동·라이선스

- `google/GNM`(github.com/google/GNM) 코드·가중치 모두 Apache-2.0, HF gated=false.
  choreo 자체 라이선스(PolyForm Noncommercial 1.0.0)는 유지한다. GNM 코드·가중치는 재배포하지
  않고 사용자 환경에서 설치·다운로드한다.
- 설치(NumPy-only, TensorFlow 불필요):

  ```sh
  git clone https://github.com/google/GNM && pip install --no-deps ./GNM
  pip install numpy absl-py etils jaxtyping typing_extensions immutabledict scipy pillow
  ```

- 모델 탐색 순서: `path=` → `cache_dir=` → `$GNM_CACHE_DIR` → `~/.cache/gnm/models/v4_0/gnm_body.npz`.
  없으면 `load_full_model()` 이 `GNM.from_remote()` 로 내려받고, `load_skeleton()` 은
  FileNotFoundError 로 받을 곳을 알려 준다.

## `gnm_bridge.py`

| 함수/객체 | 역할 |
| :--- | :--- |
| `load_skeleton(path=None, cache_dir=None)` | npz 에서 7키만 zipfile 로 읽어 `Skeleton` (0.74MB, ~0.03s) |
| `skeleton_from_model(model)` | 전체 google-gnm `GNM` 모델을 `Skeleton` 으로 감싼다 |
| `load_full_model(path=None, cache_dir=None)` | 전체 메시 모델 `gnm_numpy.GNM` (1.7s, ~480MB RSS) |
| `posed_vertices(model, rotations, identity=None, expression=None, translation=None)` | 전체 정점 (…, 37105, 3), GNM 월드 |
| `local_axis_world_direction(skeleton, joint, k)` | bone_aligned 로컬 축 k 의 월드 방향 B_j[:, k] |
| `world_axis_to_bone_aligned(skeleton, joint, world_axis, angle_rad)` | r_bone = B_j^T (θ â) |
| `bone_aligned_to_world_aligned(skeleton, rotations)` / `world_aligned_to_bone_aligned(...)` | r_world = B_j r_bone (배치 (…, 64, 3)) |
| `gnm_to_choreo_point(p)` / `gnm_to_choreo_points(ps)` / `gnm_to_choreo_array(a)` | (x,y,z) → (−x, y, −z) |
| `choreo_to_gnm_point(p)` / `choreo_to_gnm_points(ps)` | 역변환(같은 180° 요 회전) |
| `local_angular_speeds(rotations, fps)` | 자기 채널 각속도 (T, 64) rad/s |
| `local_world_rotation_matrices(skeleton, rotations)` | 입력 (…, J, 3) axis-angle → (local, world) 회전행렬 (…, J, 3, 3), GNM 월드 축 |
| `rotation_matrices_to_quaternions(m)` / `quaternions_to_rotation_matrices(q)` | (…, 3, 3) ↔ (…, 4) 단위 쿼터니언 `[x, y, z, w]` (Hamilton) |
| `default_links(side="left", blade_length_m=0.9, blade_aim=None)` | 4링크 채널 관절 + 대표점 규칙 |
| `fk_track(skeleton, rotations, identity=None, translation=None, fps=30.0, links=None)` | `gnm-pose-track/1` dict |
| `save_track(track, path)` / `load_track(path)` | JSON 입출력 (stdlib) |

### `Skeleton` (부분 로드 키 7개)

`template_joint_positions` (64,3) · `joint_identity_basis` (352,64,3) · `joint_parent_indices` (64,)
· `joint_names` (64,) · `bone_aligned_template_joint_orientations` (64,3,3) ·
`skeletal_pca_mapping` (61,61) · `template_vertex_positions` (37105,3).
메타(version 4.0, variant body, rotation_frame bone_aligned)도 100B 미만으로 함께 읽는다.
메서드: `index(joint)`, `bind_joints(identity=None)`, `fk_transforms(...)`,
`fk_world_joints(...)`, `local_axis_world_direction(...)`, `world_axis_to_bone_aligned(...)`,
`bone_axis_to_world_aligned(...)`, `bone_aligned_to_world_rotations(...)`,
`world_aligned_to_bone_aligned_rotations(...)`. FK 는 `gnm.shape.gnm_common.joint_transforms_world`
를 그대로 불러(우리가 B 변환만 선행) google-gnm 전체 모델과 float32 비트 동일(최대 차 0.0)을 실측했다.

### `gnm-pose-track/1` 스키마

```json
{"schema": "gnm-pose-track/1", "coordinate_frame": "gnm_world",
 "rotation_frame": "bone_aligned", "fps": 60.0, "frames": 31,
 "joint_names": ["hips", "…64"], "joint_parents": [-1, 0, "…64 (root -1)"],
 "world_joints": [[[x, y, z], "…64"], "…T"],          // GNM 월드 m (+x 왼쪽·+y 위·+z 정면)
 "local_angular_speeds": [[s, "…64"], "…T"],            // rad/s, 자기 채널 로컬 회전 각속도
 "rotation_channels": {"local": "local_rotations_xyzw", "world": "world_rotations_xyzw",
                       "quaternion_order": "xyzw", "convention": "world_aligned_local"},
 "local_rotations_xyzw": [[[x, y, z, w], "…64"], "…T"], // 관절 로컬 회전 (부모 기준)
 "world_rotations_xyzw": [[[x, y, z, w], "…64"], "…T"], // 관절 월드 회전 W_j
 "links": {"pelvis": {"channels": ["hips"], "point": {"kind": "joint", "joint": "hips"},
                      "points": [[x, y, z], "…T"]},
           "shoulders": {"channels": ["left_shoulder", "right_shoulder"], "point": {"kind": "midpoint", "joints": ["…"]}, "points": []},
           "arm": {"channels": ["left_arm", "left_elbow"], "point": {"kind": "joint", "joint": "left_elbow"}, "points": []},
           "blade_tip": {"channels": ["left_hand"], "point": {"kind": "blade_tip", "hand": "left_hand", "aim": "left_hand_middle_1", "length_m": 0.9}, "points": []}}}
```

- `local_angular_speeds[k][j]`: 관절 j 입력 회전(axis-angle)이 만드는 로컬 회전행렬 R_j(t) 의
  이웃 프레임 간 측지 각 / Δt. 내부 프레임는 중심차분 `angle(R_{k-1}^T R_{k+1})/(2/fps)`, 양끝은
  한쪽차분, 각은 `atan2(||vee(rel−rel^T)||/2, (tr−1)/2)` 로 계산한다. 부모 회전·루트 위치 불포함.
- **회전 채널 (2026-12-24 추가, 선택 필드 — 기존 필드는 그대로)**: `local_rotations_xyzw` 와
  `world_rotations_xyzw` 는 T×64×4 단위 쿼터니언 `[x, y, z, w]`(Hamilton, glTF 순서, q 와 −q 는
  같은 회전)다. 관례 이름 `world_aligned_local`: 회전행렬은 GNM 월드(레스트) 좌표축 기준이고
  `W_j = W_parent · R(local_j)` (루트는 `W_root = R(local_root)`), 레스트 포즈(입력 회전 전부 0)
  에서 `W_j = I`. bone_aligned 입력 r_bone 은 FK 와 같은 식 `r_world = B_j r_bone` 으로 옮긴 뒤
  지수사상한다. 입력 회전을 클램프 없이 그대로 옮기고 소수 8자리로 반올림한다.
  위치만으로는 알 수 없는 뼈축 둘레 트위스트(roll)가 여기에 남는다 — `previz_3d.export_bvh()`
  가 이 채널을 BVH 오일러로 직접 옵기고, 채널이 없는 예전 트랙만 위치에서 최단호(swing)로
  복원한다(`rotation_source`: `native_local_rotations` | `reconstructed_from_positions`).
  bone_aligned 에서 팔·다리 관절의 자식 뼈 방향은 로컬 축 2 와 나란하다(실측: left_arm·
  left_elbow·right_elbow·left_hand_middle_1 = ±e2) — 로컬 축 2 둘레 회전이 뼈축 롤이다.
- `links[link].points`: 월드 대표점(GNM 월드). blade_tip 은 가상 칼끝
  `hand + length_m × unit(aim − hand)` — GNM 에 무기가 없어 그립·칼날 길이는 선언값(기본 0.9m 가정).
- `world_joints` 는 소수 6자리, `local_angular_speeds` 는 4자리, 회전 쿼터니언은 8자리로
  반올림한 순수 JSON 숫자다.

## `motion_chain.link_peaks(track, mapping=None)` (stdlib)

- 채널 지정: `mapping` 이 없으면 `track["links"][link]["channels"]`; 있으면
  `{link: [관절 이름/인덱스]}` (또는 `{"channels": [...]}`).
- 링크 신호(프레임 k) = `sqrt(Σ_c speed[k][c]²)` (채널 직교 합). 최댓값(동률이면 가장 이른
  프레임)의 시각 `round(k/fps, 6)` 을 돌려준다. 표준 4링크(CHAIN_LINKS) 중 mapping 에 있는 것만
  CHAIN_LINKS 순서로. 채널 없는 링크는 빠지며 `validate_motion_chain` 이
  `motion_chain_incomplete` 를 낸다.
- 월드 위치 속도를 쓰지 않는 이유(실측 함정): 루트 `hips` 는 자기 원점 기준 회전이라 위치
  속도가 항상 0(정점 0초), 자식 관절의 월드 속도에는 부모 기여가 섞여 엘보 로컬 정점 0.283s 가
  월드 위치 정점 0.117s 로 당겨져 어깨 로컬 정점 0.183s 보다 앞선다 → `motion_chain_wrist_driven`
  오탐. `link_peaks` 는 로컬 각속도만 본다.
- 사용:
  ```python
  track = gnm_bridge.fk_track(skeleton, rotations, fps=60.0)
  decl = {"actions": [{"name": "diagonal slash", "t_start": 0.0, "t_end": 0.5,
                       "decompose": ["foot", "pelvis", "arm"],
                       "chain": motion_chain.link_peaks(track)}]}
  motion_chain.validate_motion_chain(decl)    # pelvis < shoulders < arm < blade_tip
  ```

## `pose_sheet.py`

- `project_track(track, lens_spec=None, camera=None, frames=None, entity="gnm")` → stdlib.
  GNM→choreo 변환 후 `engine.project()` 로 투영한다. 반환 `gnm-pose-sheet/1`:
  `{schema, fps, lens, camera, frames:[{frame, t, skeleton:{nodes, edges}, links}]}`.
  - 노드 `{id: "<entity>.<joint>", entity, joint, screen:[px,py]|None, depth_m, in_frame}`.
    화면 좌표는 `engine.project()` 와 같은 1920×1080 px 규격.
  - 엣지 `[부모 id, 자식 id]` — `joint_parents` 의 부모→자식 본(루트 제외, 63개).
  - `links`: 대표점(예: blade_tip 가상 칼끝)의 화면 좌표.
  - 좌표 규약: choreo `engine.project()` 는 +x 를 화면 오른쪽, 작은 z 를 카메라 앞으로 둔다.
    `gnm_to_choreo_point` 의 180° 요 회전으로 GNM 정면(+z)이 카메라(−z) 쪽을 향하고, 인물
    왼손(+x_gnm)은 화면 왼쪽에 온다 — choreo 기존 월드 규약과 같은 좌우다(물리 카메라 대비로는
    좌우 반전이며, 이는 choreo 화면 규약 자체의 성질이다).
- `auto_camera(track, lens_spec=None, frames=None, fill=0.72)` — 몸(관절 + 링크 점)이 화면의
  `fill` 을 채우도록 카메라 위치 `{pos, focus_m}` 결정. 기본 카메라 (0,2,−20) 대신 포즈시트에서 사용.
- `pick_frames(total, count=4)` — 균등 간격 키프레임 인덱스(첫·끝 포함).
- `project_vertices(vertices, lens_spec=None, camera=None)` — GNM 정점 목록 → 화면 좌표(37k ~0.12s).
- Pillow(선택):
  - `render_frame_png(track, frame_index, out_path, *, lens_spec=None, camera=None, width=960,
    height=540, silhouette=None, triangles=None, joint_radius=6.0, line_width=None,
    draw_links=True, label=True, colors=None)`
  - `render_pose_sheet(track, out_path, *, frames=None, count=4, cols=None, cell_width=480,
    cell_height=270, lens_spec=None, camera=None, silhouette=None, triangles=None, ...)`
  - `silhouette`: 그 프레임의 GNM 전체 메시 정점 목록(단일) 또는 `{frame_index: 정점}`(그리드 —
    `gnm_bridge.posed_vertices(model, rotations[k], identity=idn)`), `triangles=model.triangles`.
    삼각형이 없으면 정점 점찍기로 대체한다. 스틱맨 엣지·관절 점·`blade_tip` 무기 선·`t=…s` 라벨을
    그리고, Pillow 가 없으면 설치 안내문 `ImportError` 를 낸다.

## 실측 근거 (2026-12-22, CPU, Python 3.12, venv NumPy 2.5.5 / google-gnm 3.0.0)

- 60fps 0.50s 왼팔 대각베기(T=31): 몸통 twist 는 월드 상방 축 (0,1,0)을 `world_axis_to_bone_aligned`
  로, 팔다리는 각 관절 로컬 축을 `local_axis_world_direction` → `world_axis_to_bone_aligned` 로
  저작한 합성 모션.
  - 자기 채널 각속도 정점: `pelvis 0.100 < shoulders 0.183 < arm 0.283 < blade_tip 0.317s`
    → `validate_motion_chain` 통과(`motion_chain_order`, 오류·경고 0), `compile_motion_chain` 조각
    `베기는 손목이 아니라 골반에서 시작됨 — …` + quantized 4건.
  - 같은 트랙의 월드 위치 속도 정점: `pelvis 0.000s`(루트 정지), `arm 0.117s`(부모 상속) —
    자기 채널 값과 어긋나고, 어깨 로컬 정점(0.183s)과 섞으면 `motion_chain_wrist_driven`.
- 부분 로드: 7키 0.7387MB(합계), ~0.03s. 전체 모델 로드 1.67s. FK 31프레임 ~0.13s.
  `link_peaks` ~0.2ms. `project_track` 31프레임 × 64관절 ~0.02s.
  실루엣 PNG(37,105 정점 + 74,000 삼각형) ~0.28s/프레임(960×540), 4키프레임 실루엣 그리드 ~1.1s.
- FK 패리티: `Skeleton.fk_world_joints` vs google-gnm 전체 모델 `joint_transforms_world` 최대 차 0.0.
  `bone_aligned_to_world_aligned` vs 모델 메서드 최대 차 < 1e-5.

## 테스트

- `test_gnm_bridge.py` — stdlib 17건 + numpy 쿼터니언 도우미 1건 + GNM 통합 4건(+ 위임 1건).
  - `python3 test_gnm_bridge.py`: stdlib 만(통합 skipped).
  - `python3 -S test_gnm_bridge.py`: site-packages 없이(stdlib 전용 확인).
  - `GNM_CACHE_DIR=<cache> CHOREO_GNM_PYTHON=<venv python> python3 test_gnm_bridge.py`: 통합을 venv 로 위임.
  - `<venv python> test_gnm_bridge.py`: 통합까지 직접 실행.

## 한계

- GNM Body 는 2026-12-21 공개 프리뷰 — API·모델 파일 버전이 바뀔 수 있다.
- 포즈 보정(pose correctives) 없음 → 과굽힘·비틀림에서 LBS 부피 손실·자기교차 가능. 회전
  채널은 입력 회전을 그대로 보존할 뿐 제한하지 않는다(관절 한계값 없음).
- 관절 한계값 데이터 없음 → 한계표는 별도 정의 필요.
- 영상→Body 포즈 추정기 없음(prediction 은 Head 전용) → 포즈 벡터는 직접 저작하거나 외부 피팅.
- `blade_tip` 길이 0.9m, shoulders 채널 [left, right], 채널 직교 합 규칙, `auto_camera` fill 0.72,
  실루엣 삼각형 래스터 해상도는 전부 가정값/기본값이다.
- `gnm_body.npz` 전체 로드는 ~480MB RSS — 스켈레톤만 필요하면 `load_skeleton()` 을 쓴다.
