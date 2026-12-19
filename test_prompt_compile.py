#!/usr/bin/env python3
"""Prompt compile layer tests: declarations -> visual fragments, with
every loss recorded in unsupported (no silent disappearance)."""
import json

from prompt_compile import compile_prompt, timeline_compile


def frags(r):
    return "\n".join(r["prompt_fragments"])


def losses(r, source=None, loss=None):
    return [u for u in r["unsupported"]
            if (source is None or u["source"] == source)
            and (loss is None or u["loss"] == loss)]


def test_character_weights():
    r = compile_prompt({"character_weights": {"confidence": 0.15,
                                              "신뢰": 0.9, "mystery": 0.7}})
    text = frags(r)
    # axis key preserved verbatim, low/high poles pictured
    assert "confidence 축: 시선을 피하고 어깨가 올라가며" in text
    assert "신뢰 축: 시선을 정면으로 두고 어깨가 펴지며" in text
    assert "mystery 축이 강하게 드러남" in text
    # precise values are quantized, and that loss is recorded
    q = losses(r, "character_weights.confidence", "quantized")
    assert len(q) == 1 and q[0]["value"] == 0.15
    assert "0.0-0.2" in q[0]["reason"]
    # unknown axis: intensity compiled, meaning recorded as partial
    assert losses(r, "character_weights.mystery", "partial")
    # out of range is dropped, never clamped
    r = compile_prompt({"character_weights": {"confidence": 1.4,
                                              "fear": "high"}})
    assert r["prompt_fragments"] == []
    assert len(losses(r, loss="dropped")) == 2


def test_facs():
    r = compile_prompt({"facs": {"AU4": "C", 12: 0.6, "au23": "E",
                                 "AU99": "B", "AU1": 0, "AU2": "Z"}})
    text = frags(r)
    assert "눈썹이 내려가고 미간이 좁아짐 (뚜렷하게)" in text
    assert "입꼬리가 올라감 (강하게)" in text  # 0.6 -> intensity D
    assert "입술이 단단히 조여짐 (극단적으로)" in text
    # sorted by AU number regardless of input order
    assert text.index("눈썹") < text.index("입꼬리") < text.index("입술")
    # unmapped AU, zero intensity, bad intensity: all recorded
    assert losses(r, "facs.AU99", "dropped")
    assert losses(r, "facs.AU1", "dropped")
    assert losses(r, "facs.AU2", "dropped")
    # numeric intensity quantized; letter intensity is exact, no loss
    assert losses(r, "facs.AU12", "quantized")
    assert not losses(r, "facs.AU4")
    # combination itself is a partial loss, not an emotion guess
    combo = losses(r, "facs", "partial")
    assert combo and combo[0]["value"] == ["AU4", "AU12", "AU23"]


def test_palette():
    r = compile_prompt({"palette": [
        {"hex": "#1A1A2E", "share": 0.6},
        {"hex": "#C0392B", "share": 0.1, "name": "붉은색"},
        {"name": "금색", "share": 0.3}]})
    text = frags(r)
    assert "#1A1A2E 색이 화면의 약 절반을 차지함" in text
    assert "붉은색(#C0392B) 색이 화면의 작은 부분을 차지함" in text
    assert "금색 색이 화면의 상당 부분을 차지함" in text
    assert losses(r, "palette[0].share", "quantized")
    assert losses(r, "palette[2].hex", "partial")  # name-only color
    assert not losses(r, "palette", "partial")  # shares sum to 1
    # shares that do not sum to 1 are flagged, not renormalized
    r = compile_prompt({"palette": [{"hex": "#000000", "share": 0.5}]})
    assert losses(r, "palette", "partial")
    # bad hex and missing share are recorded, entry still pictured
    r = compile_prompt({"palette": [{"hex": "navy", "name": "남색"}]})
    assert "남색 색이 화면에 나타남" in frags(r)
    assert losses(r, "palette[0].hex", "partial")
    assert losses(r, "palette[0].share", "partial")


def test_contact():
    r = compile_prompt({"contact": {"blade_param": 0.5,
                                    "penetration_m": 0}})
    text = frags(r)
    assert "두 칼날이 칼날 중간에서 맞닿음" in text
    assert "칼날이 몸을 관통하지 않고 막힘" in text
    assert losses(r, "contact.blade_param", "quantized")
    # penetration 0 is exact wording, no loss recorded for it
    assert not losses(r, "contact.penetration_m")
    r = compile_prompt({"contact": {"blade_param": 0.95,
                                    "penetration_m": 0.3,
                                    "outcome": "hit_unblocked",
                                    "sparkle": True}})
    text = frags(r)
    assert "칼끝 근처에서 맞닿음" in text
    assert "칼날이 깊이 관통함" in text
    assert "막히지 않은 공격이 몸에 닿음" in text
    assert losses(r, "contact.penetration_m", "quantized")
    assert losses(r, "contact.sparkle", "dropped")


