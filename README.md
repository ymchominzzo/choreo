# Choreo MCP 프로토타입

> ## #0 WORLD_LOCK (최상위 불변 원칙 — 모든 샷·검증 규칙에 우선)
>
> **[#73372] 캐릭터 전체씬에서의 "공간시간위치흐름과 캐릭터 외형및소품변화흐름까지"고정.**
> **[#73383] 대신 외형변화는 설계치(의도된상처등인지 아니면 트랜스폼인지 묻고정한뒤).**
>
> 1. **공간 · 시간 · 위치 · 흐름 고정** — 지속 개체 `N`(hero, e01~zN, props/scars, blade)은 컷을 넘어
>    같은 3D 공간 `(x,y,z)` · 시간 `t` · 위치·방향/축 · 나가는 동작 벡터(outgoing motion vector)를 전체 씬 내내 유지한다.
>    `world_loop.py`의 `WorldState` 연속성(텔레포트 없음 · 쓰러진 적 `down` 유지 · 흉터·파편 유지 · 예비대 섹터 투입)이 이 고정의 구현이다.
> 2. **캐릭터 외형 및 소품 변화 흐름 고정** — 마모·찢김, 먼지·젖음, 상처·흉터, 칼집→발도→피 묻은 칼날, 셔터 찌그러짐→칼자국처럼 단조 변화만 이어진다.
>    **계획되지 않은 외형·소품 드리프트는 금지.**
> 3. **설계된 외형 변화만 허용 — 생성 전에 묻고 고정(제안 → 선택)** — 외형·소품 변화는 `appearance_prop_flow`로 먼저 묻고 잠근다:
>    `{"mode": "cumulative_damage"}`(의도된 상처·먼지·찢어짐·젖음·발도/혈흔 등 단조 누적 변화) 또는
>    `{"mode": "intentional_transform"}`(의도된 변신·각성·복장 교체 등 설계된 트랜스폼). 선언되지 않은 변화는 전부 드리프트로 본다.
> 4. **연출·카메라는 같은 월드를 어떻게 찍을지뿐** — 카메라 위치·렌즈·앵글·컷 타이밍만 바꾼다. 컷마다 새 월드를 다시 그리지 않는다.
> 5. **단독 T2V 금지(다중 컷 액션 시퀀스 기본값)** — 마스터 개체/환경 앵커 + **I2V 체이닝**(직전 샷 끝 프레임 또는 잠긴 월드 앵커, 기본 `generation_mode="i2v_chained"`).
>
> ## #0.5 ACTION_SPEED_NATURAL (자연 동작 배속 — 2026-12-25 개정)
>
> - AI 생성의 자연스러운 재생 속도는 **`1.0–1.35×`(기본 `1.25–1.30×`)**. `1.35×` 초과는 비·옷자락·배경·주인공부터 좀비까지 함께 빨라지는 **전역 빨리감기** 경고(`GLOBAL_FAST_FORWARD`) — `intentional_fast_forward=True` 또는 `speed_ramp_effect=True` 로 명시한 비트만.
> - **인접 컷 속도 연속성**: 연속 컷 배속 차이는 **`≤ 0.25×`**(램프/완화 또는 `intentional_speed_contrast=True` 제외) — `ADJACENT_SPEED_JUMP` 경고. `1.5× → 2.43×` 같은 속도 절벽 금지.
> - 체감 속도는 균일 `setpts` 가 아니라 **코어 트림 · 컷 타이밍 · 임팩트 히트스톱/셰이크 · 휩 전환 · 디제틱 사운드 트랜지언트**로.
> - `1.0×` 미만은 명시적 의도 슬로 모션 비트(`intentional_slowmo=True`) 없으면 `ValueError`. `ShotStep.playback_speed_x` 기본값 `1.25`.

동작 설계 언어 엔진의 MCP 서버 프로토타입. 설계: `../motion-lang-design-20261218.md`
구현: Python + 공식 `mcp` 패키지 2.3.0 (`vendor/`에 로컬 설치, stdio 전송).
선택 이유: 환경에서 설치·실행 검증됨. Node SDK는 검증하지 않음.

## 실행

```sh
cd ~/workspace/proactivity/motion-mcp-prototype
PYTHONPATH=./vendor python3 server.py        # MCP stdio 서버
PYTHONPATH=./vendor python3 test_client.py   # MCP 클라이언트 테스트
PYTHONPATH=./vendor python3 test_lens.py     # 렌즈 출력 층 테스트
PYTHONPATH=./vendor python3 test_machine_style.py  # 기계/스타일/프리비즈/check 테스트
python3 test_duel.py       # 검격 어휘 테스트 (vendor 불필요)
python3 test_formation.py  # 대형(formation) 문법 테스트 (vendor 불필요)
python3 test_multi.py      # 다중 얽힘(쌍검/1대2/3인전) 테스트 (vendor 불필요)
python3 test_sync.py       # 동기화·발산 모델 테스트 (vendor 불필요)
python3 test_crowd.py      # 군중 LOD·비균일 난수 변형 테스트 (vendor 불필요)
python3 test_directing.py  # 연출 장부(축선/콘티/팔레트/타이밍) 테스트 (vendor 불필요)
python3 test_prompt_compile.py  # 프롬프트 컴파일 층 테스트 (vendor 불필요)
python3 test_steel_parallel.py  # Steel 병렬 구조 테스트 (vendor 불필요)
python3 test_detail_fields.py   # 디테일 상향 보정 층 테스트 (vendor 불필요)
python3 test_video_extract.py   # 남의 영상 분석 추출 테스트 (vendor 불필요)
python3 test_vector_layers.py   # 벡터 층(스타일·배경·카메라) 엔진 + 수용 테스트 5종 (vendor 불필요)
python3 test_action_blocking.py  # 실사 액션 블로킹(진영·인물고정·임의이동·물리 인과·off-hand) 린트·컴파일 테스트 (vendor 불필요)
python3 test_motion_chain.py  # 운동 사슬·동작 분해·프리비즈→키프레임 역추출 루프 린트·컴파일 테스트 (vendor 불필요)
python3 test_gnm_bridge.py     # GNM 선택 모듈(gnm_bridge·pose_sheet·link_peaks) 테스트 — stdlib 17건 + GNM 통합(환경 있을 때)
python3 test_controlnet_export.py  # ControlNet 가이드(OpenPose·Depth·Normal·Silhouette·ID 마스크·칼날 Z-버퍼) 테스트 (vendor 불필요, Pillow/NumPy 선택)
python3 test_previz_bundle.py   # 무상태 3D 프리비즈 번들(choreo_previz_bundle) 테스트
python3 test_world_loop.py      # 멀티샷 월드 상태 루프·연출조건 프리셋(choreo_world_loop_validate) 테스트
python3 test_previz_3d.py       # BVH 출력(네이티브 회전 채널 포함) 테스트
python3 test_surface_decals.py  # 표면 데칼·파편 시뮬(dream-engine MIT 포트)+world_loop 이어가기 테스트 (vendor 불필요)
python3 test_deformation_guide.py  # 변형·충격 접지 가이드(재질별 변형 정도·장르 상한·1~3프레임 중첩 변형) 테스트 (vendor 불필요)
```

MCP 클라이언트 설정 예시: command=`python3`, args=`[".../server.py"]`
(server.py가 vendor 경로를 스스로 추가하므로 PYTHONPATH 불필요).

## 도구 13개

| 도구 | 인자 | 역할 |
|---|---|---|
| `eval` | `dsl: str` | DSL 실행+lint. 차단 오류 시 롤백(committed=false) |
| `check` | `dsl: str` | 문법·의미 검사만(물리 실행·상태 변경 없음). 오류 줄 번호 포함 JSON |
| `inspect` | 없음 | 커밋된 씬 상태·이벤트·lint 조회 |
| `tx` | `action=snapshot\|restore\|list`, `name` | 스냅샷 관리 |
| `export` | `path`, `lens`, `style`, `passes` (전부 선택) | 타임라인 JSON + 렌즈 투영 프레임. `style`=팩 이름으로 export 시점 교체, `passes=previz`면 skeleton/depth/pose/clay 패스 추가 |
| `vector_layer_presets` | `name` (선택) | 벡터 층 장르 프리셋 목록/선언 JSON |
| `vector_layers_lint` | `declaration`, `preset`, `dial` | 벡터 층 선언 린트(verdict/1) |
| `vector_layers_eval` | `declaration`, `preset`, `frames`, `fps`, `dial`, `inputs`, `include_series` | 벡터 층 궤적 시뮬레이션+지표 |
| `vector_layers_compile` | `declaration`, `preset`, `scene` | 벡터 층 프롬프트 조각·체크리스트 |
| `action_blocking_lint` | `text`, `declaration`, `cast_names` | 액션 블로킹 산문 스캔(`blocking_prompt_*`) + 구조 선언 `validate_blocking` |
| `action_blocking_compile` | `declaration` | `blocking-compile/1` 프롬프트 조각·손실 기록 |
| `choreo_previz_bundle` | `spec`, `out_dir`, `passes`, `camera_convention`, `width`, `height`, `format`, `occlusion_margin_m` | 무상태 3D 프리비즈 번들 — ControlNet 가이드 PNG(OpenPose·Depth·Normal·ID 마스크·blade) + BVH + 매니페스트 |
| `choreo_world_loop_validate` | `spec`, `preset` | 무상태 멀티샷 월드 상태 루프·교전 공간 검증 — 샷 경계 상태 자동 결합, 선택형 연출조건 프리셋(미선택 시 `awaiting_selection` 제안), `beats`·`clip_gate_cards` 반환 |

벡터 층 도구 4개·액션 블로킹 도구 2개는 2026-12-19에, `choreo_previz_bundle`·`choreo_world_loop_validate`는 2026-12-24에 추가됐다 — 아래 각 절 참고.

## DSL 부분집합 (실제 파싱되는 것만)

```
physics preset=realistic|cinematic|cartoon [restitution=N] [shake_threshold=N]
style cinematic-duel|ballroom-wide|breakdance-close|machine-chase [lens=..] [physics=..] [easing=..] [camera_move=..]
actor 이름 = machine(variant=vehicle|train|mecha|robot_arm|tank, mass=N, locomotion=wheels|tracks|rail|legs|fixed, joints=N, scale=N)
actor 이름 = vehicle|train|mecha|robot_arm|tank(mass=N, ...)   # machine 변형 축약형
lens wide24|standard35|tele85|fisheye   (또는 lens preset=.. focal_mm=N k1=N k2=N aperture=N)
camera at(x,y,z) [focus=N]
actor 이름 = 프리셋(mass=N, scale=N, exaggerate=N, z=N)
prop  이름 = rigid(mass=N, break_at=N)
attach(자식, 부모[.노드])
이름 at(x,y[,z])
over(a..b) 이름 | move(dir=+x|-x, speed=N)
on collide(A, B) ->
이름 | shake(from=impulse)
이름 | jump_out(vy=N, vx_rel=N, height=N)
이름 | reach(대상, window=N, run=true|false, speed=N)
이름 | dive(target=대상, window=a..b, speed=N)
이름 | stance(자세) | strike(target=부위, arc=vertical|horizontal|diagonal, blade=N, dur=N, step=N, fumikomi=true)
이름 | thrust/riposte(target=부위, lunge=true, blade=N, dur=N)
이름 | draw_cut/cut_down(target=부위, blade=N, dur=N, step=N)
이름 | parry/versetzen(contact=forte|mid_blade|tip|0..1, delay=N)
at(t) 이름 | strike(target_actor=이름, hand=left|right, ...)  # 절대 시각, 동시 궤적
이름 | dual_strike(target_actor=이름, blade=N, dur=N)  # 양손 동시 공격
이름 | parry(contact=..., hand=left|right, against=이름)  # 양손 방어/연쇄 블록
이름 | switch_target(from=이름, to=이름)  # 표적 전환
이름 | punch/elbow/knee/pommel/shield_bash/grapple(target=부위, step=N, dur=N)  # 근접 박투, 자체 리치 기본값
이름 | net_cast(target=부위, dur=N)  # 그물 투척, 리치 2.2m 가정
이름 | deflect/shield_block/disarm(contact=shield|forearm|wrist|hand, delay=N)
이름 | guard(자세) / chiburi() / noto() / winden() / clinch() / escape() / shield_guard() / ready()
tempo bpm=N
formation v_shape|line|circle|two_rows(members=N, spacing=N, depth=N, min_spacing=N)
over(bars=N|beats=N[, bpm=N]) formation | transition(to=v_shape|line|circle|two_rows, paths=straight|curve)
center_swap(from=이름, to=이름, beats=N, paths=straight|curve)
sync preset=ensemble|battle [strength=N] [coupling=N] [jitter=N] [tolerance=N] [beats=N] [seed=N]
actor 이름 = 프리셋(..., sync_strength=N, tolerance=N, jitter=N)  # 개체별 오차 허용치·동기화 강도
squad 이름(..., sync_strength=N, tolerance=N, jitter=N)
crowd 이름(members=N, template=biped, seed=N, near_cap=60, mid_cap=N, width=N, depth=N, clusters=N, cluster_spread=N, height_mean=N, height_sd=N, speed_mean=N, speed_sd=N, flow_deg=N, colors=이름:가중|..., props=이름:가중|...)
axis 개체A 개체B [side=left|right]  # 180도 축선 선언
shot id(scale=extreme_wide|wide|medium_wide|medium|medium_close|close|extreme_close, cam_x=N, cam_y=N, cam_z=N, subject=개체, screen_side=left|right|center, start=상태, end=상태, purpose=목적, emphasis=개체, dur=N, axis_cross=true, neutral=true)
palette 개체(colors=색:비중|..., tolerance=N)
observed 개체(shot=id, colors=색:비중|...)  # 생성 결과 색 비중 측정값 입력
timing(shot=id, cadence=1s|2s|3s, fps=N, anticipation_ms=N, strike_frames=N, recovery_ms=N, impact_hold_frames=N)
```

미지원(파싱 안 됨, `unsupported` 배열로 반환): 골격 노드/체인(프리비즈 패스의 관절은 프록시),
gait/walk/slither, 카메라 경로·회전(위치·초점만), 옷 볼륨, detach 단독 문법,
3D 물리 연산(물리는 2D x-y, z는 깊이 속성), 파편 생성(break_check 이벤트만), 복수 충돌.

## 렌즈 출력 층

물리는 월드 좌표에서 계산하고, 렌즈는 export/프레임 출력 시에만 적용한다.
왜곡 좌표계에서 물리 계산 금지(비선형이라 운동량 보존이 깨짐).
투영: 월드 3D → 카메라 좌표(+z 시선, y 위) → 초점 정규화 → Brown-Conrady
방사 왜곡(1+k1·r²+k2·r⁴) → 화면 픽셀. 센서 가정 36×20.25mm(풀프레임 16:9 크롭),
이미지 1920×1080, 기본 카메라 (0,2,-20), 초점은 원점 거리.
프레임 JSON 개체마다 `world`, `screen`, `blur_radius_px`(얇은 렌즈 근사 착란원),
`depth_m`, `in_frame` 포함.

| 프리셋 | 초점 | k1 | k2 | 조리개 |
|---|---|---|---|---|
| wide24 | 24mm | -0.18 | 0.04 | f/2.8 |
| standard35 | 35mm | -0.05 | 0.01 | f/2.0 |
| tele85 | 85mm | +0.01 | 0 | f/1.8 |
| fisheye | 10mm | -0.45 | 0.10 | f/2.8 |

전부 예시 가정값이며 실측 렌즈 데이터 아님. fisheye는 등거리 투영이 아니라
강한 배럴 근사임.

테스트 실측 (test_lens.py, 2026-12-18):
- 물리 불변: DSL에 wide24/tele85/fisheye 선언해도 착지 t=3.198s, x=12.494m 동일
- 같은 장면 착지 화면 좌표: wide24 [1661.0,652.2] 프레임 안, standard35
  [2027.3,710.8] 밖, tele85 [3603.5,963.2] 밖, fisheye [1225.3,582.5] 안
- 직선 궤적(y=4.4, x=-10..10) 최대 현 편차/현 길이: tele85 0.03%,
  standard35 0.14%, wide24 0.53%, fisheye 1.44%
- 심도 블러(standard35): 깊이 10m 0.82px, 20m(초점) 0px, 30m 0.27px, 50m 0.49px

## 물리 다이얼

| 프리셋 | 반발계수 | 흔들림 임계 | 과장 배율 | 중력 | lint 강도 |
|---|---|---|---|---|---|
| realistic | 0.2 | 0.5 | 1.0 | 9.81 | 전부 error(차단) |
| cinematic | 0.35 | 0.35 | 1.5 | 9.81 | 인과·지면 error, 나머지 warning |
| cartoon | 0.6 | 0.15 | 3.0 | 7.0 | 전부 warning(통과) |

개체별 `exaggerate` 배율이 프리셋 배율과 곱해짐. 임계 lint는 여유율(margin_ratio) 보고.
전부 가정값이며 실측 아님.

## 테스트 결과 (2026-12-18, test_client.py 실측)

| 케이스 | 결과 |
|---|---|
| A 문서 배치 realistic | FAIL·롤백. 임계 0.4997<0.5 미발동, reach 거리 6.49m 불가, 새 요격 불가 |
| B 조정 배치 realistic | FAIL·롤백. 인과·간섭 PASS, 임계만 0.999 여유율로 미발동 |
| B 조정 + fish exaggerate=1.2 | PASS·커밋. 임계 여유율 1.199, 접촉 새 3.68s/줍기 3.70s, 착지 x=12.494m |
| B 조정 cartoon | PASS. 임계 여유율 13.324, 착지 x=14.999m (중력·반발 차이) |
| A 문서 배치 cartoon | PASS(warning). 인과 FAIL 3건이 경고로 강등돼 커밋됨 |
| tx/inspect/export | 스냅샷·복원·목록, 상태 조회, JSON 파일 export 동작 확인 |

기존 시뮬(sim.py)과 수치 일치: 상대속도 0.4997, 착지 12.494m, 접촉 3.68/3.70s.

## 한계

- 2D 근사, 단일 충돌, 골격 없음(개체 점 질량). 연출용 근사이며 정밀 물리 아님
- 전파 계수·임계값·프리셋 수치는 전부 가정값
- 스키마 토큰 수 미측정 (설계 목표 1,000 이내, 검증 안 함)
- GitHub 공개 레포(`ymchominzzo/choreo`) — `vendor/`는 `.gitignore`라 새 클론에선 `pip install "mcp>=2.3.0"` 필요

검격 어휘 판정: 2D 근사·가정 상수(몸 반폭 0.25m, 팔 리치 0.7m, 후미코미 +0.4m, 런지 +0.5m, 접촉 param forte=0.25/mid_blade=0.5/tip=0.95, shield=0.35/forearm=0.45/wrist=0.35/hand=0.30, 근접 리치 punch=0.75/elbow=0.50/knee=0.65/pommel=0.80/shield_bash=0.70/grapple=0.60m). lint 규칙 penetration/contact/timing. `test_duel.py`에 kendo vs fencing, iaido vs hema, gladiator vs hema, krav-maga vs kendo 매치 검증 포함.

## 기계 개체 (machine morphology)

강체+관절 혼합 프리셋. 변형별 기본 이동 방식: vehicle=wheels, train=rail,
mecha=legs, robot_arm=fixed, tank=tracks. `locomotion=`·`joints=`로 덮어쓸 수 있고
도구는 기존 `attach(도구, 기계.노드)`로 붙는다. fixed 기계가 move하면
`machine` lint 오류. 결과 JSON `morphology`에 preset/variant/locomotion/joints/tools 포함.

## 스타일 팩

렌즈+물리 다이얼+타이밍/이징+카메라 움직임 묶음. DSL의 명시 `physics`/`lens`
선언이 팩보다 우선한다. 카메라 움직임(orbit/low_orbit/dolly/track)과 이징은
export 출력 층에서만 적용되며 물리 결과는 바뀌지 않는다.

| 팩 | 렌즈 | 물리 | 이징 | 카메라 |
|---|---|---|---|---|
| cinematic-duel | tele85 | cinematic | ease_out | orbit |
| ballroom-wide | wide24 | cinematic | ease_in_out | dolly |
| breakdance-close | wide24 | cartoon | ease_out_back | low_orbit |
| machine-chase | standard35 | realistic | linear | track |

## 프리비즈 패스 / check

`export(passes="previz")`: 프레임별 skeleton(노드/엣지, 관절은 프록시 오프셋),
depth(먼→가까운 순서+깊이), pose(개체별 동작 라벨), clay(화면 bbox 프록시) JSON.
렌더러 없이 데이터 패스만 낸다.
`check(dsl)`: 물리 실행 없이 문법·의미 오류를 1부터 시작하는 줄 번호와 함께 반환.

## 대형 문법 (formation, 2026-12-18 구현)

군무 대형 선언·전환·센터 교체. 대형 평면은 x-z(y 위, z 깊이, 작은 z가 앞),
자리는 actor 선언 순서대로 배정한다(슬롯 i → i번째 actor).

```
tempo bpm=120
actor D1 = biped(mass=55, scale=1.0)
... (D2~D5)
formation v_shape(members=5, spacing=1.2, depth=1.0)
over(bars=2) formation | transition(to=line, paths=curve)
center_swap(from=D1, to=D3, beats=4, paths=curve)
```

- `v_shape`: 슬롯0 센터 앞, 좌우 쌍이 뒤로 벌어짐(홀수 대칭).
  `line`: 좌→우 일렬. `circle`: 슬롯0 앞 중앙에서 둘레 순, spacing은
  이웃 현(chord) 길이, depth 미사용. `two_rows`: 앞열 좌→우 후 뒷열
  (z=depth, 반 칸 지그재그 오프셋).
- `members`가 actor 수와 다르면 `check` 오류(줄 번호 포함) +
  eval `formation` lint 실패, 배치하지 않음.
- 시간 환산 가정: 기본 bpm=120, 4박/마디(4/4) → 1박 0.5초, 1마디 2초.
  `tempo bpm=N` 선언 또는 `over(..., bpm=N)`으로 덮어씀.
- 교차 판정: 기하학적 경로 교차 쌍을 보고하고, 판정은 동기 샘플링
  (40구간) 최소 거리 ≥ 몸통 지름 0.5m(반폭 0.25m×2, 검격 가정과 동일).
  `paths=straight`는 정면 교차 시 실패, `paths=curve`는 이동자 순서대로
  깊이(z) 레인 오프셋(sin 곡선, 레인 간격 0.6m, 최소 총 폭 0.8m라
  2인 교체는 ±0.4m)을 적용해 분리한다. 곡선이어도 최소 거리를 못 지키면
  실패로 보고한다(자동 회피 아님).
- 간격 lint: 배치·도착 시점 최소 간격 ≥ `min_spacing`(기본 0.8m 가정).
- 속도 lint: 전환 최대 속도 ≤ 2.0m/s 가정(`max_speed=` 덮어쓰기),
  도착 오차 `arrival_error_m`는 해석적 배치라 0으로 보고.
- 결과 JSON: `formation`(종류·슬롯·최종 대형), `transitions`(구간별
  시간·교차 쌍·최소 거리·도착 오차·레인), `positions` 최종 위치.
- 기본값 전부 가정값: spacing 1.2m, depth 1.0m, min_spacing 0.8m,
  몸통 지름 0.5m, 레인 간격 0.6m, 최대 속도 2.0m/s, bpm 120.
- 미구현: 포인트 안무 어휘(`all | hook_wave(...)`,
  `line | shoulder_hold | wave(...)`)는 여전히 `unsupported`.
  대형 배정은 선언 순서 고정이라 최근접 슬롯 재배정은 하지 않는다.

테스트 실측 (test_formation.py, 2026-12-18): V자 5인 좌표
(0,0)/(±1.2,1)/(±2.4,2), V→line 2마디=4.0초, 직선 교차 3쌍
최소 거리 0.25m 실패 / 곡선 0.603m 통과, center_swap 4박=2.0초
직선 최소 거리 0m 실패 / 곡선 0.535m 통과, 간격 0.5m 위반 검출,
members 불일치 check 오류. 기존 테스트 4종 출력 기준선과 동일하게 통과.

## 집단전투 (battle)
- 무기(가정): spear 리치 2.5m, axe 1.3m, sword 1.8m, bow 사거리 60m·속도 40m/s, cannon 사거리 300m·속도 80m/s·착탄 반경 3m·파편 8.
- `squad 이름(members=, rows=, spacing=, depth=, x=, weapon=, shield=, facing=)` 격자 대형, 부대 내 최소 간격 lint(바닥 0.8m).
- `clash(a, b, dur=)`: 앞줄만 짝지어 개별 판정, 뒷줄은 지원 인원 집계(부대 근사). 방패 부대는 짝 타격 블록.
- `volley(a, b)`: 1인 1발 포물선(비행=거리/속도, 정점=g*t^2/8), 방패 부대 절반 블록 프록시.
- `bombard(a, b)`: 중심 착탄, 반경 내 인원 집계, 파편 운동량 보존 lint.
- 검격 동사에도 spear/axe/bow/cannon 사용 가능.
- 테스트: test_battle.py (30v30 앞줄 10쌍, 창 타격 10·도끼 0, 일제사격 블록 10/20, 포격 반경 내 18/30).

## 공통 스키마 (verdict/1)

choreo·stillframe·canvaslint·framecheck가 같은 판정 스키마를 쓴다. `evaluate()` 결과:

```json
{"schema": "verdict/1", "tool": "choreo", "passed": true,
 "lint": [{"rule": "divergence", "ok": false, "severity": "warning", "detail": "..."}],
 "errors": [], "warnings": [{"rule": "divergence", "ok": false, "severity": "warning", "detail": "..."}],
 "preset": "cinematic", "events": [], "unsupported": []}
```

- `lint[]` 항목: `{rule, ok, severity, detail, line?}`. `severity`는 SARIF 2.1.0 `level` 어휘(`error|warning|note|none`)만 쓰며, 과거의 `warn` 표기는 `warning`으로 통일했다(프리셋 내부값·출력·테스트 기대값 모두). `errors`/`warnings`는 실패한 lint 항목 목록이다.
- 도구별 추가 필드(`preset`, `events`, `trajectory` 등)는 허용된다. 객체 형태는 MCP `outputSchema`/`structuredContent`에 그대로 실을 수 있는 JSON 객체다.
- 팔레트 canonical(정지화면 쪽 도구들과 공유): `[{name?, hex: "#RRGGBB", share, colorspace}]`. hex는 CSS Color 4 hex(sRGB). 이름만 있는 선언은 hex 없이 보존하되 framecheck 인계 시 hex 필수임을 lint warning으로 알린다. `colorspace`는 이름 문자열 선언이며 기본 `srgb`, 모르면 `unknown` 명시·추측 금지.

근거 출처:

- severity 어휘: SARIF 2.1.0 `level` (`error|warning|note|none`) — https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html
- 판정 객체 형태: MCP `outputSchema`(JSON Schema 2020-12) + `structuredContent` 객체 — https://modelcontextprotocol.io/specification/2025-06-18/server/tools , https://json-schema.org/draft/2020-12/schema
- 팔레트 hex: CSS Color 4 hex 표기(sRGB) — https://www.w3.org/TR/css-color-4/#hex-notation
- 색공간은 이름 문자열로 선언하고 추측 금지, 모르면 `unknown` 명시 (ASWF Color Interop ID, ACES AMF 사이드카) — https://www.openworkflowgraph.org/color
- OCIO config 버전 고정, 전 도구 동일 config가 단일 진실원 — https://divfx.tashitrieu.com/wiki/color-management/
- 개발자 실무: ESLint JSON(ruleId/severity/line/message) + SARIF formatter 병행, CI 게이트는 exit code — https://www.rushis.com/sarif-the-universal-translator-for-code-scanners/

## License

PolyForm Noncommercial License 1.0.0. Noncommercial use only.
Commercial use is permitted only with a K-Prompt purchase receipt and prior written permission from the copyright holder.
상업 이용은 k-prompt 구매 영수증이 있고 저작권자 서면 허가를 받은 경우에만 가능하다. See [LICENSE](LICENSE).

## 다중 얽힘 판정 (2026-12-18 구현)

모든 무기 궤적을 같은 시간축에 놓고 판정한다. `at(t)` 절대 시각이
없으면 기존 순차 1대1 의미 그대로다.

- 쌍검: `dual_strike` 양손 동시 궤적, `parry(hand=left|right)` 양손 방어.
  같은 손 궤적 겹침은 entanglement lint 실패.
- 1대2 연쇄 블록: 같은 손 접촉 간격이 회복 시간 0.18s(가정)보다
  짧으면 chain block 실패+관통. 다른 손이면 동시 방어 가능.
- 표적 전환: `switch_target(from=,to=)` 명시 선언, 또는 strike의
  target_actor 변경 시 자동 이벤트.
- 궤적 교차: 겹치는 시간 구간의 궤적 구간(x-z 평면) 교차를
  결과 `entanglement.crossings`에 보고. 교차 자체는 실패 아님.

테스트 실측 (test_multi.py, 2026-12-18): 쌍검 동시 공격 vs 한 칼
방어 = 한쪽 parried 관통 0m, 다른 쪽 hit_unblocked 관통 0.200m.
양손 방어면 둘 다 parried. 1대2 연쇄 블록 접촉 간격 0.45s 통과,
0.08s 실패(관통 0.300m), 같은 간격 다른 손이면 통과.
3인전 표적 전환+교차 궤적 2쌍 통과.

## 동기화·발산 모델 (2026-12-18 구현)

의도적으로 맞춘 군무와 의도치 않게 달라지는 발산은 개체 수가 늘수록
갈린다. 개체마다 의도 위치에서의 편차 벡터 e(m)를 두고 박자마다:

```
e_i += -strength_i * e_i                    # 기준점(박자·슬롯) 복원
       + coupling * (이웃 평균 - e_i)        # 이웃을 보고 맞춤 (링 순서)
       + jitter_i 노이즈 (가우스, σ=jitter_i m/박)
```

- 선언: `sync preset=ensemble|battle [strength=] [coupling=] [jitter=]
  [tolerance=] [beats=] [seed=]`. 개체별 덮어쓰기는 actor/squad의
  `sync_strength=`·`tolerance=`·`jitter=`. sync 선언이 없고 개체별
  파라미터도 없으면 모델은 꺼져 있어 기존 장면 결과가 바뀌지 않는다.
- 프리셋(전부 가정값): ensemble(군무) strength 0.30, coupling 0.20,
  jitter 0.03m/박, tolerance 0.20m. battle(전투) strength 0.02,
  coupling 0.05, jitter 0.06m/박, tolerance 0.80m. 기본 beats=32.
- 판정은 평균이 아니라 최악 개체: 전 구간 peak |e_i|/tolerance_i ≤ 1.
  RMS는 개체 수가 늘면 평균화돼 오히려 안정돼 보이지만, 대형이
  무너지는 건 가장 벗어난 한 명부터다. 임계 초과는 `divergence`
  lint 경고(모든 물리 프리셋 warning, 차단 아님).
- 노이즈는 개체별 시드 스트림(seed*100003+i)이라 5/24/60인 비교에서
  앞 개체들의 흔들림이 같게 유지된다(이웃 결합은 N에 따라 달라짐).
- 결과 JSON `sync`: rms/max/peak, peak_ratio, first_exceed_beat,
  over_beats, 구간 series, 허용치 비율 기준 worst 5.

테스트 실측 (test_sync.py, 2026-12-18, 64박, seed=1):
- ensemble peak 편차: 5인 0.121m → 24인 0.128m → 60인 0.133m
  (tolerance 0.20m, peak_ratio 0.606/0.640/0.664, 초과 없음).
  RMS는 0.046/0.045/0.050m로 거의 그대로다.
- tolerance를 0.10m로 조이면 첫 초과 박자 33 → 2 → 1박,
  초과 박자 수 2/64 → 25/64 → 46/64. 같은 동기화 강도라도
  개체가 많을수록 임계는 일찍, 자주 깨진다.
- battle 60인(30+30 부대): rms 0.252m, peak 0.735m,
  peak_ratio 0.919 (tolerance 0.80m 안). 절대 발산은 ensemble
  60인의 5배 이상이지만 전투 허용치 안이다.
- 개체별 덮어쓰기: sync_strength=0, tolerance=0.05인 한 명이
  peak_ratio 2.593으로 최악 개체가 되고 4박부터 초과한다.

## 군중 LOD + 비균일 난수 변형 (2026-12-18 구현)

동일 개체 템플릿 하나를 비균일 난수로 수천 개 뿌리고, 판정 비용은
인원수가 아니라 지각되는 상세 수준에 맞춘다. 사람이 이동 개체로
추적하는 건 60명 안쪽이라는 전제다.

- 변형 분포(전부 가정값): 키·속도는 절단 정규분포
  (기본 키 평균 1.70m σ0.08, 속도 평균 1.1m/s σ0.35, 클램프 건수 보고),
  색·소품은 가중치 선택(`colors=gray:5|brown:3|...`),
  위치는 군집 중심(면적 내 균일) 주변 가우스 산포
  (`clusters=`, `cluster_spread=`). `seed=` 고정 시 같은 군중이
  재현되고 결과 `checksum`으로 확인할 수 있다.
- LOD 층 배정은 카메라(선언된 camera x,z, 없으면 군중 앞쪽 지점)
  거리순 자동이다. 근경 `near_cap`(기본 60): 개별 변형 + 층 내부
  전쌍 간격 판정(60명=1,770쌍) + 겹침 이완(최소 간격 0.5m까지
  밀어내고 평균 변위 보고). 중경 `mid_cap`(기본 근경의 9배=540):
  클러스터 집계(인원·평균 키/속도)만. 원경 나머지: 밀도(/m²)와
  평균 흐름(속도 벡터)만.
- 샘플링 자체는 O(n)이고 전쌍 항은 근경 내부에만 있다. 인원이
  늘어도 층 크기는 캡에 묶인다.
- 결과 JSON `crowds`: 층별 인원, 근경 쌍 수·간격(이완 전/후)·
  변위, 중경 셀 집계, 원경 밀도·흐름, 키/속도 분포 통계,
  색/소품 카운트, 클러스터 크기, 근경 표본 5명, checksum.
  lint 규칙 `crowd`(전 프리셋 warning).

테스트 실측 (test_crowd.py, 2026-12-18):
- 좀비떼 3,000명(seed=1, 60x40m, 클러스터 24): 층 near 60 /
  mid 540 / far 2,400, 판정 0.136초. 근경 최소 간격 0.111m→
  이완 후 0.5m, 겹침 쌍 27→0, 평균 변위 0.134m. 밀도 1.25/m²,
  원경 평균 흐름 1.105m/s.
- 변형 분포: 키 평균 1.6994m σ0.0801 (1.437..2.005m),
  속도 평균 1.0987m/s σ0.3468 (0.1..2.147m), 클램프 8건.
  색 gray 1,354/brown 799/black 556/red 291 (가중 5:3:2:1),
  소품 none 2,079/bag 616/hat 305 (가중 7:2:1).
  클러스터 크기 95..142명(평균 125).
- 시드 재현: 같은 seed checksum 동일, 다른 seed 상이.
- 스케일링: 60인 0.004초 / 600인 0.011초 / 10,000인 0.237초,
  근경 쌍 수는 전부 1,770으로 고정.
- 한계: 중경·원경은 개별 간격을 판정하지 않는다(집계/밀도만).
  근경 이완은 위치만 밀어내며 궤적·충돌 판정은 없다.
  분포 기본값은 전부 가정이다.

## 연출 장부 (directing ledger, 2026-12-18 구현)

생성 모델은 클립마다 독립 샘플링이라 구도·연속성·색·타이밍이 컷마다
흩어진다. 연출 장부는 그 선언을 모델 바깥에 두고 lint로 판정한다.
판정 대상은 선언이지 렌더링 픽셀이 아니다. 모델이 지시를 따르는지는
보장하지 않으며, 검출 후 재생성 여부는 사람/에이전트가 결정한다
(자동 재생성 루프 아님).

- 축선(180도): `axis A B` 선언 후 각 샷 카메라 위치(x-z 평면 프록시,
  회전 미구현)가 축 한쪽에 머무는지 판정. 첫 샷이 기준 쪽을 정하고,
  반대쪽으로 넘어가면 `axis` lint 실패. 의도적이면 `axis_cross=true`
  (기준 쪽이 바뀜) 또는 축 위 중립 샷 `neutral=true`로 선언한다.
- 콘티 장부: `shot` 목록의 시작/종료 상태가 같은 피사체에서 컷을
  넘어 이어지는지(`continuity`), 인접 샷 스케일 변화가 1.3배
  이상인지(`composition`, 30% 규칙 프록시), 화면 좌우가 축선 선언
  없이 뒤집히는지 판정한다. 스케일 사다리(피사체 높이 비율 프록시:
  extreme_wide 0.15 ~ extreme_close 1.60)는 가정값이다.
- 팔레트 편차: `palette` 선언 비중과 `observed` 측정 비중의
  총변동거리(0.5×|차이| 합)가 허용치(기본 0.15)를 넘으면 재생성
  후보로 표시한다. 검출만 하며 색·정체성 완전 고정은 프레임
  재생성 구조에서 불가능하다.
- 타이밍: `timing` 선언을 프레임 스케줄로 환산한다(예비 ms→프레임,
  타격 프레임, 회복, 임팩트 홀드, 케이던스 1s/2s/3s의 고유 fps).
  후처리 프레임 솎기 계획은 `engine.retime_frames(n, cadence,
  impact_frames, impact_hold)`가 낸다. 원화가 개인 타이밍의 창작
  판단 자체는 대체하지 않는다.
- 연출 의도 선언 강제·구도 어휘·콘티 템플릿은 엔진이 아니라
  스킬 층의 몫이다. 엔진은 `purpose`/`emphasis` 필드를 기록·전달만
  하고 좋은 연출을 대신 정하지 않는다.

테스트 실측 (test_directing.py, 2026-12-18): 같은 쪽 카메라 통과,
축선 횡단 실패+화면 좌우 반전 검출, 선언된 횡단·중립 샷 통과,
상태 점프(dirty->clean) 검출, 스케일 비율 1.00 실패/3.67 통과,
팔레트 편차 0.050 통과/0.600 재생성 후보, 3s 케이던스 고유 8fps·
예비 160ms=4f·회복 120ms=3f, retime 12프레임 3s+임팩트 홀드
[0,3,6,7,7,7,9]. check 의미 오류 10건 줄 번호 포함 검출.

## 프롬프트 컴파일 층 (prompt_compile.py, 2026-12-18 구현)

선언 → 컴파일 → 생성의 가운데 층. 캐릭터 가중치 0.7, FACS AU 조합,
팔레트 share 0.6, 칼날 접촉 파라미터 같은 선언값을 숫자 그대로
생성 모델에 던지면 소실되므로, 모델이 따라 그릴 수 있는 시각 언어
문장으로 번역한다. `compile_prompt(spec)` (표준 라이브러리만, 결정론적):

- 입력 dict: `character_weights {축: 0..1}`, `facs {AU번호: 강도 A-E
  또는 0..1}`, `palette [{hex, share, name?, colorspace?}]`,
  `contact {blade_param 0..1, penetration_m, outcome?}`,
  `formation {type, members, spacing_m?, depth_m?}`,
  `timing {cadence, anticipation_ms, recovery_ms, strike_frames,
  impact_hold_frames, bpm, duration_s, fps}`,
  `subject`/`extra_fragments`/`negative`(원문 통과), `trace_id`.
- 번역 예: 가중치 구간→행동 묘사(신뢰 낮음→"시선을 피하고 어깨가
  올라감", 축 이름은 입력 키 그대로 보존), FACS AU→얼굴 묘사 매핑표
  (AU1·2·4·5·6·7·9·10·12·15·17·20·23·25·26 등), 팔레트 share→
  "화면의 약 절반을 차지함" 구간 표현, blade_param→"칼날 중간에서
  맞닿음/칼끝 근처" 구간(engine 접촉 param 규약 forte=0.25/
  mid_blade=0.5/tip=0.95와 동일 방향), penetration 0→"관통 없이 막힘".
- 출력: `{schema: "prompt-compile/1", prompt_fragments: [시각 문장...],
  unsupported: [{source, value, reason, loss}], trace_id?}`.
  `loss`는 `quantized`(구간으로 뭉개진 정밀 수치, 원값·구간 기록)·
  `partial`(일부만 번역: 매핑 없는 축의 의미, AU 조합 해석, 이름만
  있는 색, 합이 1이 아닌 share 등)·`dropped`(번역 불가: 매핑 없는
  AU, 범위 밖 값, 알 수 없는 키). 번역에서 버려진 것은 조용히
  사라지지 않고 전부 `unsupported`에 남는다 — 판정 쪽 `unsupported`
  개념을 컴파일 쪽에도 둔 것이다. 범위 밖 값은 클램프하지 않고
  dropped로 기록한다(선언을 고칠 것).
- trace/1 연결: 입력 `trace_id`는 그대로 통과한다. 선언·컴파일
  결과·생성 요청·판정(verdict/1)에 같은 trace_id를 찍으면 판정된
  프레임에서 원래 선언과 컴파일 단계에서 버려진 것까지 거슬러
  확인할 수 있다.
- 한계: 구간 경계·묘사 문구는 프롬프트용 가정값이며 실측 아님.
  컴파일은 문장을 만들 뿐 모델이 따르는지 보장하지 않는다. 판정에서
  어긋남이 검출돼도 재생성 여부는 사람/에이전트가 결정한다
  (자동 재생성 루프 아님).

테스트 실측 (test_prompt_compile.py, 2026-12-18): 가중치 양극 묘사·
축 이름 보존·구간 손실 기록, AU 매핑/미매핑/조합 partial, 팔레트
share 구간·이름만 있는 색·합≠1 표시, 칼날 중간 접촉·관통 0 문장,
대형 인원수 정확 보존, 케이던스/예비 동작/fps dropped, trace_id
통과, 알 수 없는 키 기록, 입력 순서 무관 결정론 — 6그룹 PASS.

## 파이프라인 브리지 (pipeline_bridge.py, 2026-12-18)

단계 사이 소비자/변환: `check_law_refs`(법칙 ID·cannot 정확 이름 대조, 의미 판정은 사람),
`dialogue_stage`(말투+지식 타임라인으로 대사 검증, 대사 작성은 사람/모델),
`shot_to_camera`(스케일·앵글·리드룸→카메라, 가정값 표), `clip_transition`(J/L·매치·액션컷 인터페이스),
`previz_to_stillframe`(screen px→stillframe at/size/depth), `identity_chain`(캐릭터→시트→오브제 연결),
`COORDINATE_SYSTEMS`/`convert_time`(좌표·단위 통합표). 테스트: `python3 test_pipeline_bridge.py`.

## Steel 병렬 구조 (steel_parallel.py, 2026-12-18)

Steel의 병렬 방식(독립 월드 배치, 관절 트리 레벨 병렬, 유사 DOF
그룹핑, 희소 초노드, 타이니 커널 패킹)을 Choreo 판정에 옮긴 층.
전부 벡터합 한 틀로 묶인다: 골격 위치 = 루트 + 체인 오프셋 벡터합,
변형(찌그러짐) = 가중 필드 벡터합, 면 = 원점 + u/v 벡터가 span하고
법선·면적은 cross(u, v).

- `forward_kinematics`/`level_batches`: 같은 깊이 관절은 독립 분기라
  한 레벨이 병렬 단위. 체인 벡터합 기준형과 일치 검증.
- `deform_points`: squash/stretch/bend는 코드 분기가 아니라 선언
  벡터 차이. `face_from_vectors`/`grid_faces`: 퇴화 면은 숨기지
  않고 `degenerate`로 보고.
- `run_worlds`: 시드/다이얼 스윕 같은 독립 씬 변형을 월드 배치로.
  딥카피 격리(월드 간 간섭 없음), 고정 용량(capacity) 초과 시 오류,
  워커 수와 무관하게 입력 순서 결과.
- `group_by_dof`/`choose_kernel`/`pack_tiny`/`supernode_chunks`:
  유사 DOF 버킷, 작은 월드는 워프 레인(32) 패킹, 큰 개체 집합은
  희소 초노드 구간 분할. 임계값(tiny ≤64, supernode ≥512)은 가정값.
- `close_pairs_grid`/`collision_candidates`: 군중 근경 간격·충돌
  광역 판정을 균일 그리드(초노드 셀)로. 결과는 전쌍과 정확히 같고
  후보 열거만 줄어든다. 실측(test_steel_parallel.py): 3,000명
  후보 8,425 vs 전쌍 4,498,500, 0.012초. 충돌 800개 후보 3,177 vs
  319,600, 히트 전쌍과 동일. 전부 한 셀에 몰리면 전쌍으로 퇴화함을
  명시한다. 현재 근경 캡 60(1,770쌍)에서는 어느 쪽도 무방하고,
  캡을 올릴 때 쓰는 층이다.
- `sync_step_batch`: 동일 (strength, tolerance, jitter) 개체를
  파라미터 그룹 배치로. 수식은 engine 동기화 모델과 동일하고
  노이즈는 입력으로 받아 순수·재현 가능하게 유지.

한계: Python 판정 층이지 GPU 커널이 아니다. 워프/타이니/초노드는
스케줄링·그룹핑 결정이며 하드웨어 주장이 아니다. 순수 Python
수식에서는 스레드 이득이 없고, 실제 이득은 그리드 후보 축소와
그룹핑이다. engine 본체에는 아직 배선하지 않았고 라이브러리 층이다
(prompt_compile/pipeline_bridge와 같은 위치).
테스트: `python3 test_steel_parallel.py` (전부 PASS, 기존
test_sync/test_crowd도 통과).

## 디테일 상향 보정 층 (detail_fields.py, 2026-12-18)

머리카락 운동·피부 모공·미세 불균형을 벡터합 필드로 재현할 때
몇 명까지 가능한지 실측한 층. 티어 선언(가정값): light 6,144점
(머리 가이드 128×12, 피부 64×64, 비대칭 512), standard 21,504점
(256×16, 128×128, 1,024), hero 94,208점(1,024×24, 256×256,
4,096). 필드 평가는 1인당 프레임당 22,528 / 73,728 / 327,680회.

실측 (2026-12-18, Python 3.12, 중앙값): 현재
`steel_parallel.deform_points` 그대로는 점×필드마다 거리·제곱근을
다시 계산해 standard 1인 294ms/frame이라 실시간 불가. 가중치를
템플릿당 한 번 캐시하면 같은 벡터합을 곱셈-덧셈만으로 평가해
standard 1인 15.7ms, light 4.5ms, hero 74.6ms (순수 Python, 이
모듈). NumPy 배치 행렬곱이면 standard 0.7ms·hero 3.0ms까지
내려가지만 NumPy는 이 레포 의존성이 아니며, 그 수치는 도입 시
천장이다. 같은 템플릿 재사용 측정이라 서로 다른 인물 템플릿에서는
메모리 대역폭만큼 더 든다.

- `DetailTemplate`: 컴포넌트별 점+캐시 가중치, 프레임마다 필드
  벡터만 교체. `deform_points`와 수치 일치 검증(오차 2.2e-16).
  점 구간은 초노드 청크로 처리(스케줄링일 뿐 결과 동일).
- `capacity(tier, budget_ms, path)` / `lod_plan(near_people, ...)`:
  실측 ms/인 기준 용량과 근경 LOD 배정. 24fps 프레임 예산
  41.7ms를 디테일 층이 전부 쓴다고 가정하면 순수 Python 캐시
  경로로 standard 2명, light 9명, hero 0명. 60명 근경은
  hero 2·standard 10·light 48 배정 시 NumPy 경로 40.7ms/frame
  실측(standard 60명 기준)이지만 순수 Python에서는 대부분
  선언 전용(파라미터만, 프레임 평가 없음)으로 강등된다.
- `correct_hair_chain`: 필드 변형이 늘린 가이드 가닥 길이를
  루트 고정 반복 투영으로 복원. 가닥 간 충돌·굽힘 강성은 없음.
- `smooth_vectors`: 프레임 간 필드 벡터 지수 스무딩. 없으면
  미세 불균형·머리 관성이 깜빡임으로 읽힌다.
- `compile_detail_fragments`: 디테일 선언(머리 운동 0..1, 모공
  밀도/깊이, 비대칭 mm)을 시각 언어 문장으로 번역하고 구간화·
  소실을 `unsupported`에 기록(prompt_compile과 같은 규약).
  1mm 미만 비대칭은 프롬프트가 못 잡아 dropped로 기록한다.

한계: 모공은 본래 텍스처/노멀 필드이고 피부 그리드 점 평가는
최악 경우 프록시다. 실제 운용은 모공 패턴을 텍스처 파라미터로
두고 프레임당 저해상도 신축 필드만 평가하는 쪽이 맞다. 이 층은
선언·평가·번역까지이며 생성 모델이 모공·개별 가닥을 그리는지
보장하지 않고, framecheck도 픽셀에서 모공 동일성을 검증하지
못한다. engine 본체 배선은 아직 없고 라이브러리 층이다.
테스트: `python3 test_detail_fields.py` (전부 PASS).

## 남의 영상 분석 추출 층 (video_extract.py, 2026-12-18)

생성 전 판정의 역방향: 기존 영상 프레임에서 벡터를 추출해 같은
어휘(골격·변형·면·궤적)로 구조를 분석한다. 입력은 프레임 행렬
(픽셀 튜플/그레이스케일) 또는 바이너리 PPM/PGM(`read_ppm`, ffmpeg
프레임 덤프 등 외부 추출 전제). 개체는 framecheck와 같은 선언
색상 마스크 규약이다.

- `extract_entity`: 마스크 중심·bbox·채움률, PCA 주축(방향 벡터·
  고유값·신장률 — 칼날/사지형 마스크는 한 축이 지배, 몸통형
  덩어리는 두 축이 비슷)이 골격 프록시, bbox 면 쿼드(u/v 벡터·
  법선·면적, steel_parallel 규약)가 면 프록시. 마스크가 없거나
  최소 픽셀 미만이면 추측하지 않고 `present: false`로 보고한다.
- `deformation`: 기준 프레임 대비 크기 스케일 벡터·면적비·
  squash 비율(찌그러짐 프록시).
- `trajectory`: 중심 궤적, 속도·가속도 벡터(px/s, px/s², 선언
  fps 기준), 경로 길이, 결측 프레임 간격 표시.
- `block_motion_vectors`: 블록 매칭(정수 픽셀) 움직임 벡터.
  무늬 없는 블록은 어디든 맞아떨어지므로 mean SAD와
  `low_confidence`를 숨기지 않고 보고한다.
- `mask_contact`: 마스크 간 최소 거리·겹침 픽셀(접촉/관통
  프록시, framecheck와 같은 한계).
- `extract_video`: 위를 묶은 `video-extract/1` 결과, trace_id 통과.

한계: 의미 인식이 아니다. 사람·칼·얼굴을 알아보는 게 아니라 선언
색이 어디 있는지를 잰다. 2D 화면 평면뿐이라 깊이 없음, 가림
뒤 동일성 추적 없음(같은 색=같은 개체라는 선언이 전제), 블록
매칭은 정수 픽셀·텍스처 의존, PCA 축 부호는 임의라 +x 반평면으로
고정, 임계값(최소 마스크 4px, SAD 경고 24)은 가정값이다. 추출은
측정까지이며 그 움직임이 좋은 연출인지는 사람 판단이다. engine
본체 배선은 없고 라이브러리 층이다.
테스트: `python3 test_video_extract.py` (합성 프레임: 이동 막대
속도 96px/s·신장률, 정사각 덩어리 축 없음, squash 0.5/2.0,
접촉 거리, 블록 벡터 (3,0) 정확 복원, 무늬 없음 저신뢰 표시,
PPM 왕복 — 전부 PASS).

## 시간축 컴파일 (timeline_compile, 2026-12-19)

directingskill timeline-spec(5축·키프레임·램프·전환) 소비. 세 갈래:
생성 프롬프트 / 합성 타임라인 JSON(자막·타이틀·박자 전용, 생성 물리·
프리비즈 대체 아님) / 검수 체크리스트 + 명세·비평 쌍 템플릿.
린트: 피사체/카메라 이동 혼동, 축선 횡단, 형용사 단독, 카메라 수치 누락,
구간 겹침, 램프 곡선. explore 단계 누락은 warning, execute는 error.
선언·손실 기록까지가 천장, 모델 준수 보장 없음. 평면 프리미티브로
DSL 인과 층을 대체하지 않는다.

### 개체별 시간율 entity_time (2026-12-19)

명세 원문 `docs/time-stop-spec-20261219.md`(“시간정지 연출 — 우리 파이프라인
적용 명세”)의 어휘를 `timeline_compile`에 구현. 구간마다
`entity_time: [{entity, rate, color, release_on_contact?}]`를 선언한다.

- **린트**: `rate`는 0 이상 실수 — `rate=0.0`은 `entity_time` 안에서만 허용하고
  전역 `speed_ramp`의 `rate<=0`은 기존대로 린트 오류(`speed_ramp`). `rate<0` 차단
  (`entity_time_rate`), **`rate>1.0` 허용**(개체별 가속·상대 배속 차이, 예: 전투신
  주인공 1.5·적 0.8~1.0 — 오류 아님). `color`는 `full|desaturated`
  (`entity_time_color`), `others` 와일드카드 구간당 1회·중복 금지
  (`entity_time_wildcard`). `release_on_contact`는 같은 `entity_time`의 선언 개체를
  가리키고 해당 항목 `rate=0.0` 필요, `state_diff.contacts`의
  `contact_start_s`/`contact_end_s`(또는 `start_s`/`end_s`)가 구간 안에서
  `start<end`여야 한다(`entity_time_release_on_contact`).
- **해제 경계**(`entity_time_release`): 동결 구간(rate 0 또는 desaturated) 다음 구간은
  동결 구간 `t_end`에서 시작하며 전 개체 `rate: 1.0, color: full` 복귀를 한 구간
  경계에서 선언해야 한다. 동결 구간에 `others`가 있었으면 해제 구간에도 `others`
  복귀가 있어야 한다. 동결 구간이 마지막이면 오류.
- **추상어 금지**(`abstract_time_stop`): 구간 5축 문장에 “시간정지”·“시간 정지”·
  “time stop” 같은 추상어만 쓰면 오류(explore는 warning). 물리 증거(공중 물방울
  고정·머리카락·옷자락 정지·표정 유지)로 번역한다.
- **프롬프트 조각**: 동결 구간마다 “X만 컬러로 움직이고 나머지는 회색으로 완전히
  정지 — 공중에 떠 있던 물방울이 그대로 멈춰 있음; 머리카락과 옷자락이 흔들리지
  않고 멈춰 있음; 입을 벌린 표정이 그대로 유지됨.”을 반복 선언한다. 구간 선택
  `evidence` 목록으로 기본 물리 증거를 대신할 수 있다. `release_on_contact`는
  “cup은 protagonist가 만지는 동안에만 컬러로 움직이고, 손을 떼면 그 자리에서 다시
  멈춰 회색으로 돌아감 (접촉 3.2–6.4초)”로 컴파일. 해제 구간은 “모든 개체의 색이
  원래대로 돌아오고, 멈춰 있던 물방울·옷자락·사람들이 원래 속도로 한꺼번에 다시
  움직이기 시작함”.
- **상대 배속(가속) 컴파일**: 동결이 아니고 `rate`가 다른 구간은 물리 동작 증거로
  번역한다 — 예: “protagonist은 빠른 1.5× 전투 속도로 움직이고, others은 눈에 띄게
  느린 0.8× 속도로 반응함 — 빠른 개체의 팔다리 궤적에는 잔상이 길게 끌림; 느린
  개체는 같은 동작을 여러 프레임에 걸쳐 천천히 이어 감; 두 개체가 만나는 순간 빠른
  쪽이 먼저 도달함.” 동일 rate(예: 전원 1.5)도 “모든 개체가 일반보다 빠른 1.5×
  속도로 움직임”으로 컴파일한다.
- **손실 기록**: 개체별 `rate` 수치는 모델에 직접 못 가므로 항목마다
  `unsupported`에 `loss: "quantized"`로 원값·구간(0.0 / 0.0-0.5 / 0.5-1.0 / 1.0 /
  1.0-1.5 / 1.5+)을 남긴다. `release_on_contact` 접촉 시각은 문장으로만 전달되므로
  `loss: "partial"`. 알 수 없는 `entity_time` 필드는 `dropped`.
- **타임라인 JSON·체크리스트**: 이벤트에 `entity_time` 원본을 싣고, 동결 구간
  체크리스트에 “개체별 시간율(entity_time)·동결 개체 미동(프레임 차분)·주인공만
  컬러(채도 분리)·접촉 물건만 이동·해제 첫 프레임 연속성”을 추가한다.
- **테스트**: `test_prompt_compile.py`의 `test_entity_time_*` 그룹(동결 컴파일·
  린트 규칙·가속/상대 배속·양자화 손실).

### 유효 비트 트림 메타데이터 recommended_beat_window (2026-12-20)

레퍼런스 영상 4편 분석의 하네스 원칙 1(8초 통짜를 잇지 않고 1.5~3.5초 유효 비트만
트림해 후편집)을 `timeline_compile`에 구현. 시간이 있는 모든 구간에
`recommended_beat_window` 메타데이터를 산출한다.

- **선언**: 구간에 `beat_window: [start_s, end_s]`(또는 `{start_s, end_s}`)를 두면
  그대로 쓰고 `source: "declared"`. 좌표는 구간 `t_start`–`t_end`와 같은 시간축이며
  구간 안에 있어야 한다. 린트: 형식(`beat_window_format`), 범위(`beat_window_range`),
  구간 밖(`beat_window_bounds`), 길이(`beat_window_length` — 0.5~8.0초 하드 오류,
  1.0~4.0초 권장 밴드 밖은 warning; 이상 구간 1.5~3.5초).
- **자동 산출** (선언 없을 때): 기본 길이 `2.5초`(권장 밴드 중앙)로 핵심 액션 기준점에
  맞춘다. 기준점 우선순위: ① `state_diff.contacts` 접촉 창 중앙, ② `blocking.movements`
  중 이 구간에 드는 것(구간·타임라인 레벨)의 중앙, ③ `speed_ramp`에서 가장 느린
  지점(슬로우 임팩트), ④ 구간 중앙. 창은 구간 안으로 클램프하고, 1.5초 미만 구간은
  구간 전체를 비트로 삼는다(`clamped_to_short_segment: true`).
- **노출**: `timeline_json.events[].recommended_beat_window`와 최상위
  `recommended_beat_windows: [{segment, t_start, t_end, start_s, end_s, duration_s,
  clip_start_s, clip_end_s, source, anchor_s, anchor_source, in_recommended_band}]`.
  `clip_start_s`/`clip_end_s`는 구간(클립) 시작 기준 상대 시각이라 film-pipeline-mcp
  `post_edit_concat`의 `[start_s, end_s]` 트림에 그대로 넘긴다. 체크리스트에는
  “후편집 유효 비트 트림(1.5~3.5초)”이 추가된다.
- **테스트**: `test_prompt_compile.py` `test_beat_window()` (접촉·램프·블로킹·중앙
  기준점, 경계 클램프, 짧은 구간, 선언·딕셔너리 형식, 오류/경고 5종).

## 벡터 층 엔진 (vector_layers.py, 2026-12-19)

설계 문서 `docs/vector-layer-design-20261219.md`(\"스타일·배경·카메라 벡터 층 설계\")의
3·5·6·7·8절 구현. 스타일·배경·카메라를 물리 객체와 같은 **상태 벡터 + 속도 + 선언된
결합 간선 + 불변조건 투영**으로 다룬다. 생성기 밖의 선언·컴파일·검수 층이다.

- **층과 차원**: `style` 16, `background` 12, `camera` 9, `affect` 8, `subject` 6 (총 51차원,
  `CHANNELS`/`LAYER_DIMS`).
- **상태식**: `v[L](t+1) = v[L](t) + Σ gain·transfer(Δstate[from](t-lag)) − damping·v[L](t)`,
  `state[L](t+1) = project_invariants(state[L](t) + v[L](t+1))`. `Δstate[from]`는 소스
  채널의 앵커 대비 편차(`state−anchor`; 동적 채널은 앵커 0). 프레임 차분을 쓰면 일정한
  팬에서 시차가 0이 되므로 편차를 쓴다.
- **결합 간선**(선언된 것만): `{from, to, gain, lag_frames, transfer, clamp}`.
  주소는 `layer.channel`(예: `subject.velocity`, `camera.velocity`, `background.parallax`,
  `style.intensity`). transfer 5종: `linear`, `saturating`(tanh), `impulse_decay`
  (피크 홀드 감쇠 `y=max(x, decay·y_prev)`), `spring`(목표 편차와 현재 편차의 차 —
  gain=스프링 강성, 층 damping=마찰이라 카메라가 피사체 속도를 추종), `hold_step`
  (`hold_frames`마다 표본 유지, 다이얼 hold_scale로 길이 스케일).
- **불변조건 투영** (`project_invariants`):
  - `style`: 앵커 반경 상한(`anchor_radius`, 기본 0.35, 최대 0.5 초과 선언은 오류), 앵커
    복원(`anchor_restore`, 기본 0.015/프레임 — 충격 후 감쇠), 팔레트 비중 비음수·합=1
    (4슬롯), 정체성 표류 상한.
  - `camera`: `axis_side` 부호 고정(앵커 ±1; 밀리면 위반 기록 후 복원), `lens_mm`>0.
  - `background`: `parallax = −k·camera.velocity`(부호 = −카메라 방향; k는 선언된
    `parallax_gain` 또는 카메라→시차 간선 |gain|), 깊이 층 속도 `speed_near/mid/far =
    parallax × depth_weight`(near > mid > far 단조), 수평선 범위 `[0.05, 0.95]`.
    자체 환경 항은 `wind_x/y`, `particle_flow_x/y`, `fog_density`, `ambient_sway`,
    `env_parallax` 환경 채널에만 살고 시차 부호 채널에 들어가지 않는다.
  - `affect`: 건드리지 않는다(입력 층). affect→style 간선은 허용, style→affect 간선은
    금지(`affect_reverse_inference`, 역추론 오류 방지).
- **다이얼** `realistic`/`cinematic`/`cartoon`: gain_scale(1.0/1.35/2.0),
  clamp_scale(1.0/1.15/1.5), hold_scale(1.0/1.5/3.0)로 gain·clamp·홀드 길이를 스케일.
- **장르 프리셋 3종** (`PRESETS`, `presets()`):
  - `sword_clash`(검격, cinematic): 피사체 속도→카메라 스프링(gain 0.65, lag 4),
    카메라→배경 시차 −0.8, 임팩트 에너지→스타일 강도 0.25 impulse_decay,
    각성→채도 0.3 lag 6 saturating.
  - `chase`(추격, cinematic): 카메라 추종 0.8·lag 3, 시차 −0.9, 속도→스미어 0.3,
    임팩트→강도 0.2, 두려움→선 굵기 0.15, 각성→채도 0.25.
  - `static_dialogue`(정적 대화, realistic): 카메라 추종 0.25·lag 6, 시차 −0.3,
    각성→채도 0.15 lag 8, 긴장→프레임 홀드 hold_step lag 4(홀드 2프레임).
  - `demo_inputs(name, frames, fps)`는 합성 시뮬레이션용 결정론 드라이버 시리즈
    (sword_clash는 설계 7절과 같은 t=3s·7s 임팩트 2회).
- **린트** (`validate_declaration`): 순환 + sum|gain|>1 차단(`coupling_cycle_divergence`,
  다이얼 스케일 반영), 순환 ≤1은 경고, `background` 독립 선언·시차 양수 gain·비카메라
  시차 구동 차단, `camera.axis_side` 부호 충돌/0 차단, `style.anchor_radius`>0.5 차단·null
  경고, 팔레트 비중 검사, style→affect 역추론 차단, 미지 채널·transfer 거부, 고정 앵커
  층 없음 경고.
- **컴파일** (`compile_vector_prompt`): 이중 계산 방지 규칙 — 피사체 절대 운동과 카메라
  절대 운동을 동시에 쓰지 않는다. 피사체→카메라 추종 간선이 있으면 `reference_frame=
  subject`(카메라는 피사체 기준 좌표의 상대 운동, 지연 프레임 명시), 아니면 `camera` 기준
  (피사체는 상대 운동). 명시적 `reference_frame`이 우선. 결과에 `motion_statements`,
  `double_count {subject_absolute, camera_absolute, ok}`, `checklist`, 측정 가능/선언 전용
  변수 분리 목록을 담는다. `prompt_compile.compile_prompt(spec)`이 최상위
  `vector_layers` 키(선언 dict 또는 `{declaration, scene}`)를 받아 이 컴파일을 합친다.
- **MCP 도구 4개** (stdio `server.py`, JSON 문자열 반환):
  - `vector_layer_presets(name="")` — 프리셋 목록 또는 하나의 선언 JSON
  - `vector_layers_lint(declaration="", preset="", dial="")` — 선언 린트(verdict/1)
  - `vector_layers_eval(declaration="", preset="", frames=240, fps=24, dial="",
    inputs="", include_series=False)` — 궤적 시뮬레이션 + 지표(카메라-피사체 상관·지연
    상관, 스타일-임팩트 상관, 앵커 거리, 시차 오차/부호/단조, 팔레트 합 오차)
  - `vector_layers_compile(declaration="", preset="", scene="")` — 프롬프트 조각·체크리스트
- **수용 테스트** (`test_vector_layers.py`, 설계 6절 5종 모두 포함):
  1. 발산 차단: 순환 + sum|gain|>1 선언을 lint가 차단(다이얼 스케일 반영), evaluate는 궤적 없이
     롤백. 순환 ≤1은 경고만.
  2. 표류: 임팩트 100회 누적 후 style 앵커 거리 ≤ 반경(0.35), 팔레트 합=1 매 프레임;
     무앵커 대조군은 반경을 한참 넘어 표류.
  3. 시차: 카메라 우이동 시 배경 층 속도 전부 음수·깊이 순 단조, `parallax=−k·camera.velocity`
     오차 0(구조적); 좌이동은 전부 양수.
  4. 이중 계산: 컴파일 출력에 피사체 절대 운동과 카메라 절대 운동이 동시에 나타나지 않음.
  5. 결정론: 같은 선언 재실행 시 채널 궤적·지표가 정확히 동일.
- **한계**: 설계 7절과 같이 시뮬레이션은 선언 층 내부의 일관성만 증명한다. 생성기가
  컴파일된 프롬프트를 따르는지는 별개 문제이고 보장·측정하지 않는다(5절 1번). 모든 수치
  기본값·다이얼 스케일·프리셋 gain은 합성 시뮬레이션으로 조정한 **가정값**이다.


## 액션 블로킹 엔진 (action_blocking.py, 2026-12-19)

〈좀비 대량 학살전〉 4컷 실사 실패 포스트모템(`work/zombie_action/postmortem_lessons.md`)의
교정 규칙을 선언·린트·컴파일로 옮긴 층. 생성기 밖의 선언·검사 층이며 모델 준수를 보장하지
않는다. 어휘 가이드는 directingskill `action-blocking` 스킬, 프롬프트 산문 린트는 Canvaslint
`blocking_prompt_*`, 통합은 film-pipeline-mcp `prepare_shot(blocking=...)`.

- **구조 선언** `blocking: {layout, cast, actions, movements}` →
  `validate_blocking(decl)` (verdict/1, tool `action_blocking`).
  - **진영 분리**: `cast[].faction: "ally" | "enemy"`(옵셔널, 기존 결투 씬 하위 호환).
    faction이 선언되면 `ally → ally` 공격·사격·타격(`blocking_friendly_fire` 오류),
    아군을 향한 `facing`, 등 뒤 사선(`line: behind_self`)을 막는다. `enemy` vs `enemy`·
    faction 미선언 씬은 그대로 통과.
  - **진영 간 외형·실루엣 대비**(`blocking_faction_contrast`): ally·enemy 공존 시 각 진영
    `silhouette`(명도·복장·자세) 선언, 미선언은 경고, 두 진영이 같은 실루엣 문자열이나
    같은 `colors`를 쓰면 오류.
  - **인물 고정**(`blocking_figure_lock`): 주연은 `lane: left|center|right` 또는
    `at: [x,z]` + `facing` 필수, 적군은 `zone`(foreground/midground_left·center·right,
    background) 또는 `at`. 같은 레인 두 주연 + 분리/이동 선언 없음은
    `blocking_lane_collision`.
  - **3D 입체 사선 배치**: `layout: diagonal_3q` 표준, `front=…, back=…` 같은 2D 평면
    분할은 `blocking_layout_plane_split` 오류, 미선언·비사선은 `blocking_layout_missing` 경고.
  - **임의 이동 차단**(`blocking_move_unannounced`): `weave/dart_behind/step_over/
    cross_behind/slide_between/vault_over/pass_each_other` action은 같은 actor의
    `movements` 선언(kind·path·t_start/t_end, `lane_change`는 from/to)이 있을 때만 통과.
  - **근접 거리**(`blocking_melee_range`): 근접 action은 `contact: {part, distance_m}`이
    있고 `distance_m`이 0.5~1.0m(팔 닿는 거리, 가정) 안이어야 한다. `target`이 cast에
    없으면 `blocking_target_unknown`.
  - **사격 off-hand 고정**(`blocking_offhand_unpinned`): 총기 cast/사격은 `off_hand`나
    `grip`에 `two-handed pistol grip` 또는 `off-hand tucked at chest/hip guard`가 필요.
    잡기와 사격을 한 action/문장에 섞거나(contact 대상 없음), 대상·거리 없는 허공 잡기도 오류.
  - **물리 인과 3박자**(`blocking_physics_causation`): 넘어짐·밀림·낮춤 동사(`shove`, `kick`,
    `thrust`, …)나 `effect: shove_flat|hurled_backward|drops_low`에는
    `causation: {contact_part, force_dir, collapse}`([접촉 부위 → 힘 방향 → 붕괴/회피 자세])
    필요. `contact.part`가 contact_part를 대신할 수 있다.
  - **과장 트리거**(`blocking_exaggeration_trigger`, warning): sparks·spinning brass casing·
    bright muzzle flash·muzzle flash floods·rolling blast·colossal arc 등.
- **프롬프트 산문 스캔** `lint_action_text(text, declaration=None, cast_names=None)` (verdict/1,
  tool `action_blocking_text`): `blocking_prompt_weave`(선언 movements가 덮으면 통과),
  `blocking_prompt_depth_plane`, `blocking_prompt_melee_range`, `blocking_prompt_friendly_fire`,
  `blocking_prompt_exaggeration`, `blocking_prompt_physics_causation`(문장별 3박자 확인),
  `blocking_prompt_offhand`(사격 문장 off-hand 고정, 잡기+사격 한 문장 혼합, 허공 잡기).
- **컴파일** `compile_blocking(decl)` (`blocking-compile/1`): 3/4 사선 스테이징·cast 잠금
  (레인·facing·off-hand)·진영 대비·선언된 이동·action 문장(접촉→힘→붕괴)·고정 어휘
  (`brief crisp muzzle pop`, `black liquid splash`) 영어 프롬프트 조각. 과장 트리거·미지
  동사·비사선 layout은 `unsupported`에 `dropped`.
- **배선**: `timeline_compile`은 구간 5축 산문에 `lint_action_text`를 돌리고(explore는
  warning, execute는 error) `timeline.blocking`이 있으면 검증·컴파일 결과를 `blocking`에
  싣는다. `compile_prompt`는 최상위 `blocking` 키를 받아 컴파일을 합치고
  `blocking_compile`에 남긴다.
- **MCP 도구 2개** (stdio `server.py`): `action_blocking_lint(text, declaration, cast_names)` — 산문 스캔 + 구조 선언 린트, `action_blocking_compile(declaration)` — 프롬프트 조각·손실 기록.
- **테스트** `test_action_blocking.py`(52 tests): 구조 린트 규칙별 통과/실패(진영·실루엣
  대비·레인·3/4 사선·이동·근접 거리·타깃·오사·3박자·off-hand·허공 잡기·과장), 산문 스캔
  (좀비 프롬프트 텍스트 전 규칙 검출/깨끗한 문장 통과/선언 movements·off-hand 억제),
  컴파일 조각·손실 기록, `timeline_compile`·`compile_prompt` 연계·결정론.

## 운동 사슬·프리비즈→키프레임 역추출 루프 (motion_chain.py, 2026-12-21)

사용자 승인 검술·모션 파이프라인 규칙(명세 `docs/motion-chain-spec-20261221.md`)을
선언·린트·컴파일로 옮긴 층. 생성기 밖의 선언·검사 층이며 모델 준수를 보장하지 않는다.
어휘 가이드는 swordskill `motion-chain/SKILL.md`(실루엣·그립·칼집 클리어런스 잠금).

- **운동 사슬** `validate_motion_chain(decl)` (verdict/1, tool `motion_chain`):
  `actions[].decompose`(발/골반/팔 위치 분해)와 `chain`(링크별 정점 시각,
  `{pelvis, shoulders, arm, blade_tip}` 또는 `[{part, t}]`, 한국어 키 허용)을 본다.
  - `motion_decompose_distal_only`(오류): 분해가 말단(손·손목·칼·무기)만 — 중심에서
    말단으로 가는 사슬이 성립하지 않음. `motion_decompose_center_missing`(경고):
    기본 요소에 골반/코어 없음. `motion_decompose_missing`/`unknown`/`format`.
  - `motion_chain_wrist_driven`(오류): 정점 시각이 `pelvis < shoulders < arm < blade_tip`
    순으로 엄격히 증가하지 않음(팔·칼끝 선행 = 손목 구동). `motion_chain_incomplete`(오류):
    4링크 누락. `motion_chain_missing`/`bounds`/`unknown_link`(경고), `motion_chain_order`(통과 기록).
  - 컴파일 `compile_motion_chain` (`motion-chain-compile/1`): `동작 분해: 발 → 골반 → 팔 — …`
    + `베기는 손목이 아니라 골반에서 시작됨 — 회전의 힘 정점이 골반 → 어깨 → 팔 → 칼끝 순서로
    차례로 전달됨 (골반 0–25%, 어깨 25–50%, 팔 50–75%, 칼끝 75–100% 구간)` 조각. 정점 시각은
    구간 대비 25% 밴드 `quantized`(구간 없으면 `partial`), 어긋남·누락·말단 전용은 `dropped`.
- **프리비즈→키프레임 역추출 루프** `validate_keyframe_loop(decl)` (verdict/1, tool
  `keyframe_loop`): `source`(previz/first_clip), `steps`, `keyframes`, `fix_windows`,
  `smoothing`, `clip_duration_s`.
  - `source`: 원샷(text→video) 값은 `keyframe_loop_oneshot`(오류), 모르는 값은 경고.
  - `steps`: 표준 7단계 `decompose → rough_motion → previz → keyframe_extract → regenerate
    → timestamp_fix → apply`. `keyframe_extract`·`regenerate` 누락 오류
    (`keyframe_loop_step_missing`), 순서 이탈 오류(`keyframe_loop_step_order`), 추출 앞에
    프리비즈/러프 모션 단계 없음 오류(`keyframe_loop_source_missing`).
  - `keyframes`: `[{t, pose}]` 또는 정수 개수. 2장 미만 오류, 권장 4~12장(워크플로 예: 8장)
    밖은 경고(`keyframe_loop_keyframe_count`). `t` 엄격 증가·클립 범위 검사.
  - `fix_windows`: 타임스탬프 핀포인트 수정 `[{t_start, t_end, instruction}]`. 폭 1.0초 초과는
    `keyframe_loop_fix_window_wide` 경고, 겹침 경고, 클립 밖 오류, 지시문 없음 오류.
  - 컴파일 `compile_keyframe_loop` (`keyframe-loop-compile/1`): `러프한 프리비즈에서 역동적인
    중간 포즈 키프레임 이미지 8장을 뽑아 레퍼런스로 다시 투입하고 …`, `루프 순서: …`,
    키프레임별 `[0.40–0.45초 구간] 역동적인 중간 포즈: …`(0.05초 밴드 `quantized`),
    `[3.20–3.60초 구간만 수정] 지시문 — 이 구간 밖의 동작과 타이밍은 그대로 유지함`
    (초 단위는 문장에 그대로, `partial`).
- **배선**: `compile_prompt` 최상위 `motion_chain`·`keyframe_loop` 키를 받아 조각·손실을
  합치고 `motion_chain_compile`·`keyframe_loop_compile`에 남긴다(비객체는 `dropped`).
- **한계**: 선언·린트·컴파일 층일 뿐 모델 준수를 보장하지 않는다. 칼집 클리어런스와 1프레임
  스냅백(24fps 약 0.017초)은 생성 후 사람 프레임 검수 항목이다. 임계값(권장 키프레임 4~12장,
  수정 구간 1.0초)은 가정값이다.
- **테스트** `test_motion_chain.py`(62 tests): 운동 사슬 순서·경계·한국어 키·분해 말단 전용·
  누락, 루프 원샷·단계 순서·키프레임 수·시간·수정 구간 폭/겹침, 컴파일 조각·손실 기록,
  `compile_prompt` 연계·결정론.

## GNM 브리지·포즈시트 (gnm_bridge.py·pose_sheet.py, 2026-12-22, 선택 모듈)

`gnm_bridge.py`와 `pose_sheet.py`는 **선택 모듈**이다 — choreo 코어(engine·motion_chain·
prompt_compile 등)는 계속 표준 라이브러리만 쓴다. 선택 모듈이 없거나 의존성이 없어도 기존 테스트는
전부 통과하고, `gnm_bridge` import 자체도 numpy 없이 된다(무거운 import는 함수 안에서 하고, 없으면
설치 안내를 담은 `ImportError`). 스키마·API 상세는 `docs/gnm-bridge-spec-20261222.md`.

- **외부 연동(선택, Apache-2.0)**: google/GNM(`github.com/google/GNM`, main `69a73d4`/google-gnm
  3.0.0)과 HF `google/gnm-v4` `v4_0/gnm_body.npz`(78.7MB, gated=false). choreo 자체 라이선스
  (PolyForm Noncommercial 1.0.0)는 그대로이며 GNM 코드·가중치를 재배포하지 않는다.
- **설치(NumPy-only, TensorFlow 불필요)**:
  `git clone https://github.com/google/GNM && pip install --no-deps ./GNM` +
  `pip install numpy absl-py etils jaxtyping typing_extensions immutabledict scipy`(+PNG는 `pillow`).
  google-gnm은 PyPI에 없고 `pip install .`은 TensorFlow를 끌고 오므로 `--no-deps`. 모델은 첫
  `load_full_model()`이 내려받거나 `GNM_CACHE_DIR`/`cache_dir=`/`path=`로 지정.
- **스켈레톤 부분 로드** `load_skeleton(path=None, cache_dir=None)` — npz에서 7키만 zipfile로 읽는다
  (`template_joint_positions`·`joint_identity_basis`·`joint_parent_indices`·`joint_names`·
  `bone_aligned_template_joint_orientations`·`skeletal_pca_mapping`·`template_vertex_positions`,
  0.74MB, ~0.03s). 전체 메시 옵션: `load_full_model()`(1.7s, ~480MB RSS) → `posed_vertices(model,
  rotations)`(37,105 정점)·`model.triangles`(74,000).
- **축 변환(bone_aligned ↔ world)**: GNM Body v4 `rotation_frame='bone_aligned'` — 월드 축 `a`·각 `θ`
  → `r_bone = B_j^T (θ â)` (`world_axis_to_bone_aligned(skeleton, joint, world_axis, angle_rad)`),
  `bone_aligned_to_world_aligned()` / `world_aligned_to_bone_aligned()` (`r_world = B_j r_bone`, GNM
  내부 식 그대로), `local_axis_world_direction(skeleton, joint, k)` (= B_j[:, k]).
- **좌표 변환**: GNM(+x 인물 왼쪽·+y 위·+z 정면) → choreo(`-x, y, -z`) `gnm_to_choreo_point()`
  (180° 요 회전). choreo `engine.project()`는 +x를 화면 오른쪽으로 둔다(x=화면 오른쪽, 작은 z가
  카메라 앞) — 이 변환으로 GNM 정면이 카메라(−z) 쪽을 향하고 인물 왼손은 화면 왼쪽에 온다(choreo
  기존 월드 규약과 같은 좌우).
- **`fk_track(skeleton, rotations, identity=None, translation=None, fps=30.0, links=None)`** →
  `gnm-pose-track/1` JSON dict: `{schema, coordinate_frame:'gnm_world', rotation_frame, fps, frames,
  joint_names[64], joint_parents[64](root −1), world_joints[T][64][3](m),
  local_angular_speeds[T][64](rad/s, 자기 채널), rotation_channels{…},
  local_rotations_xyzw[T][64][4], world_rotations_xyzw[T][64][4], links{pelvis, shoulders, arm,
  blade_tip: {channels, point, points[T][3]}}}`. `local_angular_speeds`는 관절 j의 로컬 회전행렬 R_j(t)의
  이웃 프레임 간 측지 각/Δt(내부 중심차분, `arctan2`로 소각 정밀도 보존) — 부모 회전·루트 위치는
  들어가지 않는다. `default_links(side='left', blade_length_m=0.9)`가 채널 관절과 대표점 규칙
  (pelvis=hips, shoulders=양 어깨 중점, arm=elbow, blade_tip=hand+0.9m×unit(middle_1−hand) 가상 칼끝).
- **회전 채널(2026-12-24 추가, 선택 필드 — 기존 필드·테스트 그대로)**: `local_rotations_xyzw`(부모 기준
  로컬 회전) · `world_rotations_xyzw`(월드 회전 `W_j = W_parent · R(local_j)`) — 단위 쿼터니언
  `[x, y, z, w]`, 관례 `world_aligned_local`(GNM 월드/레스트 축 기준, 레스트 포즈에서 `W_j = I`,
  bone_aligned 입력은 `r_world = B_j r_bone` 변환 후 지수사상, 클램프 없음, 소수 8자리).
  위치만으로는 알 수 없는 **뼈축 둘레 트위스트(roll)** 가 여기에 남는다 — bone_aligned 에서 팔·다리
  관절의 자식 뼈 방향은 로컬 축 2 와 나란하다(실측: left_arm·left_elbow·right_elbow·
  left_hand_middle_1 = ±e2). 헬퍼 `local_world_rotation_matrices` · `rotation_matrices_to_quaternions` ·
  `quaternions_to_rotation_matrices`, 상수 `ROTATION_CHANNEL_CONVENTION`.
- **BVH 회전 소스(previz_3d.export_bvh, 2026-12-24)**: 트랙에 회전 채널이 있으면 그 실제 로컬
  회전을 그대로 BVH `Zrotation Xrotation Yrotation` 오일러로 옵긴다 — `B_j(k) = M · W_j(k) ·
  W_j(rest)^T · M^T`(M = GNM→choreo 점 변환 physical diag(1,1,−1) | legacy diag(−1,1,−1),
  반사여도 det +1 회전), `L_bvh_j = B_root | B_p^T B_j`. 채널이 없는 예전 트랙만 위치에서
  최단호(swing) 복원(트위스트 0)으로 자동 폴백. `export_bvh_info()` / `track_rotation_source()` /
  `write_bvh(..., info=dict)` 가 `rotation_source`(`native_local_rotations` |
  `reconstructed_from_positions`)를 돌려주고 `previz_bundle` 매니페스트 `files.bvh[i].rotation_source`
  에 실린다. 형식이 겪진 채널은 ValueError(조용히 폴백하지 않음). 실측: `gnm_body` 30fps 12프레임에서
  전완 롤 +38.42°(frame 3) / −38.62°(frame 9) 보존 vs 위치 복원 0.0001°, BVH 월드 방향 오차 0.00014°,
  위치 오차 0.00013cm; physical/legacy 거울은 `legacy = S_x · physical · S_x`(det +1).
- **`motion_chain.link_peaks(track, mapping=None)`** (stdlib): 링크 채널의 자기 채널 각속도를 직교 합
  sqrt(Σ s_c²)으로 묶어 최댓값(동률이면 이른 프레임)의 시각 `k/fps`를 `{pelvis, shoulders, arm,
  blade_tip}`으로 돌려준다 — 기존 `validate_motion_chain()`의 `chain` 필드에 그대로. 월드 위치
  속도를 쓰면 (1) hips 루트는 자기 원점 회전이라 위치 속도가 항상 0, (2) 자식 관절 월드 속도에 부모
  기여가 섞여 엘보 월드 정점(0.117s)이 어깨 로컬 정점(0.183s)보다 앞서 `motion_chain_wrist_driven`
  오탐이 난다 — link_peaks는 로컬 각속도만 본다.
- **`pose_sheet.project_track(track, lens_spec=None, camera=None, frames=None, entity='gnm')`**
  (stdlib): `engine.project()` 규격(센서 36×20.25mm·1920×1080) 2D `nodes`/`edges`
  (`{schema:'gnm-pose-sheet/1', frames:[{frame, t, skeleton:{nodes, edges}, links}], lens, camera}`).
  노드 `{id:'gnm.<joint>', entity, joint, screen, depth_m, in_frame}`, 엣지 63본(부모→자식).
  `auto_camera(track)`는 몸이 화면의 ~72%를 채우도록 카메라 위치를 잡는다(기본 카메라 (0,2,−20)는
  20m 거리라 인물이 작다).
- **PNG(선택 Pillow)**: `render_frame_png(track, frame_index, out_path, camera=None, silhouette=None,
  triangles=None)`(기본 960×540; 스틱맨 + blade_tip 무기 선 + 선택 실루엣)와
  `render_pose_sheet(track, out_path, frames=None, count=4, cols=None, silhouette={frame: verts}, ...)`
  (키프레임 그리드; 실루엣은 `posed_vertices()` 정점 + `model.triangles`를 삼각형 폴리곤으로 채움 ~0.3s/
  프레임, 삼각형 없으면 점찍기).
- **실측(2026-12-22, 60fps 0.50s 왼팔 대각베기 합성 모션, 스켈레톤 부분 로드)**: 자기 채널 각속도 정점
  `pelvis 0.100 < shoulders 0.183 < arm 0.283 < blade_tip 0.317s` → `validate_motion_chain` 통과
  (`motion_chain_order`), `compile_motion_chain`이 `베기는 손목이 아니라 골반에서 시작됨 — …` 생성
  (양자화 손실 4건). 같은 모션의 월드 위치 속도는 pelvis 0.000s(루트 정지)·arm 0.117s로 어긋난다.
  FK는 google-gnm 전체 모델 `joint_transforms_world`와 최대 차 0.0, `fk_track` 31프레임 ~0.13s,
  `link_peaks` ~0.2ms, `project_track` 31프레임 ~0.02s, 실루엣 PNG ~0.3s/프레임, 4키프레임 실루엣
  그리드 ~1.1s(모두 CPU).
- **테스트** `test_gnm_bridge.py`(23 tests): stdlib 17건(numpy/PIL 없이 `python3 -S` 통과) — `link_peaks`
  정점 패턴·직교 합·동률·mapping·오류, 월드 위치 속도 `wrist_driven` 오탐 방지, 좌표 변환(카메라 방향),
  `nodes/edges` 투영의 `engine.project()` 일치·뒤쪽 카메라 노드·`auto_camera`·`pick_frames`, 스틱맨 PNG,
  numpy/PIL 누락 `ImportError` 안내, 트랙 JSON 왕복. numpy 쿼터니언 도우미 1건(행렬↔쿼터니언 왕복·오류).
  GNM 통합 4건(venv: numpy+google-gnm+`gnm_body.npz`) — 부분 로드 크기(<1MB)·축 변환 항등·전체 모델 FK
  패리티, 베기 정점 `0.100<0.183<0.283<0.317` 통과·월드 속도 함정, 실루엣 PNG·4키프레임 그리드,
  회전 채널(단위 쿼터니언·직교·det+1·FK 패리티)과 전완 뼈축 60° 롤(손 위치 불변, local/world twist
  60°, BVH native −60° vs 위치 복원 0°). 위임 실행:
  `GNM_CACHE_DIR=... CHOREO_GNM_PYTHON=<venv python> python3 test_gnm_bridge.py`. `test_previz_3d.py`(15 tests):
  기존 11 + 네이티브 회전 채널 4건(순수 뼈축 롤 60° 보존 vs 폴백 0°, 위치·월드 방향 왕복(rest_frame 0/2,
  physical/legacy), `det(R)=+1`·거울 `S_x·R·S_x` 손방향(handedness), world-only·형식 오류·폴백).
- **한계**: GNM Body는 2026-12-21 공개 프리뷰(API·가중치 버전 변동 가능). 포즈 보정 없음(LBS 과굽힘
  부피 손실 가능), 관절 한계값 없음(한계표는 우리 쪽 정의 필요), 영상→Body 포즈 추정기 없음(포즈 벡터는
  직접 저작·외부 피팅). `blade_tip` 길이 0.9m·양 어깨 채널·직교 합 규칙은 가정값이다. `pose_sheet.project_track`
  기본값은 legacy(좌우 반전)지만, `controlnet_export`·`previz_bundle`·`previz_3d`는 기본
  `camera_convention="physical"`(좌우 비반전)으로 내보낸다 — 아래 "3D 프리비즈·ControlNet 가이드" 절 참고.

## 3D 프리비즈·ControlNet 가이드 (controlnet_export.py, 2026-12-24)

`gnm-pose-track/1`(64관절 `world_joints[T][64][3]` m + 회전 채널 `local_rotations_xyzw`·`world_rotations_xyzw`)을
2D ControlNet 가이드로 변환한다. 투영·키포인트·데이터 패스는 표준 라이브러리로 동작하고, PNG 렌더링은
선택적 Pillow, 메시/삼각형 Z-버퍼 래스터화는 선택적 NumPy 가속(관절 캡슐 폴백은 stdlib).

- **OpenPose**: `export_openpose_data`·`render_openpose_png`(COCO-18·BODY_25). GNM 실측 관절 이름만 쓰고 없는
  키포인트(귀·작은발가락·뒤꿈치)는 `None`. 무기 선은 섞지 않고 `render_blade_line_png`로 분리한다.
- **Silhouette**: `render_silhouette_png` — 흰 실루엣/검정 배경 이진 마스크(메시 삼각형 또는 관절 캡슐 폴백,
  `entities=`로 멀티캐릭터 합집합).
- **공유 Z-버퍼**: `rasterize_scene`가 장면 전체를 하나의 Z-버퍼로 래스터화해 `depth_m`(m, 배경=inf)·
  `normal_rgb`(카메라 공간 법선)·`entity_id`(0=배경, 1..=엔티티)를 낸다.
  - `render_depth_png` — ControlNet Depth(근거리=흰색, 원거리=검정, 배경=0; 8/16-bit).
  - `render_normal_png` — 카메라 공간 법선 RGB(`(n+1)*127.5`; +X=화면 오른쪽 R, +Y=위 G, +Z=카메라 쪽 B, 양면).
  - `render_id_mask_png` — 엔티티별 ID 마스크 `L`(앞 엔티티가 뒤 엔티티를 정확히 잘라냄).
- **멀티캐릭터 가림**: `export_openpose_scene_data`·`render_openpose_scene_png` 기본 `mask_occluded=True`,
  `occlusion_margin_m=0.12`(m) — 키포인트 화소의 Z-버퍼 최근접 엔티티가 다른 엔티티이고 그 깊이가
  `keypoint_depth - occlusion_margin_m`보다 가까우면 가린 키포인트를 `None`으로 지운다(앞사람을 뚫고 그려지는
  유령 팔다리 방지). `False`면 엑스레이 디버그(`occluded` 플래그만 기록, `keypoints_raw`·`depths_m`는 항상 보존).
- **칼날 Z-버퍼**: 엔티티의 `"blade": {"start":[x,y,z], "end":[x,y,z], "radius_m":0.02}`(엔티티-로컬 GNM 월드,
  `offset`은 래스터 시 가산) 또는 트랙의 `links.<name>.point.kind == "blade_tip"`(`hand`·`aim`·`length_m`)이 있으면
  손 관절→칼끝 원기둥 캡슐(기본 반지름 0.02m, `blade_radius_m`로 조정)을 같은 Z-버퍼에 래스터화한다
  (`blade_mask`·`blade_pixels`·`blade_entity_ids`). `render_blade_layer_occluded_png`가 앞 엔티티가 가린 칼날
  픽셀을 지운 별도 블레이드 레이어를 낸다. 단일 `track=` 경로는 기존 출력 보존을 위해 블레이드를 자동으로
  넣지 않는다(`entities=[…]` 장면에서만).

## 3D 프리비즈 번들 (previz_bundle.py · `choreo_previz_bundle`, 2026-12-24)

무상태(stateless) MCP 도구 — 커밋된 씬 상태를 읽지도 바꾸지도 않는다. 장면 스펙 JSON 하나와 출력 폴더로
ControlNet 가이드 PNG 세트와 BVH를 쓰고 매니페스트(`choreo-previz-bundle/1`: 경로·`frame_count`·해상도·
`camera_convention`·`occlusion_stats`·`files.bvh[i].rotation_source`·`warnings`·`skipped`)를 돌려준다.

- 스펙: `{"entities": [{"name", "track" | "track_path", "offset": [x,y,z], "blade": {...} | "blade_radius_m"}],
  "frames": [0,15,30] | "all", "lens": "standard35", "camera": {"pos":[x,y,z]}, "width", "height"}`.
- 패스(생략 시 `openpose,depth,normal,bvh`): `openpose` · `depth` · `normal` · `id_mask` · `blade` · `bvh`.
  파일은 `openpose_f0000.png`·`depth_f0000.png`·`normal_f0000.png`·`id_mask_f0000.png`·`blade_layer_f0000.png`·
  `bvh_<entity>.bvh`.
- 선택 의존성(Pillow/NumPy)이 없으면 해당 PNG 패스를 `skipped`에 사유와 함께 적고 계속한다(예외로 죽지 않음).
- MCP 인자: `spec`, `out_dir`, `passes`, `camera_convention`(기본 `physical`), `width`, `height`, `format`(기본 `coco18`),
  `occlusion_margin_m`(기본 0.12).

## 멀티샷 월드 상태 루프 (world_loop.py · `choreo_world_loop_validate`, 2026-12-24)

한 컷에 20명이 아니라 **여러 샷을 트래킹해 시나리오 루프로 결합**하는 순수 stdlib 모듈. 무상태 MCP 도구로,
Shot N 의 end-state 가 Shot N+1 의 start-state 로 자동 바인딩된다(쓰러진 적 down 유지·흉터/파편 유지·예비대가 빈 슬롯 충원·
이동 한계 `CONTINUITY_TELEPORT`). 관절 각 클램프 없음.

- **연출조건은 선택형 프리셋**이다(전역 강제 아님): `duel_1v1`(동시 1/전경 1) · `alley_bottleneck`(폭 3.0m·동시 8명·45° 섹터·전경 3명) ·
  `open_brawl`(벽 없음·8·5) · `unrestricted`(상한/벽 없음 — 판타지·무쌍; 연속성은 검증) + `custom`(필드 직접 지정) · 별칭 `none`=`unrestricted`.
  `ShotStep.preset` 으로 샷마다 바꿀 수 있다.
- **제안 → 선택**: `preset` 미지정이면 상한/벽을 강제하지 않고 `status: "awaiting_selection"` + `proposal`
  (`suggested`, `reason`, `options`: 4개 프리셋 + `recommended`)을 돌려준다. `suggest_directing_preset(enemy_count,
  terrain_width_m, stylized)` 로 먼저 제안만 받을 수도 있다.
- 스펙: `{"preset"?, "protagonist"? | "initial_state"?, "enemies"?, "reserve_enemy_ids"?, "terrain_width_m"?,
  "stylized"?, "shots": [{"shot_id", "duration_s", "events", "preset"?, "chokepoint"?, "playback_speed_x"?, "generation_mode"?, "intentional_slowmo"?, "intentional_fast_forward"?, "speed_ramp_effect"?, "intentional_speed_contrast"?, "appearance_prop_flow"?}]}`. 이벤트: `move`·`hit`·`defeat`·
  `enter`·`mark`·`plant`·`payoff`·`stillness`·`ending_hook`·`phase_shift`·`escalation`·`aftermath`·`revive`.
- 검증 코드: `SECTOR_CAP_EXCEEDED` · `FRONT_ACTIVE_CAP_EXCEEDED` · `CHOKEPOINT_OUT_OF_BOUNDS` ·
  `CONTINUITY_TELEPORT` · `DEAD_ENTITY_ACTED` (+ `ESCALATION_REGRESSION`, `PHASE_SHIFT_WITHOUT_STEP` 등).
- 내보내기: `WorldLoop.to_story_contract_beats()` → `story-integrity.check_beat_contract(beats)` 호환 비트
  (카메라·hex·dB·Hz 없음), `to_clip_gate_cards()` → `prev_end_state`/`start_state`/`active_enemy_count`/`ending_hook`/`scars_carried`
  + #0 메타데이터 `entity_lock`(잠근 월드: `locked_entities`·`prev_shot_id`·`anchor`) · `generation_mode`(기본 `i2v_chained`) ·
  `playback_speed_x`(기본 `1.25`, #0.5 하한 `1.0×`·권장 `1.0–1.35×`) · `intentional_slowmo` · `intentional_fast_forward` · `speed_ramp_effect` · `intentional_speed_contrast` · 선택 `appearance_prop_flow`.
  `film-pipeline-mcp` `clip_gate_check`의 `entity_lock_missing`/`action_speed_too_slow`/`global_fast_forward_excessive`/`speed_jump_cliff`가 이 필드를 읽는다.
- MCP 인자: `spec`(JSON 문자열), `preset`(빈 문자열 = 미선택 → 제안).

## BVH 출력 (previz_3d.py, 2026-12-24)

`gnm-pose-track/1` → 순수 stdlib BVH 텍스트(`HIERARCHY` + `MOTION`, Blender·Unity·Cascadeur용, 단위 cm·기본 `scale=100`).
채널 순서 `Zrotation Xrotation Yrotation`(ZXY), 관절 회전은 `gnm_bridge` 회전 채널을 그대로 옮긴다.

- **회전 소스 두 가지**: 트랙에 `local_rotations_xyzw`(또는 `world_rotations_xyzw`만 있어도 부모 체인으로 로컬 계산)가
  있으면 실제 로컬 회전을 BVH 오일러로 직접 변환(`rotation_source = "native_local_rotations"`).
  채널이 없는 예전 트랙은 `world_joints` 위치에서 최단호(swing) 복원(`"reconstructed_from_positions"`, 뼈축 트위스트 0).
  형식이 깨진 채널은 ValueError(조용히 폴백하지 않음).
- 공개 함수: `export_bvh(track, *, camera_convention="physical", root_offset=None, scale=100.0, rest_frame=0)`,
  `export_bvh_info(...)`(메타데이터 포함), `track_rotation_source(track)`, `write_bvh(track, out_path, ..., info=dict)`.
- 회전 채널 관례: 단위 쿼터니언 `[x,y,z,w]`, `world_aligned_local`(레스트 포즈에서 `W_j = I`, 클램프 없음).
  `B_j(k) = M · W_j(k) · W_j(rest)^T · M^T`, `L_bvh_j = B_root | B_p^T B_j`; `M`은 GNM→choreo 점 변환
  (`physical` = diag(1,1,−1), `legacy` = diag(−1,1,−1)). 반사여도 `det(M R M^T)=+1`.

## 좌표·카메라 규약: `legacy` vs `physical` (2026-12-24)

같은 DSL·카메라라도 어느 경로로 내보내느냐에 따라 **화면 좌우가 반대**가 된다.

| 경로 | 기본 `camera_convention` | 화면 좌우 | 비고 |
|---|---|---|---|
| `engine.project`·`engine.build_frames`·`engine.export`·`pose_sheet.project_track` | `legacy` | +x = 화면 오른쪽(좌우 반전 거울상) | 기존 동작·기존 테스트 호환 |
| `controlnet_export.*` | `physical` | 좌우 비반전(GNM +x=인물 왼쪽 유지 → 카메라를 마주 본 인물의 왼손이 화면 오른쪽) | 물리 핀홀 카메라 |
| `previz_bundle.build_previz_bundle` · MCP `choreo_previz_bundle` | `physical` | 위와 같음 | 인자로 `legacy` 지정 가능 |
| `previz_3d.export_bvh` | `physical` | 위와 같음(BVH 좌표 `M`) | `pose_sheet.project_track` 기본은 `legacy` |

- 정확한 관계: GNM 월드 점을 `legacy`는 `(-x, y, -z)`, `physical`은 `(+x, y, -z)`로 choreo 월드에 옮긴 뒤
  `engine.project()`(+x=화면 오른쪽)로 투영한다 — 같은 GNM 점의 화면 `px`가 `px_physical + px_legacy = 1920`으로
  좌우 반전된다(세로·깊이 동일). 예: 월드 `A at(-0.95)`(x=-0.95)는 `engine.export`(legacy)에서 화면 왼쪽,
  `physical` 경로에서는 좌우가 뒤집혀 화면 오른쪽에 온다.
- 새 3D/ControlNet 작업은 `physical` 고정을 권장한다. `engine.export`/`project`를 통일하려면 `camera_convention`
  인자 추가가 필요하지만 동작 변경이라 별도 결정 사안이다(이번 패치는 문서만).
- 카메라는 **+z를 본다**(기본 `(0,2,-20)`), `zc<=0.01`은 `behind_camera`.

## 표면 데칼·파편 시뮬 (surface_decals.py · debris_sim.py, 2026-12-25) — dream-engine MIT 포트

`LSP-Game-Studio/dream-engine` 의 MIT 라이선스 `packages/engine/src/decals.ts` · `debris.ts`
(commit `1b0c57417eb32482b5a5315c96ce360ece503f1e`)를 choreo 용도로 이식한 **순수 표준 라이브러리**
(의존성 0) CPU 모듈 2개. 두 모듈 헤더에 원본 MIT 고지 전문을 포함한다.

- **surface_decals.py** — 3D 박스 투영 표면 데칼. 정규직교 기저 `(normal, direction)`, `depth`
  **0.25–1.2m 클램프**, `grow=0.45` · `fade_s=2.0` · `hard=0.8` · `bump=0.35` · `wet`/`dry_to=0.25`,
  `cap=1024` 링 버퍼(용량 15/16에서 오래된 것 미리 페이드), `persistent=True`(cumulative_damage 흉터는
  버퍼 밖). **물리 표면 바인딩 필수**: `host_id` + `surface_type`(`floor|wall|shutter|prop|slope`)이 없거나
  등록한 `Surface` 평면/법선/경계에서 벗어나면 `UnboundDecalError`(또는 `allow_unbound=True`면 `unbound`
  플래그만 남기고 build 제외) — 떠 있는 데칼 금지. `exclude_characters=True`(기본)는 캐릭터 표면을 거부하고
  화면 투영에서 캐릭터 스크린 영역과 겹치는 데칼을 `character_excluded` 로 표시한다.
  `project_decal_world_to_screen(decal, lens_spec=, camera=, camera_convention="physical")` 가
  choreo physical 카메라 규약(카메라 선택 키 `yaw_deg`/`pitch_deg` 팬·틸트)으로 3D 락된 UV 사각형 코너
  4점((0,0),(1,0),(1,1),(0,1))을 px 로 투영한다. `build()` 는 원본 GPU 인스턴스 28-float 레이아웃.
- **debris_sim.py** — 결정적 고정스텝 탄도 파편(`speed 3–7 m/s` · `spin 14` · `gravity 18` · `bounce 0.32` ·
  `friction 0.62` · `sink 1.5s`, 시드 내장 LCG — 전역 `random` 무사용). 평면 표면목록(`alley_surfaces()` =
  `alley_bottleneck` 바닥 `y=0` + 셔터 벽 `z=wall_z` + 좌우 벽, 경사 `slope` 포함)에 정확한 충돌점·법선을
  계산하고, `on_land(position, speed, normal, surface)` 콜백과 함께 **그 착지 좌표에만** 표면 바인딩
  `SurfaceDecal` 을 자동 발행한다(`DebrisSystem(surfaces=..., decal_system=DecalSystem(...))`).
- **world_loop.py 연동(선택, 기존 동작 비파괴)** — `WorldState.decals`(기본 `[]`, JSON 안전)가 샷 end-state
  → 다음 샷 start-state 로 이어진다. `WorldLoop.attach_decal_system(system)` / `set_decal_state()` /
  `decal_state()` / `sync_decal_system()` / `restore_decal_system()`; `clip_gate_cards` 에 `decals_carried`.
- 테스트: `python3 test_surface_decals.py` (51건, `python3 -S` 순수 stdlib 경로 포함).
- MIT 출처: `LSP-Game-Studio/dream-engine` — `packages/engine/src/decals.ts` (blob `c457758f…`),
  `packages/engine/src/debris.ts` (blob `447b2c9e…`), LICENSE MIT (Copyright (c) 2026 LSP Game Studio,
  blob `a13b47a9…`).

## 변형·충격 접지 가이드 (deformation_guide.py, 2026-12-25)

사용자 지시 `"[#73776] 변형정도에대한 가이드, 운동중첩(충격 접지)지점변형에 대한 가이드라인도 필요함."` — 순수 표준
라이브러리 **가이드 계산 모듈**(MCP 도구 아님). #0 WORLD_LOCK 의 설계된 외형 변화(`cumulative_damage`)와
`surface_decals` 영구 데칼을 같은 규칙으로 잇는다.

- **재질별 변형 정도 `MATERIAL_PROFILES`** — **소성(영구 잔류, `cumulative_damage` 영구 데칼/흉터 발행)**:
  `metal_shutter`(함몰·칼자국) · `concrete`(균열·파편) · `wood`(쪼개짐). **탄성(2~6프레임 내 복원)**:
  `skin_muscle`(피부·근육) · `shoe_sole`(신발 밑창) · `cloth_garment`(천·옷자락).
- **장르 과장 상한 `DEFORMATION_GENRE_CAPS`**(비율) — `realistic`(압축 ≤ 6%·실물 비례 최소) ·
  `stylized`(≤ 15%·중간) · `cel`(≤ 35%·부피 보존 스쿼시&스트레치 허용). 축: `max_compression` ·
  `max_bulge_ratio` · `max_wave_ratio`.
- **운동 중첩·충격 접지 지점 변형 `compute_impact_overlap(material, normal=, impact_speed=, contact_point=,
  deformation_scale=, genre=, frames=)`** — 접촉점 중심 **1~3프레임**(기본 3), 관통·즉시 강체 튕김 금지:
  ① `local_compression` — 접촉점만 `-normal` 로 국소 압축 ② `tangential_bulge` — 접선 부피 보존 팽창
  (`b = 1/sqrt(1-c) - 1`, `(1+b)^2(1-c)=1`) ③ `follow_through` — 후폭풍 파동 + 소성이면 잔류 함몰
  (`residual_compression_m = 0.6 × peak`) · `emits_persistent_scar`. 탄성은 `recovery_frame`(2~6, 변형량 비례)에 복원.
  `frames=2` 는 ②③을 한 프레임에 합치고 `frames=1` 은 ①만 쓴다. `deformation_scale=0`/`impact_speed=0` 은 변형 0.
- **데칼 연결 `suggest_decal(result, host_id)`** — 소성 흉터만 `surface_decals.DecalSystem.add()` 옵션 dict
  (`persistent=True` · `host_id`+`surface_type` 물리 바인딩 · `pattern` ∈ `DECAL_PATTERNS`). 탄성은 `None`.
  `guide_table()` 은 재질·장르 상한·단계 표 전체(JSON 안전).
- 테스트: `python3 test_deformation_guide.py` (38건, `python3 -S` 순수 stdlib 경로 포함).
