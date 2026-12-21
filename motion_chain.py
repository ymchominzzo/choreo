#!/usr/bin/env python3
"""motion_chain — 운동 사슬·동작 분해·프리비즈→키프레임 역추출 루프 (2026-12-21).

사용자 승인 검술·모션 파이프라인 규칙(2026-12-21)을 선언 어휘·린트·컴파일로
옮긴 층이다. 생성기 밖의 선언·검사 층이며, 모델이 지시를 따르는지 보장하지
않는다. 어휘 가이드는 swordskill `motion-chain/SKILL.md`(그립·실루엣·칼집
클리어런스 잠금 포함).

두 가지 진입점:

1. ``validate_motion_chain(decl)`` — 동작 분해 & 운동 사슬(kinematic chain)
   린트(verdict/1). 선언::

       {"actions": [{"name": "diagonal slash",
                     "t_start": 0.0, "t_end": 0.45,
                     "decompose": ["foot", "pelvis", "arm"],
                     "chain": {"pelvis": 0.10, "shoulders": 0.18,
                               "arm": 0.26, "blade_tip": 0.34}}]}

   (action 객체 하나만 줘도 된다 — ``{"decompose": …, "chain": …}``.)
   ``chain`` 은 {링크: 정점 시각(초)} 딕셔너리 또는
   ``[{"part": "pelvis", "t": 0.10}, …]`` 리스트. 한국어 키(골반·어깨·팔·칼끝)도
   받는다.

   Rules (severity error unless noted):
   - ``motion_chain_missing``           (warning) chain(정점 시각) 미선언.
   - ``motion_chain_format``            chain 형식 오류·비숫자 시각.
   - ``motion_chain_unknown_link``      (warning) 모르는 링크 이름.
   - ``motion_chain_incomplete``        pelvis/shoulders/arm/blade_tip 4링크 누락.
   - ``motion_chain_wrist_driven``      정점 시각이 pelvis < shoulders < arm <
                                        blade_tip 순으로 엄격히 증가하지 않음
                                        (팔·칼끝 선행 = 손목 구동).
   - ``motion_chain_order``             (통과 기록) 정점 순서가 맞음.
   - ``motion_chain_bounds``            (warning) t_start..t_end 밖의 정점 시각.
   - ``motion_decompose_missing``       (warning) decompose 미선언/빈 목록.
   - ``motion_decompose_format``        decompose 가 문자열 리스트가 아님.
   - ``motion_decompose_distal_only``   분해가 말단(손·손목·칼·무기)만이고 기본
                                        요소(발/골반/팔)가 없음 — 중심에서 말단으로
                                        가는 사슬이 성립하지 않음.
   - ``motion_decompose_center_missing``(warning) 기본 요소에 중심(골반/코어)이 없음.
   - ``motion_decompose_unknown``       (warning) 모르는 분해 요소.

2. ``validate_keyframe_loop(decl)`` — 프리비즈 → 키프레임 역추출 루프 린트
   (verdict/1). 선언::

       {"source": "previz",
        "steps": ["decompose", "rough_motion", "previz", "keyframe_extract",
                  "regenerate", "timestamp_fix", "apply"],
        "clip_duration_s": 8.0,
        "keyframes": [{"t": 0.4, "pose": "…"}, …],   # 또는 정수 개수(예: 8)
        "fix_windows": [{"t_start": 3.2, "t_end": 3.6,
                         "instruction": "다리를 더 쭉 펴고 더 빠르게 달려"}]}

   표준 7단계: decompose → rough_motion → previz → keyframe_extract →
   regenerate → timestamp_fix → apply.

   Rules:
   - ``keyframe_loop_format``               선언이 객체가 아님.
   - ``keyframe_loop_oneshot``              source 가 원샷(text→video) 시작 —
                                            러프 프리비즈/1차 클립에서 시작할 것.
   - ``keyframe_loop_source_unknown``       (warning) 모르는 source 값.
   - ``keyframe_loop_steps_missing``        (warning) steps 미선언.
   - ``keyframe_loop_steps_format``         steps 형식 오류.
   - ``keyframe_loop_step_unknown``         (warning) 모르는 단계 이름.
   - ``keyframe_loop_step_missing``         핵심 단계(keyframe_extract·regenerate) 누락.
   - ``keyframe_loop_step_order``           단계가 표준 순서와 어긋남.
   - ``keyframe_loop_source_missing``       keyframe_extract 앞에 previz/rough_motion
                                            (러프 결과) 단계가 없음.
   - ``keyframe_loop_timestamp_step_missing``(warning) fix_windows 가 있는데 steps 에
                                            timestamp_fix 단계가 없음.
   - ``keyframe_loop_fix_missing``          (warning) timestamp_fix 단계는 있는데
                                            fix_windows 가 없음.
   - ``keyframe_loop_keyframes_missing``    (warning) keyframes 미선언.
   - ``keyframe_loop_keyframe_format``      keyframes 형식 오류.
   - ``keyframe_loop_keyframe_count``       키프레임 수: 2 미만 error, 권장 4~12 밖
                                            warning (워크플로 예: 8장).
   - ``keyframe_loop_keyframe_time``        키프레임 t 가 숫자 아님·엄격 증가 아님.
   - ``keyframe_loop_keyframe_bounds``      키프레임 t 가 0..clip_duration_s 밖.
   - ``keyframe_loop_duration_format``      (warning) clip_duration_s 가 양수 아님.
   - ``keyframe_loop_fix_window_format``    fix_window t_start/t_end 형식·역전.
   - ``keyframe_loop_fix_window_bounds``    fix_window 가 클립 밖.
   - ``keyframe_loop_fix_window_wide``      (warning) 폭 > 1.0초 — 정확한 초 구간만
                                            지정할 것.
   - ``keyframe_loop_fix_instruction_missing`` fix_window 에 지시문 없음.
   - ``keyframe_loop_fix_window_overlap``   (warning) 수정 구간 겹침.

``compile_motion_chain(decl)`` / ``compile_keyframe_loop(decl)`` 은 시각 문장
조각을 만들고, 번역에서 버려지거나 구간으로 뭉개진 것은 ``unsupported`` 에
``quantized``/``partial``/``dropped`` 로 남긴다.

3. ``link_peaks(track)`` — ``gnm-pose-track/1``(선택 모듈 gnm_bridge 가 만든 FK
   트랙, stdlib 만으로 읽는다)에서 ``chain`` 에 그대로 넣을 정점 시각을 뽑는다.
   신호는 **자기 채널 로컬 각속도**(``local_angular_speeds``)다. 월드 위치
   속도는 루트(hips)가 항상 0이고 자식 관절에 부모 기여가 섞여 순서를 어긋낸다.
   선언::

       track = gnm_bridge.fk_track(skeleton, rotations, fps=60.0)
       decl = {"actions": [{"name": "diagonal slash", "t_start": 0.0,
                            "t_end": 0.5, "decompose": ["foot", "pelvis", "arm"],
                            "chain": link_peaks(track)}]}
       validate_motion_chain(decl)   # pelvis < shoulders < arm < blade_tip
"""

