# 운동 사슬·프리비즈→키프레임 역추출 루프 명세 (2026-12-21)

출처: 사용자 공유·승인 워크플로(2026-12-21, "코드·포즈시트·3D 리그 검술 루프" +
"Astra 7단계 프리비즈 루프"). 우리 파이프라인(Flow/I2V)에 바로 당길 수 있는
규칙만 추려 두 레포에 나눠 반영했다.

- `swordskill` `motion-chain/SKILL.md` — 생성 전 포즈 시트 실루엣·그립 잠금,
  칼집 클리어런스, 프레임 검수 체크포인트(유파 공통 어휘).
- `choreo` `motion_chain.py` — 동작 분해·운동 사슬 타이밍 린트/컴파일과
  프리비즈→키프레임 역추출 루프 린트/컴파일.

## 원문에서 가져온 것

1. **골반 구동 운동 사슬**: "Drive the slash from the pelvis, not the wrist.
   Retiming the rotation chain so peak velocity travels pelvis → shoulders →
   arm → blade tip made the motion much cleaner."
2. **생성 전 포즈 시트 잠금**: "Lock the silhouette and grip rules on the
   sheets … shoulder, arm, and blade tip form one clean line, and lock strict
   grip rules (thumb side, edge direction, left hand on the scabbard)."
3. **구조 수정·프레임 스크럽**: "collapsed elbow on the impact pose", "catch
   hidden glitches that disappear at normal speed (for example, the elbow
   snapping back in a 0.017-second window) and make sure the blade clears the
   scabbard cleanly before the slash."
4. **프리비즈→키프레임 역추출 루프**: 러프 프리비즈(또는 1차 생성 클립)에서
   역동적인 중간 포즈를 뽑아 키프레임 이미지(예: 8장)로 교정하고, 그
   키프레임을 레퍼런스로 재투입해 모션을 재생성·스무딩한다.
   표준 7단계: decompose → rough_motion → previz → keyframe_extract →
   regenerate → timestamp_fix → apply. 원샷 생성으로 끝내지 않는다.
5. **타임스탬프 핀포인트 수정**: "타임라인을 스크럽하면서 수정할 정확한
   초를 알려줍니다" — 문제가 되는 정확한 초 구간만 지정해 수정한다.

## choreo `motion_chain.py`

### 1. `validate_motion_chain(decl)` / `compile_motion_chain(decl)`

```json
{"actions": [{"name": "diagonal slash",
              "t_start": 0.0, "t_end": 0.45,
              "decompose": ["foot", "pelvis", "arm"],
              "chain": {"pelvis": 0.10, "shoulders": 0.18,
                        "arm": 0.26, "blade_tip": 0.34}}]}
```

- `decompose`: 복잡한 액션을 기본 요소(발/골반/팔 위치)로 분해. 말단(손·손목·
  칼·무기)만 나열하면 `motion_decompose_distal_only` 오류. 기본 요소에
  중심(골반/코어)이 없으면 `motion_decompose_center_missing` 경고.
- `chain`: 링크별 정점(피크) 시각. `pelvis < shoulders < arm < blade_tip` 순으로
  엄격히 증가하지 않으면 `motion_chain_wrist_driven` 오류(팔·칼끝 선행 =
  손목 구동). 4링크 누락은 `motion_chain_incomplete`, 구간 밖은
  `motion_chain_bounds` 경고. 한국어 키(골반·어깨·팔·칼끝)와
  `[{part, t}]` 리스트도 받는다.
- 컴파일: `동작 분해: 발 → 골반 → 팔 — …` + `베기는 손목이 아니라 골반에서
  시작됨 — 회전의 힘 정점이 골반 → 어깨 → 팔 → 칼끝 순서로 차례로 전달됨`
  조각. 정점 시각은 액션 구간의 25% 밴드(0–25% / 25–50% / 50–75% / 75–100%)로
  `quantized` 손실 기록. 구간(t_start/t_end)이 없으면 순서 문장만 내고
  `partial`. 순서가 어긋나거나 누락이면 조각을 내지 않고 `dropped`.

### 2. `validate_keyframe_loop(decl)` / `compile_keyframe_loop(decl)`

```json
{"source": "previz",
 "steps": ["decompose", "rough_motion", "previz", "keyframe_extract",
           "regenerate", "timestamp_fix", "apply"],
 "clip_duration_s": 8.0,
 "keyframes": [{"t": 0.4, "pose": "low lunge, blade trailing"}, "… 8장"],
 "fix_windows": [{"t_start": 3.2, "t_end": 3.6,
                  "instruction": "다리를 더 쭉 펴고 더 빠르게 달려"}]}
```

- `source`: `previz` 계열 또는 `first_clip`(1차 생성 클립). 원샷(text→video)
  값은 `keyframe_loop_oneshot` 오류.
- `steps`: 표준 7단계 순서. `keyframe_extract`·`regenerate` 누락은 오류,
  순서 이탈은 `keyframe_loop_step_order`, 추출 앞에 프리비즈/러프 모션 단계가
  없으면 `keyframe_loop_source_missing`.
- `keyframes`: `[{t, pose}]` 리스트 또는 정수 개수. 2장 미만은 오류, 권장
  4~12장(워크플로 예: 8장) 밖은 경고. `t`는 엄격 증가, 클립 밖이면 오류.
- `fix_windows`: 타임스탬프 핀포인트 수정. `t_start < t_end` 숫자·지시문 필수.
  폭 1.0초 초과는 `keyframe_loop_fix_window_wide` 경고("정확한 초 구간만"),
  구간 겹침은 경고, 클립 밖은 오류.
- 컴파일: `러프한 프리비즈에서 역동적인 중간 포즈 키프레임 이미지 8장을 뽑아
  레퍼런스로 다시 투입하고 …` + `루프 순서: …` + 키프레임별
  `[0.40–0.45초 구간] 역동적인 중간 포즈: …`(0.05초 밴드 quantized) +
  `[3.20–3.60초 구간만 수정] … — 이 구간 밖의 동작과 타이밍은 그대로 유지함`
  (초 단위는 원문 그대로 문장에 넣고 `partial` 기록).

### 배선·한계

- `compile_prompt` 최상위 `motion_chain` / `keyframe_loop` 키를 받아
  `prompt_compile`의 조각·손실에 합치고 `motion_chain_compile` /
  `keyframe_loop_compile`에 남긴다. 선언이 객체가 아니면 `dropped`.
- 선언·린트·컴파일 층일 뿐 모델 준수를 보장하지 않는다. 칼집 클리어런스와
  1프레임 스냅백(0.017초)은 생성 후 사람 프레임 검수 항목이다.
- 임계값(권장 키프레임 4~12장, 수정 구간 1.0초, 밴드 경계)은 가정값이며 실측
  보정 전 확정값이 아니다.
