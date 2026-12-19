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


def _et_seg(a, b, motion="걸음", **kw):
    seg = {"t_start": a, "t_end": b, "subject": "카페", "scene": "아침 카페",
           "motion": motion, "spatial": "화면 중앙",
           "camera": {"lens_mm": 35, "move": "각도 고정"},
           "transition": "hard_cut"}
    seg.update(kw)
    return seg


def _freeze_timeline():
    return {"stage": "execute", "segments": [
        _et_seg(0, 2, "컵이 테이블에서 떨어지기 시작"),
        _et_seg(2, 8, "protagonist가 걸어 컵을 잡아 올림", entity_time=[
            {"entity": "protagonist", "rate": 1.0, "color": "full"},
            {"entity": "others", "rate": 0.0, "color": "desaturated"},
            {"entity": "cup", "rate": 0.0, "color": "desaturated",
             "release_on_contact": "protagonist"}],
            state_diff={"contacts": [{
                "entity": "cup", "with": "protagonist",
                "contact_start_s": 3.2, "contact_end_s": 6.4}]}),
        _et_seg(8, 10, "사람들이 평소처럼 움직임", entity_time=[
            {"entity": "others", "rate": 1.0, "color": "full"}]),
    ]}


def test_entity_time_freeze():
    spec = _freeze_timeline()
    r = timeline_compile(spec)
    assert r["passed"], r["errors"]
    text = "\n".join(r["prompt_fragments"])
    assert "protagonist만 컬러로 움직이고 나머지는 회색으로 완전히 정지" in text
    assert "공중에 떠 있던 물방울이 그대로 멈춰 있음" in text
    assert "머리카락과 옷자락이 흔들리지 않고 멈춰 있음" in text
    assert "입을 벌린 표정이 그대로 유지됨" in text
    assert "cup은 protagonist가 만지는 동안에만 컬러로 움직이고" in text
    assert "(3.2–6.4초)" in text
    assert "모든 개체의 색이 원래대로 돌아오고" in text
    # every entity rate recorded as quantized loss (3 freeze + 1 release)
    q = [u for u in r["unsupported"] if u["loss"] == "quantized"
         and ".entity_time[" in u["source"]]
    assert len(q) == 4, q
    assert any(u["source"] == "timeline.segments[1].entity_time[0].rate"
               and u["value"] == 1.0 and "1.0" in u["reason"] for u in q)
    assert any(u["source"] == "timeline.segments[1].entity_time[1].rate"
               and u["value"] == 0.0 and "0.0" in u["reason"] for u in q)
    assert losses(r, "timeline.segments[1].entity_time[2].release_on_contact",
                  "partial")
    ev = r["timeline_json"]["events"][1]
    assert ev["entity_time"][1]["entity"] == "others"
    checks = r["checklist"][1]["check"]
    assert "개체별 시간율(entity_time)" in checks
    assert "동결 개체 미동(프레임 차분)" in checks
    assert "해제 첫 프레임 연속성" in checks
    # compile_prompt carries the entity_time fragments + losses
    cp = compile_prompt({"timeline": spec})
    assert "protagonist만 컬러로 움직이고" in frags(cp)
    assert any(u["loss"] == "quantized" and ".entity_time[" in u["source"]
               for u in cp["unsupported"])
    # segment evidence overrides the default physical evidence table
    spec2 = _freeze_timeline()
    spec2["segments"][1]["evidence"] = ["컵에서 튄 물방울이 공중에 그대로 멈춰 있음"]
    r2 = timeline_compile(spec2)
    text2 = "\n".join(r2["prompt_fragments"])
    assert "물방울이 공중에 그대로 멈춰 있음" in text2
    assert "입을 벌린 표정" not in text2