from __future__ import annotations

import copy
import math
import re

__all__ = [
    "validate_motion_chain", "compile_motion_chain", "link_peaks",
    "validate_keyframe_loop", "compile_keyframe_loop",
    "CHAIN_LINKS", "CHAIN_ALIASES", "DECOMPOSE_BASE", "DECOMPOSE_DISTAL",
    "LOOP_STEPS", "LOOP_STEP_ALIASES", "LOOP_SOURCES", "ONESHOT_SOURCES",
    "KEYFRAME_COUNT_RECOMMENDED", "KEYFRAME_COUNT_HARD_MIN",
    "FIX_WINDOW_WIDE_S", "MOTION_CHAIN_RULES", "KEYFRAME_LOOP_RULES",
]

# ------------------------------------------------------------------ vocab

# Peak velocity travels pelvis -> shoulders -> arm -> blade tip.  Driving the
# slash from the pelvis (not the wrist) is rule 5 of the approved workflow.
CHAIN_LINKS = ("pelvis", "shoulders", "arm", "blade_tip")

CHAIN_ALIASES = {
    "pelvis": "pelvis", "hip": "pelvis", "hips": "pelvis", "골반": "pelvis",
    "shoulders": "shoulders", "shoulder": "shoulders", "어깨": "shoulders",
    "arm": "arm", "arms": "arm", "팔": "arm",
    "blade_tip": "blade_tip", "blade": "blade_tip", "tip": "blade_tip",
    "blade_tip_position": "blade_tip", "칼끝": "blade_tip",
    "검끝": "blade_tip", "칼_끝": "blade_tip",
}

# Base elements a complex action is decomposed into (foot / pelvis / arm
# positions — step 1 of the workflow).  Hand / wrist / blade are the distal
# end: naming only those is a wrist-driven decomposition, not a chain.
DECOMPOSE_BASE = {
    "foot": "foot", "feet": "foot", "step": "foot", "stance": "foot",
    "발": "foot", "발_위치": "foot",
    "pelvis": "pelvis", "core": "pelvis", "hip": "pelvis", "hips": "pelvis",
    "center": "pelvis", "centre": "pelvis", "root": "pelvis",
    "골반": "pelvis", "코어": "pelvis", "골반_위치": "pelvis",
    "shoulders": "shoulders", "shoulder": "shoulders", "어깨": "shoulders",
    "arm": "arm", "arms": "arm", "팔": "arm", "팔_위치": "arm",
}
DECOMPOSE_DISTAL = {
    "hand": "hand", "hands": "hand", "grip": "hand", "wrist": "wrist",
    "wrist_snap": "wrist", "finger": "finger", "fingers": "finger",
    "blade": "blade", "sword": "blade", "weapon": "blade",
    "blade_tip": "blade", "tip": "blade",
    "손": "hand", "손목": "wrist", "손가락": "finger",
    "칼": "blade", "검": "blade", "무기": "blade",
    "칼끝": "blade", "검끝": "blade", "칼_끝": "blade",
}

_BASE_ORDER = ("foot", "pelvis", "shoulders", "arm")
_BASE_KO = {"foot": "발", "pelvis": "골반", "shoulders": "어깨", "arm": "팔"}
_CHAIN_ACTION_KEYS = {"name", "action", "label", "t_start", "t_end",
                      "decompose", "chain", "note"}

# Previz -> keyframe reverse-extraction loop (7 steps, approved workflow).
LOOP_STEPS = ("decompose", "rough_motion", "previz", "keyframe_extract",
              "regenerate", "timestamp_fix", "apply")
LOOP_STEP_ALIASES = {
    "decompose": "decompose", "decomposition": "decompose",
    "분해": "decompose",
    "rough": "rough_motion", "rough_motion": "rough_motion",
    "rough_animation": "rough_motion", "rough_clip_motion": "rough_motion",
    "러프": "rough_motion", "러프_모션": "rough_motion",
    "previz": "previz", "previs": "previz", "preview": "previz",
    "previz_pass": "previz", "first_clip": "previz",
    "first_generation_clip": "previz", "rough_clip": "previz",
    "프리비즈": "previz", "러프_프리비즈": "previz",
    "1차_클립": "previz", "1차_생성_클립": "previz",
    "keyframe": "keyframe_extract", "keyframes": "keyframe_extract",
    "keyframe_extract": "keyframe_extract",
    "keyframe_correction": "keyframe_extract",
    "keyframe_fix": "keyframe_extract",
    "키프레임": "keyframe_extract", "키프레임_추출": "keyframe_extract",
    "키프레임_수정": "keyframe_extract",
    "regenerate": "regenerate", "regeneration": "regenerate",
    "regenerate_smooth": "regenerate", "regenerate_and_smooth": "regenerate",
    "resmooth": "regenerate",
    "재생성": "regenerate", "재생성_스무딩": "regenerate",
    "timestamp": "timestamp_fix", "timestamp_fix": "timestamp_fix",
    "timestamp_instruction": "timestamp_fix",
    "timestamp_edit": "timestamp_fix", "timestamp_pinpoint": "timestamp_fix",
    "타임스탬프": "timestamp_fix", "타임스탬프_지시": "timestamp_fix",
    "타임스탬프_수정": "timestamp_fix",
    "apply": "apply", "export": "apply", "적용": "apply",
}
CORE_LOOP_STEPS = ("keyframe_extract", "regenerate")
STEP_KO = {
    "decompose": "동작 분해", "rough_motion": "러프 모션",
    "previz": "프리비즈", "keyframe_extract": "키프레임 추출·교정",
    "regenerate": "재생성·스무딩", "timestamp_fix": "타임스탬프 수정",
    "apply": "적용",
}

# The loop starts from a rough previz (or a first generated clip), never
# from a one-shot text-to-video prompt.
LOOP_SOURCES = {
    "previz", "previz_skeleton", "previz_pass", "rough_previz",
    "first_clip", "first_generation_clip", "rough_clip", "rough_motion",
    "프리비즈", "러프_프리비즈", "1차_클립", "1차_생성_클립",
}
ONESHOT_SOURCES = {
    "one_shot", "oneshot", "one_shot_prompt", "text_only", "direct",
    "single_prompt", "text_to_video", "t2v", "원샷", "원샷_생성",
    "한번에", "한번에_생성",
}
KEYFRAME_COUNT_RECOMMENDED = (4, 12)  # the workflow uses ~8 keyframe images
KEYFRAME_COUNT_HARD_MIN = 2           # fewer than 2 cannot be interpolated
FIX_WINDOW_WIDE_S = 1.0               # wider than this is not a pinpoint second
_KEY_TIME_STEP = 0.05                 # band used when a keyframe time is quantized