def test_formation_timing():
    r = compile_prompt({
        "formation": {"type": "v_shape", "members": 5,
                      "spacing_m": 1.2},
        "timing": {"cadence": "3s", "anticipation_ms": 160,
                   "recovery_ms": 0, "impact_hold_frames": 4,
                   "fps": 24, "bpm": 120}})
    text = frags(r)
    assert "5명이 중앙 한 명이 앞에 서고" in text  # count kept exact
    assert "팔을 뻗으면 닿을 간격" in text
    assert "3프레임마다 한 장씩 끊기는 움직임" in text
    assert "짧은 예비 동작 뒤에 움직임" in text
    assert "회복 동작 없이 바로 움직임" in text
    assert "충돌 순간 화면이 4프레임 멈춰 있음" in text
    assert "분당 120박의 리듬" in text
    assert losses(r, "timing.anticipation_ms", "quantized")
    assert losses(r, "timing.fps", "dropped")  # not prompt wording
    # unknown formation type: name passed through, loss recorded
    r = compile_prompt({"formation": {"type": "spiral", "members": 8}})
    assert "8명이 spiral 대형으로 섬" in frags(r)
    assert losses(r, "formation.type", "partial")


def test_trace_unknown_and_determinism():
    spec = {"trace_id": "trace/1:abc", "subject": "비 오는 골목의 검사",
            "character_weights": {"aggression": 0.7, "confidence": 0.2},
            "negative": ["관통하는 칼날"], "mood_score": 9}
    r = compile_prompt(spec)
    assert r["schema"] == "prompt-compile/1"
    assert r["trace_id"] == "trace/1:abc"  # passed through unchanged
    assert r["prompt_fragments"][0] == "비 오는 골목의 검사"
    assert "피할 것: 관통하는 칼날" in frags(r)
    # unknown top-level key is recorded, never silently ignored
    assert losses(r, "mood_score", "dropped")
    # no trace_id in, no trace_id out
    assert "trace_id" not in compile_prompt({})
    assert compile_prompt({})["prompt_fragments"] == []
    # deterministic: same input same output, dict order irrelevant
    shuffled = dict(reversed(list(spec.items())))
    shuffled["character_weights"] = {"confidence": 0.2,
                                     "aggression": 0.7}
    assert compile_prompt(spec) == compile_prompt(shuffled)
    json.dumps(r, ensure_ascii=False)  # output is JSON-able
    try:
        compile_prompt([1, 2])
        raise AssertionError("non-dict spec must raise")
    except TypeError:
        pass


def test_performance():
    r = compile_prompt({"performance": {
        "global": {"duration_s": 30, "aspect": "9:16",
                   "appearance_lock": "같은 얼굴"},
        "shots": [{"t_start": 0, "t_end": 8, "who": "주인공",
                   "shot": "클로즈업",
                   "physical": ["눈썹 안쪽이 천천히 올라감",
                                "슬프다"],
                   "facs": {"AU1": "B"},
                   "forbidden": ["눈물이 떨어짐"]},
                  {"who": "주인공", "facs": {"AU15": "C"}}],
        "dialogue": [{"line": "괜찮아.", "pre_state": "시선 아래",
                      "trigger_word": "괜찮아"}]}})
    text = frags(r)
    assert "[전역 제어]" in text and "duration_s: 30" in text
    assert "[샷 타임라인 0–8초] 주인공, 클로즈업" in text
    assert "[연기 제어 0–8초] 눈썹 안쪽이 천천히 올라감" in text
    assert "[연기 제어 보조 FACS] 얼굴: 안쪽 눈썹이 올라감" in text
    assert "[금지 조건 0–8초] 아직 아님: 눈물이 떨어짐" in text
    assert '[대사] "괜찮아." (말하기 전: 시선 아래 → 트리거: 괜찮아)' in text
    # abstract emotion word flagged, not silently compiled
    assert losses(r, "performance.shots[0].physical[1]", "partial")
    # shot without time / physical evidence flagged
    assert losses(r, "performance.shots[1]", "partial")
    assert losses(r, "performance.shots[1].physical", "partial")
    assert losses(r, "performance.shots[1].facs", "partial")
    # missing dialogue transition fields flagged
    assert losses(r, "performance.dialogue[0].end_state", "partial")


def test_timeline():
    seg={"t_start":0,"t_end":4,"subject":"검사","scene":"골목","motion":"칼을 들어 올림","spatial":"화면 왼쪽","camera":{"lens_mm":35,"move":"고정"},"transition":"hard_cut","speed_ramp":[{"t":0,"rate":1},{"t":3,"rate":0.5}],"subtitle":"온다"}
    r=timeline_compile({"trace_id":"t1","stage":"execute","segments":[seg]})
    assert r["passed"] and r["trace_id"]=="t1", r["errors"]
    assert r["timeline_json"]["events"][0]["subtitle"]=="온다"
    assert r["checklist"] and r["critique_pair"]["critique"] is None
    bad=timeline_compile({"segments":[{"t_start":0,"t_end":2,"motion":"카메라 줌인","spatial":"웅장하게","axis_cross":True}]})
    assert not bad["passed"]
    rules={x["rule"] for x in bad["errors"]}
    assert {"subject_camera_confusion","vague_adjective","axis_cross"} <= rules, rules
    loose=timeline_compile({"stage":"explore","segments":[{"t_start":0,"t_end":1,"subject":"x"}]})
    assert loose["passed"] and loose["warnings"]
    r2=compile_prompt({"timeline":{"segments":[seg]}})
    assert r2["timeline_compile"]["passed"] and r2["prompt_fragments"]


if __name__ == "__main__":
    test_character_weights()
    test_facs()
    test_palette()
    test_contact()
    test_formation_timing()
    test_trace_unknown_and_determinism()
    test_performance()
    test_timeline()
    print("test_prompt_compile: PASS (8 groups)")