def test_entity_time_lint_rules():
    # rate < 0 blocked; speed_ramp rate <= 0 stays a lint error
    bad = _freeze_timeline()
    bad["segments"][1]["entity_time"][0]["rate"] = -0.5
    r = timeline_compile(bad)
    assert not r["passed"]
    assert "entity_time_rate" in {e["rule"] for e in r["errors"]}
    ramp = {"stage": "execute", "segments": [
        _et_seg(0, 2, "걸음", speed_ramp=[{"t": 0, "rate": 0}])]}
    assert "speed_ramp" in {e["rule"] for e in timeline_compile(ramp)["errors"]}
    # duplicate entity / second 'others' wildcard
    dup = _freeze_timeline()
    dup["segments"][1]["entity_time"].append(
        {"entity": "others", "rate": 0.0, "color": "desaturated"})
    assert "entity_time_wildcard" in {
        e["rule"] for e in timeline_compile(dup)["errors"]}
    # bad colour
    col = _freeze_timeline()
    col["segments"][1]["entity_time"][0]["color"] = "sepia"
    assert "entity_time_color" in {
        e["rule"] for e in timeline_compile(col)["errors"]}
    # release_on_contact: rate must be 0; target declared; state_diff window
    roc = _freeze_timeline()
    roc["segments"][1]["entity_time"][2]["rate"] = 1.0
    assert "entity_time_release_on_contact" in {
        e["rule"] for e in timeline_compile(roc)["errors"]}
    roc = _freeze_timeline()
    roc["segments"][1]["entity_time"][2]["release_on_contact"] = "ghost"
    assert "entity_time_release_on_contact" in {
        e["rule"] for e in timeline_compile(roc)["errors"]}
    roc = _freeze_timeline()
    roc["segments"][1].pop("state_diff")
    assert "entity_time_release_on_contact" in {
        e["rule"] for e in timeline_compile(roc)["errors"]}
    roc = _freeze_timeline()
    roc["segments"][1]["state_diff"]["contacts"][0]["contact_end_s"] = 12
    assert "entity_time_release_on_contact" in {
        e["rule"] for e in timeline_compile(roc)["errors"]}
    roc = _freeze_timeline()
    roc["segments"][1]["state_diff"]["contacts"][0]["contact_end_s"] = 2.0
    assert "entity_time_release_on_contact" in {
        e["rule"] for e in timeline_compile(roc)["errors"]}
    # frozen last segment -> missing release boundary
    nore = _freeze_timeline()
    nore["segments"] = nore["segments"][:2]
    assert "entity_time_release" in {
        e["rule"] for e in timeline_compile(nore)["errors"]}
    # release must cover entities frozen through 'others'
    part = _freeze_timeline()
    part["segments"][2]["entity_time"] = [
        {"entity": "protagonist", "rate": 1.0, "color": "full"}]
    assert "entity_time_release" in {
        e["rule"] for e in timeline_compile(part)["errors"]}
    # release boundary must be contiguous (t_start == frozen t_end)
    gap = _freeze_timeline()
    gap["segments"][2]["t_start"] = 8.5
    assert "entity_time_release" in {
        e["rule"] for e in timeline_compile(gap)["errors"]}
    # release segment entry not rate 1.0 / full
    nr = _freeze_timeline()
    nr["segments"][2]["entity_time"].append(
        {"entity": "chair", "rate": 0.5, "color": "full"})
    assert "entity_time_release" in {
        e["rule"] for e in timeline_compile(nr)["errors"]}
    # abstract "시간정지" alone: execute error, explore warning
    ab = {"stage": "execute", "segments": [_et_seg(0, 2, "시간정지")]}
    assert "abstract_time_stop" in {
        e["rule"] for e in timeline_compile(ab)["errors"]}
    ab2 = {"stage": "explore", "segments": [_et_seg(0, 2, "시간 정지 상태")]}
    r2 = timeline_compile(ab2)
    assert r2["passed"]
    assert "abstract_time_stop" in {x["rule"] for x in r2["warnings"]}
    # unknown entity_time field is a dropped loss, not an error
    unk = _freeze_timeline()
    unk["segments"][1]["entity_time"][0]["glow"] = True
    ru = timeline_compile(unk)
    assert ru["passed"]
    assert losses(ru, "timeline.segments[1].entity_time[0].glow", "dropped")


def test_entity_time_speed():
    spec = {"stage": "execute", "segments": [
        _et_seg(0, 4, "protagonist가 적 무리 사이로 돌진", entity_time=[
            {"entity": "protagonist", "rate": 1.5, "color": "full"},
            {"entity": "others", "rate": 0.8, "color": "full"}])]}
    r = timeline_compile(spec)
    assert r["passed"], r["errors"]  # rate > 1.0 is allowed, no error
    text = "\n".join(r["prompt_fragments"])
    assert "1.5×" in text and "0.8×" in text
    assert "빠른" in text and "느린" in text
    assert "잔상" in text and "여러 프레임에 걸쳐 천천히" in text
    q = [u for u in r["unsupported"] if u["loss"] == "quantized"
         and ".entity_time[" in u["source"]]
    assert len(q) == 2, q
    assert any(u["value"] == 1.5 and "1.0-1.5" in u["reason"] for u in q)
    assert any(u["value"] == 0.8 and "0.5-1.0" in u["reason"] for u in q)
    # very fast (>1.5) uniform rate: compiled, quantized 1.5+ band
    fast = {"stage": "execute", "segments": [
        _et_seg(0, 3, "전원 질주", entity_time=[
            {"entity": "protagonist", "rate": 2.0, "color": "full"},
            {"entity": "others", "rate": 2.0, "color": "full"}])]}
    rf = timeline_compile(fast)
    assert rf["passed"], rf["errors"]
    assert "모든 개체가 일반보다 빠른 2× 속도로 움직임" in "\n".join(
        rf["prompt_fragments"])
    assert any("1.5+" in u["reason"] for u in rf["unsupported"]
               if u["loss"] == "quantized")
    assert not any(e["rule"] == "entity_time_release"
                   for e in rf["errors"])
    # equal rate 1.0 full: no relative-speed sentence
    normal = {"stage": "execute", "segments": [
        _et_seg(0, 3, "평소처럼 걷기", entity_time=[
            {"entity": "protagonist", "rate": 1.0, "color": "full"},
            {"entity": "others", "rate": 1.0, "color": "full"}])]}
    rn = timeline_compile(normal)
    assert rn["passed"]
    assert not any("컬러로 움직이고" in f or "×" in f
                   for f in rn["prompt_fragments"])


if __name__ == "__main__":
    test_character_weights()
    test_facs()
    test_palette()
    test_contact()
    test_formation_timing()
    test_trace_unknown_and_determinism()
    test_performance()
    test_timeline()
    test_entity_time_freeze()
    test_entity_time_lint_rules()
    test_entity_time_speed()
    print("test_prompt_compile: PASS (11 groups)")