_LOOP_KEYS = {"source", "steps", "clip_duration_s", "keyframes",
              "fix_windows", "smoothing", "note"}
_SMOOTHING_WORDS = {"motion_bricks", "motionbricks", "interpolate",
                    "interpolation", "보간", "모션_브릭스"}

MOTION_CHAIN_RULES = (
    "motion_chain_format", "motion_chain_missing", "motion_chain_unknown_link",
    "motion_chain_incomplete", "motion_chain_wrist_driven",
    "motion_chain_order", "motion_chain_bounds",
    "motion_decompose_missing", "motion_decompose_format",
    "motion_decompose_distal_only", "motion_decompose_center_missing",
    "motion_decompose_unknown",
)
KEYFRAME_LOOP_RULES = (
    "keyframe_loop_format", "keyframe_loop_oneshot",
    "keyframe_loop_source_unknown", "keyframe_loop_steps_missing",
    "keyframe_loop_steps_format", "keyframe_loop_step_unknown",
    "keyframe_loop_step_missing", "keyframe_loop_step_order",
    "keyframe_loop_source_missing", "keyframe_loop_timestamp_step_missing",
    "keyframe_loop_fix_missing", "keyframe_loop_keyframes_missing",
    "keyframe_loop_keyframe_format", "keyframe_loop_keyframe_count",
    "keyframe_loop_keyframe_time", "keyframe_loop_keyframe_bounds",
    "keyframe_loop_duration_format", "keyframe_loop_fix_window_format",
    "keyframe_loop_fix_window_bounds", "keyframe_loop_fix_window_wide",
    "keyframe_loop_fix_window", "keyframe_loop_fix_instruction_missing",
    "keyframe_loop_fix_window_overlap",
)


# ------------------------------------------------------------------ helpers

def _is_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _jsonable(value):
    return copy.deepcopy(value)


def _norm(value):
    return re.sub(r"[\s\-]+", "_", str(value).strip().lower())


def _verdict(checks, extra=None, tool="motion_chain"):
    errors = [c for c in checks if not c["ok"] and c["severity"] == "error"]
    warnings = [c for c in checks if not c["ok"] and c["severity"] == "warning"]
    out = {"schema": "verdict/1", "tool": tool, "passed": not errors,
           "lint": checks, "errors": errors, "warnings": warnings}
    if extra:
        out.update(extra)
    return out


def _time_band(value, step=_KEY_TIME_STEP):
    """Quantize a time (s) to a [lo, hi) band of ``step`` seconds."""
    lo = math.floor((float(value) + 1e-9) / step) * step
    return round(lo, 6), round(lo + step, 6)


def _window_band(value, t0, t1):
    """Fraction band of a peak inside the action window (as prompt wording)."""
    span = float(t1) - float(t0)
    if span <= 0:
        return "—"
    frac = (float(value) - float(t0)) / span
    if frac < 0.25:
        return "0–25%"
    if frac < 0.50:
        return "25–50%"
    if frac < 0.75:
        return "50–75%"
    return "75–100%"


def _action_items(decl):
    """(items, format_error): items = [(src, action_dict), ...]."""
    if "actions" in decl:
        acts = decl.get("actions")
        if not isinstance(acts, list) or not acts:
            return [], "'actions' must be a non-empty list of action objects"
        out, bad = [], []
        for i, a in enumerate(acts):
            if isinstance(a, dict):
                out.append((f"actions[{i}]", a))
            else:
                bad.append(i)
        if bad:
            return out, f"actions{bad} must be objects"
        return out, None
    return [("action", decl)], None


def _chain_peaks(chain):
    """Parse a chain declaration into (peaks, unknown_links, problem).

    peaks: {canonical_link: peak_time_s} (None when chain was not declared).
    problem: None | "missing" | "format: …".
    """
    if chain is None:
        return None, [], "missing"
    peaks, unknown = {}, []
    if isinstance(chain, dict):
        for k, v in chain.items():
            link = CHAIN_ALIASES.get(_norm(k))
            if link is None:
                unknown.append(k)
                continue
            if not _is_number(v):
                return None, unknown, f"format: '{k}' peak time must be a number (got {v!r})"
            peaks[link] = float(v)
        return peaks, unknown, None
    if isinstance(chain, list):
        for i, item in enumerate(chain):
            if not isinstance(item, dict):
                return None, unknown, f"format: chain[{i}] must be an object {{part, t}}"
            part = None
            for key in ("part", "link", "joint", "name"):
                if key in item:
                    part = item[key]
                    break
            link = CHAIN_ALIASES.get(_norm(part)) if part is not None else None
            if link is None:
                unknown.append(part if part is not None else f"chain[{i}]")
                continue
            t = None
            for key in ("t", "peak_s", "time", "peak"):
                if key in item:
                    t = item[key]
                    break
            if not _is_number(t):
                return None, unknown, f"format: chain[{i}] ('{part}') peak time must be a number (got {t!r})"
            peaks[link] = float(t)
        return peaks, unknown, None
    return None, unknown, "format: chain must be an object {link: peak_s} or a [{part, t}] list"


# --------------------------------------------------- validate: motion chain

def _check_action(src, action, add):
    # ---- decomposition (foot / pelvis / arm positions)
    decompose = action.get("decompose")
    if decompose is None:
        add("motion_decompose_missing", False, "warning",
            f"{src}: decompose not declared — break the action into base "
            "elements (foot / pelvis / arm) so energy travels from the center "
            "to the tip")
    elif not isinstance(decompose, list) or not any(
            isinstance(x, str) and x.strip() for x in decompose):
        add("motion_decompose_format", False, "error",
            f"{src}.decompose must be a non-empty list of element names "
            "(foot/pelvis/arm)")
    else:
        base, distal, unknown = set(), set(), []
        for item in decompose:
            if not isinstance(item, str) or not item.strip():
                unknown.append(item)
                continue
            key = _norm(item)
            if key in DECOMPOSE_BASE:
                base.add(DECOMPOSE_BASE[key])
            elif key in DECOMPOSE_DISTAL:
                distal.add(DECOMPOSE_DISTAL[key])
            else:
                unknown.append(item)
        if unknown:
            add("motion_decompose_unknown", False, "warning",
                f"{src}.decompose has elements outside the base vocabulary "
                f"(foot/pelvis/arm): {unknown}")
        if not base:
            if distal:
                add("motion_decompose_distal_only", False, "error",
                    f"{src}.decompose names only distal parts "
                    f"{sorted(distal)}: decompose into base elements first "
                    "(foot/pelvis/arm) — energy must travel from the "
                    "pelvis/core outward, not from the hand/weapon")
            elif not unknown:
                add("motion_decompose_missing", False, "warning",
                    f"{src}.decompose is empty")
        elif "pelvis" not in base:
            add("motion_decompose_center_missing", False, "warning",
                f"{src}.decompose has no center element (pelvis/core): base "
                f"elements {sorted(base)} — add the pelvis so the timing "
                "starts at the center")

    # ---- kinematic chain (peak velocity order)
    chain = action.get("chain")
    peaks, unknown_links, problem = _chain_peaks(chain)
    if problem == "missing":
        add("motion_chain_missing", False, "warning",
            f"{src}.chain not declared — declare peak times for pelvis → "
            "shoulders → arm → blade_tip")
    elif problem:
        add("motion_chain_format", False, "error", f"{src}.{problem}")
    if unknown_links:
        add("motion_chain_unknown_link", False, "warning",
            f"{src}.chain has unknown links {unknown_links} — known: "
            f"{list(CHAIN_LINKS)} (+ Korean 골반/어깨/팔/칼끝)")
    if peaks is None:
        return

    missing = [link for link in CHAIN_LINKS if link not in peaks]
    if missing:
        add("motion_chain_incomplete", False, "error",
            f"{src}.chain missing links {missing}: all of pelvis, shoulders, "
            "arm, blade_tip are required")
    else:
        times = [peaks[link] for link in CHAIN_LINKS]
        if all(a < b for a, b in zip(times, times[1:])):
            add("motion_chain_order", True, "error",
                f"{src}.chain pelvis {times[0]:g} < shoulders {times[1]:g} "
                f"< arm {times[2]:g} < blade_tip {times[3]:g}")
        else:
            actual = sorted(CHAIN_LINKS, key=lambda link: peaks[link])
            add("motion_chain_wrist_driven", False, "error",
                f"{src}.chain peak order is {' → '.join(actual)} — peaks must "
                "rise strictly pelvis < shoulders < arm < blade_tip "
                f"(got pelvis={peaks['pelvis']:g}, shoulders="
                f"{peaks['shoulders']:g}, arm={peaks['arm']:g}, "
                f"blade_tip={peaks['blade_tip']:g}); arm/blade leading is "
                "wrist-driven, not driven from the pelvis")

    t0, t1 = action.get("t_start"), action.get("t_end")
    if _is_number(t0) and _is_number(t1) and t1 > t0:
        out = [link for link in CHAIN_LINKS
               if link in peaks
               and not (float(t0) - 1e-9 <= peaks[link] <= float(t1) + 1e-9)]
        if out:
            add("motion_chain_bounds", False, "warning",
                f"{src}.chain peaks outside the action window {t0}–{t1}s: "
                f"{out}")


def validate_motion_chain(decl):
    """Validate a motion_chain declaration (see module docstring)."""
    checks = []

    def add(rule, ok, severity, detail):
        checks.append({"rule": rule, "ok": bool(ok), "severity": severity,
                       "detail": detail})

    if not isinstance(decl, dict):
        add("motion_chain_format", False, "error",
            "motion_chain declaration must be an object")
        return _verdict(checks, {"action_count": 0}, tool="motion_chain")
    items, fmt_err = _action_items(decl)
    if fmt_err:
        add("motion_chain_format", False, "error", fmt_err)
    if not items and not fmt_err:
        add("motion_chain_format", False, "error",
            "motion_chain has no action object")
    for src, action in items:
        _check_action(src, action, add)
    return _verdict(checks, {"action_count": len(items)}, tool="motion_chain")


# ---------------------------------------------------- compile: motion chain

def compile_motion_chain(decl):
    """Compile a motion_chain declaration into visual-language fragments."""
    if not isinstance(decl, dict):
        raise TypeError("motion_chain declaration must be a dict")
    fragments, unsupported = [], []
    items, _fmt_err = _action_items(decl)
    for src, action in items:
        for k in sorted(set(action) - _CHAIN_ACTION_KEYS, key=str):
            unsupported.append({
                "source": f"{src}.{k}", "value": _jsonable(action[k]),
                "reason": "unknown motion_chain action key; no compile rule",
                "loss": "dropped"})

        # ---- decomposition -> base-element fragment
        decompose = action.get("decompose")
        if isinstance(decompose, list) and decompose:
            base, distal, unknown = set(), set(), []
            for item in decompose:
                if not isinstance(item, str) or not item.strip():
                    unknown.append(item)
                    continue
                key = _norm(item)
                if key in DECOMPOSE_BASE:
                    base.add(DECOMPOSE_BASE[key])
                elif key in DECOMPOSE_DISTAL:
                    distal.add(DECOMPOSE_DISTAL[key])
                else:
                    unknown.append(item)
            for item in unknown:
                unsupported.append({
                    "source": f"{src}.decompose", "value": _jsonable(item),
                    "reason": "element outside the base vocabulary "
                              "(foot/pelvis/arm); not compiled",
                    "loss": "dropped"})
            if base:
                parts = [_BASE_KO[b] for b in _BASE_ORDER if b in base]
                fragments.append(
                    "동작 분해: " + " → ".join(parts) + " — 중심(골반)에서 "
                    "말단(팔·칼끝)으로 에너지가 차례로 전달되도록 요소마다 "
                    "시작 시점을 어긋나게 배치함.")
                if "foot" in base:
                    fragments.append(
                        "발이 먼저 자리를 잡고, 그 위에서 골반이 회전하며, "
                        "팔과 칼끝이 마지막에 따라나감.")
            elif distal:
                unsupported.append({
                    "source": f"{src}.decompose", "value": _jsonable(decompose),
                    "reason": "distal-only decomposition (hand/wrist/blade) "
                              "without a base element; decomposition fragment "
                              "not emitted",
                    "loss": "dropped"})

        # ---- kinematic chain -> ordered-drive fragment
        chain = action.get("chain")
        if chain is None:
            continue
        peaks, unknown_links, problem = _chain_peaks(chain)
        for item in unknown_links:
            unsupported.append({
                "source": f"{src}.chain", "value": _jsonable(item),
                "reason": f"unknown chain link (known: {list(CHAIN_LINKS)})",
                "loss": "dropped"})
        if problem:
            unsupported.append({
                "source": f"{src}.chain", "value": _jsonable(chain),
                "reason": f"chain {problem.replace('format: ', '')}; chain "
                          "fragment not emitted",
                "loss": "dropped"})
            continue
        missing = [link for link in CHAIN_LINKS if link not in peaks]
        if missing:
            unsupported.append({
                "source": f"{src}.chain", "value": _jsonable(chain),
                "reason": f"chain is incomplete (missing {missing}); chain "
                          "fragment not emitted",
                "loss": "dropped"})
            continue
        times = [peaks[link] for link in CHAIN_LINKS]
        if not all(a < b for a, b in zip(times, times[1:])):
            unsupported.append({
                "source": f"{src}.chain", "value": _jsonable(chain),
                "reason": "chain peak order is wrist-driven (not pelvis < "
                          "shoulders < arm < blade_tip); chain fragment not "
                          "emitted — retime the peaks first",
                "loss": "dropped"})
            continue

        t0, t1 = action.get("t_start"), action.get("t_end")
        has_window = _is_number(t0) and _is_number(t1) and t1 > t0
        if has_window:
            bands = [_window_band(peaks[link], t0, t1) for link in CHAIN_LINKS]
            fragments.append(
                "베기는 손목이 아니라 골반에서 시작됨 — 회전의 힘 정점이 "
                "골반 → 어깨 → 팔 → 칼끝 순서로 차례로 전달됨 "
                f"(골반 {bands[0]}, 어깨 {bands[1]}, 팔 {bands[2]}, "
                f"칼끝 {bands[3]} 구간); 골반이 먼저 돌고, 어깨가 그 회전을 "
                "이어받아, 팔과 칼끝이 마지막에 도달하며 손목이나 팔만 따로 "
                "휘두르지 않음.")
            for link, band in zip(CHAIN_LINKS, bands):
                unsupported.append({
                    "source": f"{src}.chain.{link}",
                    "value": peaks[link],
                    "reason": f"peak time quantized to the {band} band of "
                              f"the {t0:g}–{t1:g}s action window",
                    "loss": "quantized"})
        else:
            fragments.append(
                "베기는 손목이 아니라 골반에서 시작됨 — 회전의 힘 정점이 "
                "골반 → 어깨 → 팔 → 칼끝 순서로 차례로 전달됨; 골반이 먼저 "
                "돌고, 어깨가 그 회전을 이어받아, 팔과 칼끝이 마지막에 "
                "도달하며 손목이나 팔만 따로 휘두르지 않음.")
            for link in CHAIN_LINKS:
                unsupported.append({
                    "source": f"{src}.chain.{link}",
                    "value": peaks[link],
                    "reason": "absolute peak time not conveyed without a "
                              "t_start..t_end action window; order sentence "
                              "only",
                    "loss": "partial"})

    return {"schema": "motion-chain-compile/1",
            "prompt_fragments": fragments, "unsupported": unsupported}


# ---------------------------------------------- validate: keyframe loop

def _check_keyframe_count(add, count):
    if count < KEYFRAME_COUNT_HARD_MIN:
        add("keyframe_loop_keyframe_count", False, "error",
            f"{count} keyframes — need at least {KEYFRAME_COUNT_HARD_MIN} to "
            "interpolate between extracted poses")
    elif not (KEYFRAME_COUNT_RECOMMENDED[0] <= count
              <= KEYFRAME_COUNT_RECOMMENDED[1]):
        add("keyframe_loop_keyframe_count", False, "warning",
            f"{count} keyframes is outside the recommended "
            f"{KEYFRAME_COUNT_RECOMMENDED[0]}–{KEYFRAME_COUNT_RECOMMENDED[1]} "
            "band (the workflow uses about 8)")
    else:
        add("keyframe_loop_keyframe_count", True, "error",
            f"{count} keyframes")


def validate_keyframe_loop(decl):
    """Validate a previz -> keyframe reverse-extraction loop declaration."""
    checks = []

    def add(rule, ok, severity, detail):
        checks.append({"rule": rule, "ok": bool(ok), "severity": severity,
                       "detail": detail})

    if not isinstance(decl, dict):
        add("keyframe_loop_format", False, "error",
            "keyframe_loop declaration must be an object")
        return _verdict(checks, {"step_count": 0, "keyframe_count": 0,
                                 "fix_window_count": 0}, tool="keyframe_loop")

    # ---- source (rough previz / first clip, never a one-shot prompt)
    source_raw = decl.get("source")
    if source_raw is not None:
        source_key = _norm(source_raw)
        if source_key in ONESHOT_SOURCES:
            add("keyframe_loop_oneshot", False, "error",
                f"source '{source_raw}' is a one-shot text→video start — the "
                "reverse-extraction loop starts from a rough previz or a "
                "first generated clip")
        elif source_key not in LOOP_SOURCES:
            add("keyframe_loop_source_unknown", False, "warning",
                f"source '{source_raw}' is not a previz/first-clip value "
                "(previz, previz_skeleton, first_clip, rough_clip)")

    # ---- steps (7-stage loop order)
    steps_raw = decl.get("steps")
    mapped = []
    if steps_raw is None or (isinstance(steps_raw, list) and not steps_raw):
        add("keyframe_loop_steps_missing", False, "warning",
            "steps not declared — declare the loop order: "
            + " → ".join(LOOP_STEPS))
    elif not isinstance(steps_raw, list):
        add("keyframe_loop_steps_format", False, "error",
            "steps must be a list of step names")
    else:
        unknown_steps, bad_items = [], []
        for item in steps_raw:
            if not isinstance(item, str) or not item.strip():
                bad_items.append(item)
                continue
            key = LOOP_STEP_ALIASES.get(_norm(item))
            if key is None:
                unknown_steps.append(item)
            else:
                mapped.append(key)
        if bad_items:
            add("keyframe_loop_steps_format", False, "error",
                f"steps has non-string items: {bad_items}")
        if unknown_steps:
            add("keyframe_loop_step_unknown", False, "warning",
                f"unknown loop steps {unknown_steps} — canonical: "
                + " → ".join(LOOP_STEPS))
        if mapped:
            missing = [s for s in CORE_LOOP_STEPS if s not in mapped]
            if missing:
                add("keyframe_loop_step_missing", False, "error",
                    f"loop skips required steps {missing}: keyframes must be "
                    "extracted from the previz/clip and the motion regenerated "
                    "from them")
            idx = [LOOP_STEPS.index(s) for s in mapped]
            if any(b <= a for a, b in zip(idx, idx[1:])):
                add("keyframe_loop_step_order", False, "error",
                    f"steps are out of loop order: {' → '.join(mapped)} "
                    f"(canonical: {' → '.join(LOOP_STEPS)})")
            else:
                add("keyframe_loop_step_order", True, "error",
                    "steps follow the canonical loop order")
            if "keyframe_extract" in mapped:
                pos = mapped.index("keyframe_extract")
                if not any(s in ("previz", "rough_motion")
                           for s in mapped[:pos]):
                    add("keyframe_loop_source_missing", False, "error",
                        "keyframe_extract has no earlier rough previz / first "
                        "clip step — extract keyframes from a rough previz or "
                        "first generated clip, not from the prompt only")
            if ("timestamp_fix" not in mapped
                    and isinstance(decl.get("fix_windows"), list)
                    and decl.get("fix_windows")):
                add("keyframe_loop_timestamp_step_missing", False, "warning",
                    "fix_windows declared but steps have no timestamp_fix step")

    # ---- keyframes (about 8 extracted pose images by default)
    dur = decl.get("clip_duration_s")
    dur_ok = _is_number(dur) and float(dur) > 0
    if dur is not None and not dur_ok:
        add("keyframe_loop_duration_format", False, "warning",
            "clip_duration_s must be a positive number")
    kf_raw = decl.get("keyframes")
    kf_count = 0
    if kf_raw is None:
        add("keyframe_loop_keyframes_missing", False, "warning",
            "keyframes not declared — give the extracted keyframe count "
            "(e.g. 8) or a [{t, pose}] list")
    elif isinstance(kf_raw, bool):
        add("keyframe_loop_keyframe_format", False, "error",
            "keyframes must be an integer count or a [{t, pose}] list")
    elif _is_number(kf_raw):
        if float(kf_raw) != int(kf_raw):
            add("keyframe_loop_keyframe_format", False, "error",
                f"keyframe count {kf_raw} is not an integer")
        else:
            kf_count = int(kf_raw)
            _check_keyframe_count(add, kf_count)
    elif isinstance(kf_raw, list):
        kf_count = len(kf_raw)
        _check_keyframe_count(add, kf_count)
        ts, bad = [], []
        for j, kf in enumerate(kf_raw):
            t = None
            if isinstance(kf, dict):
                for key in ("t", "time", "t_s"):
                    if key in kf:
                        t = kf[key]
                        break
            if not _is_number(t):
                bad.append(j)
                continue
            ts.append(float(t))
        if bad:
            add("keyframe_loop_keyframe_time", False, "error",
                f"keyframes[{bad}] need a numeric t (seconds)")
        if ts:
            if any(b <= a for a, b in zip(ts, ts[1:])):
                add("keyframe_loop_keyframe_time", False, "error",
                    f"keyframe times must be strictly increasing: {ts}")
            else:
                add("keyframe_loop_keyframe_time", True, "error",
                    f"{len(ts)} keyframe times in order "
                    f"({ts[0]:g}–{ts[-1]:g}s)")
            if dur_ok and ts:
                out = [t for t in ts
                       if t < 0 or t > float(dur) + 1e-9]
                if out:
                    add("keyframe_loop_keyframe_bounds", False, "error",
                        f"keyframe times {out} are outside the clip "
                        f"0–{dur:g}s")
    else:
        add("keyframe_loop_keyframe_format", False, "error",
            "keyframes must be an integer count or a [{t, pose}] list")

    # ---- timestamp pinpoint fix windows
    fw_raw = decl.get("fix_windows")
    fw_count = 0
    if fw_raw is None:
        if "timestamp_fix" in mapped:
            add("keyframe_loop_fix_missing", False, "warning",
                "timestamp_fix step declared but no fix_windows "
                "([{t_start, t_end, instruction}]) — name the exact second "
                "window to change")
    elif not isinstance(fw_raw, list):
        add("keyframe_loop_fix_window_format", False, "error",
            "fix_windows must be a list of {t_start, t_end, instruction}")
    else:
        fw_count = len(fw_raw)
        windows = []
        for j, fw in enumerate(fw_raw):
            src = f"fix_windows[{j}]"
            if not isinstance(fw, dict):
                add("keyframe_loop_fix_window_format", False, "error",
                    f"{src} must be an object {{t_start, t_end, instruction}}")
                continue
            t0, t1 = fw.get("t_start"), fw.get("t_end")
            if not (_is_number(t0) and _is_number(t1) and t1 > t0):
                add("keyframe_loop_fix_window_format", False, "error",
                    f"{src} needs numeric t_start < t_end "
                    f"(got {t0!r}, {t1!r})")
            else:
                width = float(t1) - float(t0)
                if dur_ok and (t0 < 0 or t1 > float(dur) + 1e-9):
                    add("keyframe_loop_fix_window_bounds", False, "error",
                        f"{src} [{t0:g}–{t1:g}s] is outside the clip "
                        f"0–{dur:g}s")
                if width > FIX_WINDOW_WIDE_S + 1e-9:
                    add("keyframe_loop_fix_window_wide", False, "warning",
                        f"{src} is {width:.2f}s wide "
                        f"(> {FIX_WINDOW_WIDE_S:g}s) — point at the exact "
                        "seconds of the problem, not a range")
                add("keyframe_loop_fix_window", True, "error",
                    f"{src} [{t0:g}–{t1:g}s] ({width:.2f}s)")
                windows.append((float(t0), float(t1), j))
            ins = fw.get("instruction")
            if not (isinstance(ins, str) and ins.strip()):
                add("keyframe_loop_fix_instruction_missing", False, "error",
                    f"{src} has no instruction text — state only what to "
                    "change in this window")
        if len(windows) > 1:
            windows.sort()
            for (a0, a1, ja), (b0, b1, jb) in zip(windows, windows[1:]):
                if b0 < a1 - 1e-9:
                    add("keyframe_loop_fix_window_overlap", False, "warning",
                        f"fix_windows[{ja}] and fix_windows[{jb}] overlap "
                        f"[{a0:g}–{a1:g}s] / [{b0:g}–{b1:g}s] — one window "
                        "per problem")
                    break

    return _verdict(checks, {"step_count": len(mapped),
                             "keyframe_count": kf_count,
                             "fix_window_count": fw_count},
                    tool="keyframe_loop")


# ----------------------------------------------- compile: keyframe loop

def _source_label(source_key):
    if source_key is None or source_key.startswith("previz") \
            or source_key in ("rough_previz", "프리비즈", "러프_프리비즈"):
        return "러프한 프리비즈"
    return "1차 생성 클립"


def compile_keyframe_loop(decl):
    """Compile a keyframe-loop declaration into visual-language fragments."""
    if not isinstance(decl, dict):
        raise TypeError("keyframe_loop declaration must be a dict")
    fragments, unsupported = [], []
    for k in sorted(set(decl) - _LOOP_KEYS, key=str):
        unsupported.append({
            "source": f"keyframe_loop.{k}", "value": _jsonable(decl[k]),
            "reason": "unknown keyframe_loop key; no compile rule",
            "loss": "dropped"})

    # ---- source
    source_raw = decl.get("source")
    source_key = _norm(source_raw) if source_raw is not None else None
    label = None
    if source_key is None:
        label = "러프한 프리비즈"
    elif source_key in ONESHOT_SOURCES or source_key not in LOOP_SOURCES:
        unsupported.append({
            "source": "keyframe_loop.source", "value": _jsonable(source_raw),
            "reason": "source is not a rough previz / first-clip start; the "
                      "loop sentence was not emitted for a one-shot or "
                      "unknown source",
            "loss": "dropped"})
    else:
        label = _source_label(source_key)

    # ---- steps
    steps_raw = decl.get("steps")
    mapped = []
    if isinstance(steps_raw, list):
        for i, item in enumerate(steps_raw):
            key = LOOP_STEP_ALIASES.get(_norm(item)) \
                if isinstance(item, str) else None
            if key is None:
                unsupported.append({
                    "source": f"keyframe_loop.steps[{i}]",
                    "value": _jsonable(item),
                    "reason": "unknown loop step (canonical: "
                              + " → ".join(LOOP_STEPS) + ")",
                    "loss": "dropped"})
            elif key not in mapped:
                mapped.append(key)
        if mapped:
            idx = [LOOP_STEPS.index(s) for s in mapped]
            if all(a < b for a, b in zip(idx, idx[1:])):
                fragments.append(
                    "루프 순서: " + " → ".join(STEP_KO[s] for s in mapped) + ".")
            else:
                unsupported.append({
                    "source": "keyframe_loop.steps",
                    "value": _jsonable(steps_raw),
                    "reason": "steps are out of the canonical loop order; "
                              "loop-order fragment not emitted",
                    "loss": "dropped"})
    elif steps_raw is not None:
        unsupported.append({
            "source": "keyframe_loop.steps", "value": _jsonable(steps_raw),
            "reason": "steps must be a list of step names",
            "loss": "dropped"})

    # ---- keyframes
    kf_raw = decl.get("keyframes")
    kf_count, kf_items = None, []
    if isinstance(kf_raw, list):
        kf_count = len(kf_raw)
        for j, kf in enumerate(kf_raw):
            t = None
            if isinstance(kf, dict):
                for key in ("t", "time", "t_s"):
                    if key in kf:
                        t = kf[key]
                        break
            if not _is_number(t):
                unsupported.append({
                    "source": f"keyframe_loop.keyframes[{j}]",
                    "value": _jsonable(kf),
                    "reason": "keyframe needs a numeric t (seconds); entry "
                              "not compiled",
                    "loss": "dropped"})
                continue
            pose = None
            if isinstance(kf, dict):
                pose = kf.get("pose", kf.get("note"))
            kf_items.append((j, float(t), pose))
    elif isinstance(kf_raw, bool):
        unsupported.append({
            "source": "keyframe_loop.keyframes", "value": kf_raw,
            "reason": "keyframes must be an integer count or a [{t, pose}] "
                      "list", "loss": "dropped"})
    elif _is_number(kf_raw) and float(kf_raw) == int(kf_raw) \
            and int(kf_raw) > 0:
        kf_count = int(kf_raw)
    elif kf_raw is not None:
        unsupported.append({
            "source": "keyframe_loop.keyframes", "value": _jsonable(kf_raw),
            "reason": "keyframes must be an integer count or a [{t, pose}] "
                      "list", "loss": "dropped"})

    if label is not None and kf_count:
        fragments.append(
            f"{label}에서 역동적인 중간 포즈 키프레임 이미지 {kf_count}장을 "
            "뽑아 레퍼런스로 다시 투입하고, 그 키프레임을 기준으로 모션을 "
            "재생성해 매끄럽게 이어 붙임 — 한 번의 원샷 생성으로 끝내지 않고 "
            "프리비즈 → 키프레임 역추출 → 재생성을 반복해 안정화함.")
    elif label is not None and kf_count is None:
        unsupported.append({
            "source": "keyframe_loop.keyframes", "value": None,
            "reason": "no usable keyframe count/list; the reverse-extraction "
                      "reference sentence was not emitted",
            "loss": "dropped"})

    for j, t, pose in kf_items:
        lo, hi = _time_band(t)
        unsupported.append({
            "source": f"keyframe_loop.keyframes[{j}].t", "value": t,
            "reason": f"keyframe time quantized to the {lo:.2f}–{hi:.2f} s "
                      "band",
            "loss": "quantized"})
        if isinstance(pose, str) and pose.strip():
            fragments.append(
                f"[{lo:.2f}–{hi:.2f}초 구간] 역동적인 중간 포즈: "
                f"{pose.strip()}")
        else:
            fragments.append(
                f"[{lo:.2f}–{hi:.2f}초 구간] 역동적인 중간 포즈 키프레임")

    # ---- smoothing between keyframe images
    smoothing = decl.get("smoothing")
    if smoothing is not None:
        if isinstance(smoothing, str) and _norm(smoothing) in _SMOOTHING_WORDS:
            count_txt = f"{kf_count}장" if kf_count else "키프레임"
            fragments.append(
                f"키프레임 {count_txt} 사이를 보간해 움직임을 더 매끄럽게 "
                "이음.")
        else:
            unsupported.append({
                "source": "keyframe_loop.smoothing",
                "value": _jsonable(smoothing),
                "reason": "smoothing must be interpolate/motion_bricks; not "
                          "compiled",
                "loss": "dropped"})

    # ---- timestamp pinpoint fix windows
    fw_raw = decl.get("fix_windows")
    if isinstance(fw_raw, list):
        for j, fw in enumerate(fw_raw):
            if not isinstance(fw, dict):
                unsupported.append({
                    "source": f"keyframe_loop.fix_windows[{j}]",
                    "value": _jsonable(fw),
                    "reason": "fix window must be {t_start, t_end, "
                              "instruction}; not compiled",
                    "loss": "dropped"})
                continue
            t0, t1 = fw.get("t_start"), fw.get("t_end")
            ins = fw.get("instruction")
            if not (_is_number(t0) and _is_number(t1) and t1 > t0):
                unsupported.append({
                    "source": f"keyframe_loop.fix_windows[{j}]",
                    "value": _jsonable(fw),
                    "reason": "fix window needs numeric t_start < t_end; not "
                              "compiled",
                    "loss": "dropped"})
                continue
            if not (isinstance(ins, str) and ins.strip()):
                unsupported.append({
                    "source": f"keyframe_loop.fix_windows[{j}].instruction",
                    "value": None,
                    "reason": "fix window has no instruction text; not "
                              "compiled",
                    "loss": "dropped"})
                continue
            for key, val in (("t_start", t0), ("t_end", t1)):
                unsupported.append({
                    "source": f"keyframe_loop.fix_windows[{j}].{key}",
                    "value": float(val),
                    "reason": "pinpoint timestamp is written into the "
                              "fragment verbatim, but exact-second alignment "
                              "is not guaranteed",
                    "loss": "partial"})
            fragments.append(
                f"[{float(t0):.2f}–{float(t1):.2f}초 구간만 수정] "
                f"{ins.strip()} — 이 구간 밖의 동작과 타이밍은 그대로 유지함.")
    elif fw_raw is not None:
        unsupported.append({
            "source": "keyframe_loop.fix_windows", "value": _jsonable(fw_raw),
            "reason": "fix_windows must be a list of {t_start, t_end, "
                      "instruction}", "loss": "dropped"})

    return {"schema": "keyframe-loop-compile/1",
            "prompt_fragments": fragments, "unsupported": unsupported}


# ------------------------------------------ gnm-pose-track/1 → chain peaks

def _link_channel_indexes(link, channels, names):
    """해석된 채널 목록 → 관절 인덱스 목록. 형식 오류는 ValueError."""
    if isinstance(channels, dict):
        channels = channels.get("channels")
    if isinstance(channels, (str, int)) and not isinstance(channels, bool):
        channels = [channels]
    if not isinstance(channels, (list, tuple)) or not channels:
        raise ValueError(f"link '{link}' channels must be a non-empty list of "
                         "joint names or indexes")
    idxs = []
    for ch in channels:
        if isinstance(ch, bool):
            raise ValueError(f"link '{link}' channel must be a joint name or "
                             f"index, got {ch!r}")
        if isinstance(ch, int):
            if not 0 <= ch < len(names):
                raise ValueError(f"link '{link}' channel index {ch} out of "
                                 f"range 0..{len(names) - 1}")
            idxs.append(ch)
        elif isinstance(ch, str):
            try:
                idxs.append(names.index(ch))
            except ValueError as exc:
                raise ValueError(f"link '{link}' channel '{ch}' is not in "
                                 f"track joint_names (known: {list(names)})") from exc
        else:
            raise ValueError(f"link '{link}' channel must be a joint name or "
                             f"index, got {ch!r}")
    return idxs


def link_peaks(track, mapping=None):
    """gnm-pose-track/1 → {pelvis, shoulders, arm, blade_tip: 정점 시각(초)}.

    기존 ``validate_motion_chain()`` / ``compile_motion_chain()`` 의 ``chain``
    필드에 그대로 넣을 수 있는 사전을 돌려준다(표준 라이브러리만 — numpy 없이
    동작한다).

    신호는 **자기 채널 로컬 각속도** ``track["local_angular_speeds"]`` 다.
    월드 위치 속도를 쓰면 두 함정에 빠진다:

    - ``hips`` 루트 회전은 자기 원점 기준이라 **루트 위치 속도가 항상 0** —
      정점이 0초로 잡힌다.
    - 자식 관절의 월드 속도에는 부모 기여가 섞인다 — 엘보 로컬 회전 정점이
      0.27초여도 엘보 월드 위치 속도 정점은 0.12초로 당겨져 어깨(0.18초)보다
      앞서고 ``motion_chain_wrist_driven`` 오탐이 난다.

    그래서 링크마다 채널 관절(예: arm = [left_arm, left_elbow])의 자기 채널
    각속도를 직교 합 ``sqrt(Σ s_c²)`` 로 묶고, 그 최댓값(동률이면 가장 이른
    프레임)의 시각 ``k / fps`` 를 정점으로 쓴다.

    mapping: None 이면 ``track["links"][link]["channels"]``, 아니면
    ``{link: [관절 이름 또는 인덱스, ...]}``. 표준 4링크(CHAIN_LINKS) 중
    mapping 에 있는 링크만 CHAIN_LINKS 순서로 돌려준다. 채널이 없는 링크는
    빠지고, 그러면 ``validate_motion_chain`` 이 ``motion_chain_incomplete`` 를
    낸다. 형식 오류·모르는 관절 이름은 ValueError.
    """
    if not isinstance(track, dict):
        raise TypeError("track must be a gnm-pose-track/1 dict")
    speeds = track.get("local_angular_speeds")
    if not isinstance(speeds, list) or not speeds:
        raise ValueError("track has no local_angular_speeds frames")
    fps = track.get("fps")
    if not _is_number(fps) or fps <= 0:
        raise ValueError(f"track fps must be a positive number, got {fps!r}")
    names = track.get("joint_names")
    if not isinstance(names, list) or not names:
        raise ValueError("track has no joint_names")
    if len(set(names)) != len(names):
        raise ValueError("track joint_names must be unique")
    if mapping is None:
        links = track.get("links")
        if not isinstance(links, dict) or not links:
            raise ValueError("track has no links map — pass mapping="
                             "{link: [joint channels]}")
        mapping = {}
        for link, entry in links.items():
            mapping[link] = entry.get("channels") if isinstance(entry, dict) else entry
    elif not isinstance(mapping, dict):
        raise ValueError("mapping must be {link: [joint names or indexes]}")

    peaks = {}
    for link in CHAIN_LINKS:
        if link not in mapping:
            continue
        idxs = _link_channel_indexes(link, mapping[link], names)
        best_k, best_energy = 0, None
        for k, row in enumerate(speeds):
            if not isinstance(row, (list, tuple)) or len(row) != len(names):
                raise ValueError(
                    f"local_angular_speeds[{k}] must list {len(names)} joint "
                    f"speeds (one per joint_names entry)")
            energy = 0.0
            for idx in idxs:
                v = row[idx]
                if not _is_number(v):
                    raise ValueError(f"local_angular_speeds[{k}][{idx}] must be "
                                     f"a number, got {v!r}")
                energy += float(v) * float(v)
            if best_energy is None or energy > best_energy:
                best_energy, best_k = energy, k
        peaks[link] = round(best_k / float(fps), 6)
    return peaks


# ------------------------------------------------------------- CLI smoke
if __name__ == "__main__":  # tiny smoke demo, not a test
    import json
    demo_chain = {
        "actions": [{"name": "diagonal slash", "t_start": 0.0, "t_end": 0.45,
                     "decompose": ["foot", "pelvis", "arm"],
                     "chain": {"pelvis": 0.10, "shoulders": 0.18,
                               "arm": 0.26, "blade_tip": 0.34}}]}
    demo_loop = {
        "source": "previz",
        "steps": list(LOOP_STEPS),
        "clip_duration_s": 8.0,
        "keyframes": [{"t": 0.4, "pose": "low lunge, blade trailing"},
                      {"t": 1.2, "pose": "diagonal slash peak"}],
        "fix_windows": [{"t_start": 3.2, "t_end": 3.6,
                         "instruction": "다리를 더 쭉 펴고 더 빠르게 달려"}]}
    print(json.dumps({"chain": validate_motion_chain(demo_chain),
                      "loop": validate_keyframe_loop(demo_loop),
                      "compile": compile_motion_chain(demo_chain),
                      "loop_compile": compile_keyframe_loop(demo_loop)},
                     ensure_ascii=False, indent=2))
