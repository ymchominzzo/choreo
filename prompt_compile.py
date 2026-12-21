#!/usr/bin/env python3
"""Prompt compile layer: declarations -> visual language for a generation model.

Position in the pipeline: declaration (numbers, AU codes, shares) ->
compile (this module) -> generation (image/video model prompt).
Numeric declarations handed to a model as raw numbers are mostly lost,
so each declaration is translated into a visual sentence a model can
act on. Translation is lossy by nature (a weight of 0.73 becomes a
band, an unmapped AU has no sentence), and every loss is recorded in
``unsupported`` instead of disappearing silently -- the same concept
the verdict side already uses for unparseable DSL.

Output of compile_prompt(spec)::

    {"schema": "prompt-compile/1",
     "prompt_fragments": [visual sentence, ...],
     "unsupported": [{"source": "character_weights.confidence",
                      "value": 0.73,
                      "reason": "quantized to band ...",
                      "loss": "quantized" | "partial" | "dropped"}],
     "trace_id": <passed through unchanged, only if present in input>}

``trace_id`` is the trace/1 link: the caller stamps one id on the
declaration, this compile result, the generation request and the
verdict, so a judged frame can be traced back to the exact declaration
and to what the compile step dropped.

Deterministic: same input, same output. Dict sections are processed in
sorted-key order, sections in a fixed order; palette list order is the
caller's and is preserved. Standard library only. Band boundaries and
descriptions are assumptions for prompt wording, not measurements.
"""
import copy
import math
import re

SCHEMA = "prompt-compile/1"

# Weight bands: (upper bound exclusive, label, intensity adverb).
# The last band includes 1.0.
_WEIGHT_BANDS = [
    (0.2, "0.0-0.2", "거의 드러나지 않게"),
    (0.4, "0.2-0.4", "약하게"),
    (0.6, "0.4-0.6", "중간 정도로"),
    (0.8, "0.6-0.8", "강하게"),
    (1.0, "0.8-1.0", "매우 강하게"),
]

# Known character axes: key -> (low-end visual, high-end visual).
# The input key itself is always preserved in the fragment; an unknown
# axis still gets an intensity sentence, but its meaning is recorded
# as a partial loss because this table cannot picture it.
_AXIS_VISUALS = {
    "confidence": ("시선을 피하고 어깨가 올라가며 몸이 움츠러듦",
                   "시선을 정면으로 두고 어깨가 펴지며 가슴이 열림"),
    "신뢰": ("시선을 피하고 어깨가 올라가며 몸이 움츠러듦",
             "시선을 정면으로 두고 어깨가 펴지며 가슴이 열림"),
    "자신감": ("시선을 피하고 어깨가 올라가며 몸이 움츠러듦",
               "시선을 정면으로 두고 어깨가 펴지며 가슴이 열림"),
    "aggression": ("몸을 뒤로 빼고 손이 낮게 머묾",
                   "몸을 앞으로 기울이고 턱이 앞으로 나오며 손이 치켜올라감"),
    "공격성": ("몸을 뒤로 빼고 손이 낮게 머묾",
               "몸을 앞으로 기울이고 턱이 앞으로 나오며 손이 치켜올라감"),
    "fear": ("몸이 풀려 있고 움직임이 느긋함",
             "몸이 굳고 뒤로 물러서며 손이 얼굴 쪽으로 올라감"),
    "두려움": ("몸이 풀려 있고 움직임이 느긋함",
               "몸이 굳고 뒤로 물러서며 손이 얼굴 쪽으로 올라감"),
    "anger": ("얼굴과 어깨의 힘이 풀려 있음",
              "미간이 좁아지고 턱에 힘이 들어가며 주먹이 쥐어짐"),
    "분노": ("얼굴과 어깨의 힘이 풀려 있음",
             "미간이 좁아지고 턱에 힘이 들어가며 주먹이 쥐어짐"),
    "joy": ("입꼬리가 처지고 눈빛이 가라앉음",
            "입꼬리가 올라가고 눈가가 접히며 몸이 가볍게 들썩임"),
    "기쁨": ("입꼬리가 처지고 눈빛이 가라앉음",
             "입꼬리가 올라가고 눈가가 접히며 몸이 가볍게 들썩임"),
    "sadness": ("고개가 들려 있고 어깨가 펴져 있음",
                "고개가 숙여지고 어깨가 처지며 시선이 아래로 떨어짐"),
    "슬픔": ("고개가 들려 있고 어깨가 펴져 있음",
             "고개가 숙여지고 어깨가 처지며 시선이 아래로 떨어짐"),
    "tension": ("근육이 풀려 있고 호흡이 느림",
                "목과 어깨 근육이 팽팽하고 호흡이 얕고 빠름"),
    "긴장": ("근육이 풀려 있고 호흡이 느림",
             "목과 어깨 근육이 팽팽하고 호흡이 얕고 빠름"),
    "energy": ("움직임이 느리고 자세가 낮게 가라앉음",
               "움직임이 크고 빠르며 자세가 높고 탄력 있음"),
    "에너지": ("움직임이 느리고 자세가 낮게 가라앉음",
               "움직임이 크고 빠르며 자세가 높고 탄력 있음"),
    "fatigue": ("자세가 곧고 눈이 또렷하게 떠져 있음",
                "어깨가 처지고 눈꺼풀이 무겁게 내려앉음"),
    "피로": ("자세가 곧고 눈이 또렷하게 떠져 있음",
             "어깨가 처지고 눈꺼풀이 무겁게 내려앉음"),
    "dominance": ("상대보다 낮고 작은 자세로 물러서 있음",
                  "상대보다 높고 넓게 서서 공간을 차지함"),
    "지배": ("상대보다 낮고 작은 자세로 물러서 있음",
             "상대보다 높고 넓게 서서 공간을 차지함"),
    "vulnerability": ("몸을 감싸지 않고 열린 자세임",
                      "팔로 몸을 감싸고 목과 배를 가림"),
    "취약함": ("몸을 감싸지 않고 열린 자세임",
               "팔로 몸을 감싸고 목과 배를 가림"),
    "focus": ("시선이 흩어지고 고개가 자주 움직임",
              "시선이 한 점에 고정되고 고개가 움직이지 않음"),
    "집중": ("시선이 흩어지고 고개가 자주 움직임",
             "시선이 한 점에 고정되고 고개가 움직이지 않음"),
    "calmness": ("움직임이 잦고 호흡이 빠름",
                 "움직임이 적고 호흡이 느리고 깊음"),
    "차분함": ("움직임이 잦고 호흡이 빠름",
               "움직임이 적고 호흡이 느리고 깊음"),
    "pain": ("몸이 풀려 있고 얼굴이 편안함",
             "몸이 움츠러들고 얼굴이 일그러지며 아픈 쪽을 감쌈"),
    "통증": ("몸이 풀려 있고 얼굴이 편안함",
             "몸이 움츠러들고 얼굴이 일그러지며 아픈 쪽을 감쌈"),
    "determination": ("시선이 흔들리고 자세가 느슨함",
                      "턱이 단단히 다물리고 시선이 목표에 고정됨"),
    "결의": ("시선이 흔들리고 자세가 느슨함",
             "턱이 단단히 다물리고 시선이 목표에 고정됨"),
    "shame": ("고개가 들려 있고 시선이 정면을 향함",
              "고개가 숙여지고 시선이 바닥으로 피하며 얼굴이 붉어짐"),
    "수치심": ("고개가 들려 있고 시선이 정면을 향함",
               "고개가 숙여지고 시선이 바닥으로 피하며 얼굴이 붉어짐"),
    "surprise": ("얼굴이 무표정하게 가라앉아 있음",
                 "눈썹이 치켜올라가고 눈이 크게 떠지며 입이 벌어짐"),
    "놀람": ("얼굴이 무표정하게 가라앉아 있음",
             "눈썹이 치켜올라가고 눈이 크게 떠지며 입이 벌어짐"),
    "disgust": ("얼굴이 편안하게 풀려 있음",
                "코가 찡그려지고 윗입술이 올라가며 고개가 뒤로 빠짐"),
    "혐오": ("얼굴이 편안하게 풀려 있음",
             "코가 찡그려지고 윗입술이 올라가며 고개가 뒤로 빠짐"),
    "affection": ("몸이 상대에게서 떨어져 있고 시선이 닿지 않음",
                  "몸이 상대 쪽으로 기울고 시선이 부드럽게 머묾"),
    "애정": ("몸이 상대에게서 떨어져 있고 시선이 닿지 않음",
             "몸이 상대 쪽으로 기울고 시선이 부드럽게 머묾"),
    "hostility": ("상대를 향해 열린 자세임",
                  "몸이 비스듬히 닫히고 시선이 날카롭게 상대를 겨냥함"),
    "적대감": ("상대를 향해 열린 자세임",
               "몸이 비스듬히 닫히고 시선이 날카롭게 상대를 겨냥함"),
}

# FACS Action Units -> facial visual. Only units listed here compile;
# anything else is recorded as dropped, never guessed.
_FACS_VISUALS = {
    1: "안쪽 눈썹이 올라감",
    2: "바깥쪽 눈썹이 올라감",
    4: "눈썹이 내려가고 미간이 좁아짐",
    5: "위 눈꺼풀이 크게 열려 눈이 커짐",
    6: "볼이 올라가고 눈가가 좁아짐",
    7: "눈꺼풀이 조여져 눈매가 날카로워짐",
    9: "코가 찡그려짐",
    10: "윗입술이 올라감",
    11: "팔자주름이 깊어짐",
    12: "입꼬리가 올라감",
    14: "입꼬리가 조여지고 볼에 보조개가 팸",
    15: "입꼬리가 내려감",
    16: "아랫입술이 내려감",
    17: "턱이 올라가고 아랫입술이 밀려 올라감",
    18: "입술이 오므라짐",
    20: "입술이 옆으로 당겨짐",
    22: "입술이 앞으로 모임",
    23: "입술이 단단히 조여짐",
    24: "입술이 눌려 붙음",
    25: "입술이 벌어짐",
    26: "턱이 내려가 입이 벌어짐",
    27: "입이 크게 벌어짐",
    28: "입술이 안으로 빨려 들어감",
    43: "눈이 감김",
    45: "눈을 깜빡임",
    51: "고개가 왼쪽으로 돌아감",
    52: "고개가 오른쪽으로 돌아감",
    53: "고개가 위로 들림",
    54: "고개가 아래로 숙여짐",
    55: "고개가 왼쪽으로 기울어짐",
    56: "고개가 오른쪽으로 기울어짐",
    57: "고개가 앞으로 나옴",
    58: "고개가 뒤로 빠짐",
}
_FACS_INTENSITY = {  # FACS A-E intensity scale -> adverb
    "A": "희미하게", "B": "약하게", "C": "뚜렷하게",
    "D": "강하게", "E": "극단적으로",
}

# Palette share bands: (upper bound exclusive, label, phrase).
_SHARE_BANDS = [
    (0.05, "0-0.05", "화면의 아주 작은 부분만 차지함"),
    (0.15, "0.05-0.15", "화면의 작은 부분을 차지함"),
    (0.35, "0.15-0.35", "화면의 상당 부분을 차지함"),
    (0.65, "0.35-0.65", "화면의 약 절반을 차지함"),
    (0.85, "0.65-0.85", "화면의 대부분을 차지함"),
    (1.0, "0.85-1.0", "화면의 거의 전부를 차지함"),
]

# Blade contact parameter bands: 0 = forte (near guard), 1 = tip.
# Same convention as engine.py contact params (forte=0.25,
# mid_blade=0.5, tip=0.95).
_BLADE_BANDS = [
    (0.2, "0.0-0.2", "칼자루에 가까운 칼날 뿌리에서 맞닿음"),
    (0.4, "0.2-0.4", "칼날 뿌리 쪽에서 맞닿음"),
    (0.6, "0.4-0.6", "칼날 중간에서 맞닿음"),
    (0.85, "0.6-0.85", "칼날 끝 쪽에서 맞닿음"),
    (1.0, "0.85-1.0", "칼끝 근처에서 맞닿음"),
]

_FORMATION_VISUALS = {
    "v_shape": "중앙 한 명이 앞에 서고 나머지가 좌우 뒤로 벌어지는 V자 대형",
    "line": "전원이 한 줄로 나란히 선 일렬 대형",
    "circle": "전원이 원을 그리며 둘러선 원형 대형",
    "two_rows": "앞줄과 뒷줄 두 줄로 선 대형",
}

# Abstract emotion labels: naming one is not a physical description.
# In performance declarations they are flagged, never compiled as-is.
_ABSTRACT_EMOTIONS = {
    "슬프다", "슬픔", "기쁘다", "기쁨", "화나다", "분노", "무섭다",
    "두려움", "행복하다", "행복", "놀랍다", "놀람", "역겹다", "혐오",
    "sad", "happy", "angry", "afraid", "joyful", "surprised",
}

_KNOWN_TOP_KEYS = {
    "trace_id", "subject", "character_weights", "facs", "palette",
    "contact", "formation", "timing", "performance", "timeline",
    "vector_layers", "blocking", "motion_chain", "keyframe_loop",
    "extra_fragments", "negative",
}


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) \
        and math.isfinite(v)


def _jsonable(v):
    if isinstance(v, float) and not math.isfinite(v):
        return repr(v)
    return copy.deepcopy(v)


def _band(value, bands):
    """(label, phrase) for value in [0, 1] against (upper, label, phrase)."""
    for i, (upper, label, phrase) in enumerate(bands):
        if value < upper or (i == len(bands) - 1 and value <= upper):
            return label, phrase
    return bands[-1][1], bands[-1][2]


class _Compiler:
    def __init__(self):
        self.fragments = []
        self.unsupported = []

    def lose(self, source, value, reason, loss):
        self.unsupported.append({
            "source": source, "value": _jsonable(value),
            "reason": reason, "loss": loss,
        })

    def quantized(self, source, value, label, what):
        self.lose(source, value,
                  f"{what} {value} quantized to band {label}; "
                  "the exact value does not reach the model",
                  "quantized")

    def unit_value(self, source, value, what):
        """Validate a 0..1 number. Returns float or None (loss recorded)."""
        if not _is_number(value):
            self.lose(source, value,
                      f"{what} must be a number in 0..1", "dropped")
            return None
        v = float(value)
        if not 0.0 <= v <= 1.0:
            self.lose(source, value,
                      f"{what} {v} outside 0..1; not clamped, "
                      "fix the declaration", "dropped")
            return None
        return v

    # -- sections -----------------------------------------------------

    def character_weights(self, spec):
        if not isinstance(spec, dict):
            self.lose("character_weights", spec,
                      "must be an object {axis: 0..1}", "dropped")
            return
        for axis in sorted(spec, key=str):
            source = f"character_weights.{axis}"
            raw = spec[axis]
            if isinstance(raw, dict):  # {weight|value: n, ...}
                extra = sorted(set(raw) - {"weight", "value"}, key=str)
                for k in extra:
                    self.lose(f"{source}.{k}", raw[k],
                              "unknown character weight field", "dropped")
                raw = raw.get("weight", raw.get("value"))
            v = self.unit_value(source, raw, "character weight")
            if v is None:
                continue
            label, adverb = _band(v, _WEIGHT_BANDS)
            visuals = _AXIS_VISUALS.get(str(axis))
            if visuals is None:
                self.fragments.append(
                    f"{axis} 축이 {adverb} 드러남")
                self.lose(source, raw,
                          f"axis {axis!r} has no visual mapping; only "
                          "its intensity band was compiled", "partial")
            else:
                low, high = visuals
                # Mid band shows neither pole strongly.
                visual = low if v < 0.4 else high if v >= 0.6 else \
                    "어느 쪽으로도 치우치지 않은 중간 자세임"
                self.fragments.append(
                    f"{axis} 축: {visual} ({adverb})")
            self.quantized(source, raw, label, "character weight")

    def facs(self, spec):
        if not isinstance(spec, dict):
            self.lose("facs", spec,
                      "must be an object {AU number: A-E or 0..1}",
                      "dropped")
            return
        parsed = []  # (au_number, original_key, raw_intensity)
        for key in spec:
            m = re.fullmatch(r"(?:AU|au)?(\d+)", str(key).strip())
            if not m:
                self.lose(f"facs.{key}", spec[key],
                          "key is not an AU number", "dropped")
                continue
            parsed.append((int(m.group(1)), key, spec[key]))
        compiled = []
        for au, key, raw in sorted(parsed, key=lambda t: (t[0], str(t[1]))):
            source = f"facs.AU{au}"
            visual = _FACS_VISUALS.get(au)
            if visual is None:
                self.lose(source, raw,
                          f"AU{au} has no visual mapping in this "
                          "compiler", "dropped")
                continue
            if isinstance(raw, str) and raw.strip().upper() \
                    in _FACS_INTENSITY:
                adverb = _FACS_INTENSITY[raw.strip().upper()]
                self.fragments.append(f"얼굴: {visual} ({adverb})")
                compiled.append(au)
            elif _is_number(raw):
                v = self.unit_value(source, raw, "FACS intensity")
                if v is None:
                    continue
                if v == 0.0:
                    self.lose(source, raw,
                              "intensity 0 compiles to no fragment; "
                              "absence is not stated to the model",
                              "dropped")
                    continue
                letter = "ABCDE"[min(int(v * 5), 4)]
                self.fragments.append(
                    f"얼굴: {visual} ({_FACS_INTENSITY[letter]})")
                compiled.append(au)
                self.quantized(source, raw, f"intensity {letter}",
                               "FACS intensity")
            else:
                self.lose(source, raw,
                          "intensity must be A-E or a number in 0..1",
                          "dropped")
        if len(compiled) >= 2:
            self.lose("facs", [f"AU{au}" for au in compiled],
                      "AUs compiled one by one; their combination "
                      "(emotion reading, interaction) is not inferred",
                      "partial")

    def palette(self, spec):
        if not isinstance(spec, list):
            self.lose("palette", spec,
                      "must be a list of {hex, share}", "dropped")
            return
        shares = []
        for i, entry in enumerate(spec):
            source = f"palette[{i}]"
            if not isinstance(entry, dict):
                self.lose(source, entry,
                          "palette entry must be an object "
                          "{hex, share}", "dropped")
                continue
            for k in sorted(set(entry) - {"hex", "share", "name",
                                           "colorspace"}, key=str):
                self.lose(f"{source}.{k}", entry[k],
                          "unknown palette field", "dropped")
            hexv = entry.get("hex")
            name = entry.get("name")
            if hexv is not None and not (
                    isinstance(hexv, str)
                    and re.fullmatch(r"#[0-9A-Fa-f]{6}", hexv)):
                self.lose(f"{source}.hex", hexv,
                          "hex must be #RRGGBB (CSS Color 4, sRGB)",
                          "partial")
                hexv = None
            if hexv is None and not name:
                self.lose(source, entry,
                          "palette entry has neither hex nor name",
                          "dropped")
                continue
            label_color = f"{name}({hexv})" if name and hexv else \
                str(name or hexv)
            if hexv is None:
                self.lose(f"{source}.hex", None,
                          "name-only color; no hex reaches the model, "
                          "exact color is not pinned", "partial")
            colorspace = entry.get("colorspace", "srgb")
            if colorspace != "srgb":
                self.lose(f"{source}.colorspace", colorspace,
                          "prompt wording cannot pin a non-sRGB "
                          "colorspace; hex is passed as sRGB wording",
                          "partial")
            if "share" not in entry:
                self.fragments.append(f"{label_color} 색이 화면에 나타남")
                self.lose(f"{source}.share", None,
                          "no share declared; relative amount is not "
                          "compiled", "partial")
                continue
            v = self.unit_value(f"{source}.share", entry["share"],
                                "palette share")
            if v is None:
                continue
            shares.append(v)
            if v == 0.0:
                self.lose(f"{source}.share", entry["share"],
                          "share 0 compiles to no fragment; absence "
                          "is not stated to the model", "dropped")
                continue
            label, phrase = _band(v, _SHARE_BANDS)
            self.fragments.append(f"{label_color} 색이 {phrase}")
            self.quantized(f"{source}.share", entry["share"], label,
                           "palette share")
        if shares and abs(sum(shares) - 1.0) > 0.01:
            self.lose("palette", round(sum(shares), 6),
                      "shares do not sum to 1; compiled as declared, "
                      "not renormalized", "partial")

    def contact(self, spec):
        if not isinstance(spec, dict):
            self.lose("contact", spec, "must be an object", "dropped")
            return
        aliases = {"blade_param": "blade_param",
                   "contact_param": "blade_param",
                   "blade_position": "blade_param",
                   "penetration_m": "penetration_m",
                   "penetration": "penetration_m",
                   "outcome": "outcome"}
        seen = {}
        for k in sorted(spec, key=str):
            canon = aliases.get(k)
            if canon is None:
                self.lose(f"contact.{k}", spec[k],
                          "unknown contact field", "dropped")
            elif canon in seen:
                self.lose(f"contact.{k}", spec[k],
                          f"duplicate of contact.{seen[canon]}; "
                          "first value kept", "dropped")
            else:
                seen[canon] = k
        if "blade_param" in seen:
            raw = spec[seen["blade_param"]]
            v = self.unit_value("contact.blade_param", raw,
                                "blade contact parameter")
            if v is not None:
                label, phrase = _band(v, _BLADE_BANDS)
                self.fragments.append(f"두 칼날이 {phrase}")
                self.quantized("contact.blade_param", raw, label,
                               "blade contact parameter")
        if "penetration_m" in seen:
            raw = spec[seen["penetration_m"]]
            if not _is_number(raw) or float(raw) < 0:
                self.lose("contact.penetration_m", raw,
                          "penetration_m must be a number >= 0",
                          "dropped")
            elif float(raw) == 0.0:
                self.fragments.append(
                    "칼날이 몸을 관통하지 않고 막힘")
            else:
                v = float(raw)
                label, phrase = (
                    ("0-0.05m", "칼날이 얕게 파고듦") if v <= 0.05 else
                    ("0.05-0.2m", "칼날이 뚜렷이 파고듦") if v <= 0.2 else
                    ("0.2m+", "칼날이 깊이 관통함"))
                self.fragments.append(phrase)
                self.quantized("contact.penetration_m", raw, label,
                               "penetration depth (m)")
        if "outcome" in seen:
            raw = spec[seen["outcome"]]
            known = {"parried": "공격이 칼날에 막혀 빗나감",
                     "blocked": "공격이 막힘",
                     "hit": "공격이 몸에 닿음",
                     "hit_unblocked": "막히지 않은 공격이 몸에 닿음"}
            if raw in known:
                self.fragments.append(known[raw])
            else:
                self.lose("contact.outcome", raw,
                          "unknown contact outcome", "dropped")

    def formation(self, spec):
        if not isinstance(spec, dict):
            self.lose("formation", spec, "must be an object", "dropped")
            return
        for k in sorted(set(spec) - {"type", "members", "spacing_m",
                                      "spacing", "depth_m", "depth"},
                        key=str):
            self.lose(f"formation.{k}", spec[k],
                      "unknown formation field", "dropped")
        ftype = spec.get("type")
        members = spec.get("members")
        members_ok = isinstance(members, int) \
            and not isinstance(members, bool) and members >= 1
        if members is not None and not members_ok:
            self.lose("formation.members", members,
                      "members must be an integer >= 1", "dropped")
        visual = _FORMATION_VISUALS.get(ftype)
        if visual is not None:
            prefix = f"{members}명이 " if members_ok else ""
            self.fragments.append(f"{prefix}{visual}")
        elif ftype is not None:
            prefix = f"{members}명이 " if members_ok else ""
            self.fragments.append(f"{prefix}{ftype} 대형으로 섬")
            self.lose("formation.type", ftype,
                      "formation type has no visual mapping; the "
                      "name is passed through as-is", "partial")
        elif members_ok:
            self.fragments.append(f"{members}명이 대형으로 섬")
            self.lose("formation.type", None,
                      "no formation type declared", "partial")
        for field, what, bands in (
                ("spacing_m", "formation spacing (m)",
                 [(0.8, "0-0.8m", "서로 바짝 붙은 간격"),
                  (1.6, "0.8-1.6m", "팔을 뻗으면 닿을 간격"),
                  (float("inf"), "1.6m+", "넓게 벌어진 간격")]),
                ("depth_m", "formation depth (m)",
                 [(0.8, "0-0.8m", "앞뒤 간격이 좁음"),
                  (1.6, "0.8-1.6m", "앞뒤 간격이 보통임"),
                  (float("inf"), "1.6m+", "앞뒤 간격이 넓음")])):
            key = field if field in spec else field[:-2]
            if key not in spec:
                continue
            raw = spec[key]
            if not _is_number(raw) or float(raw) < 0:
                self.lose(f"formation.{field}", raw,
                          f"{what} must be a number >= 0", "dropped")
                continue
            label, phrase = _band(float(raw), bands)
            self.fragments.append(phrase)
            self.quantized(f"formation.{field}", raw, label, what)

    def performance(self, spec):
        """Emotion acting decomposed physically (3-layer prompt).

        Layer 1 global control, layer 2 shot timeline, layer 3 acting
        control per shot. Abstract emotion words are flagged partial:
        replace them with physical evidence (brow, mouth corner, jaw,
        breath). Forbidden conditions ("not yet") shape the emotion
        curve and compile verbatim as negative constraints. FACS is
        auxiliary only -- natural-language physical description first.
        Dialogue lines carry a state transition: pre-state, trigger
        word, emphasis, gaze/body, breath/pause, end state.
        """
        if not isinstance(spec, dict):
            self.lose("performance", spec, "must be an object", "dropped")
            return
        for k in sorted(set(spec) - {"global", "shots", "dialogue"},
                        key=str):
            self.lose(f"performance.{k}", spec[k],
                      "unknown performance field", "dropped")
        glob = spec.get("global")
        if glob is not None:
            if isinstance(glob, dict):
                parts = [f"{k}: {glob[k]}" for k in sorted(glob, key=str)
                         if isinstance(glob[k], (str, int, float))]
                for k in sorted(glob, key=str):
                    if not isinstance(glob[k], (str, int, float)):
                        self.lose(f"performance.global.{k}", glob[k],
                                  "global control value must be scalar",
                                  "dropped")
                if parts:
                    self.fragments.append(
                        "[전역 제어] " + ", ".join(parts))
            else:
                self.lose("performance.global", glob,
                          "must be an object {duration_s, aspect, "
                          "lighting, axis, appearance_lock}", "dropped")
        shots = spec.get("shots")
        if shots is not None:
            if not isinstance(shots, list):
                self.lose("performance.shots", shots,
                          "must be a list", "dropped")
            else:
                for i, shot in enumerate(shots):
                    self._perf_shot(i, shot)
        dialogue = spec.get("dialogue")
        if dialogue is not None:
            if not isinstance(dialogue, list):
                self.lose("performance.dialogue", dialogue,
                          "must be a list", "dropped")
            else:
                for i, line in enumerate(dialogue):
                    self._perf_dialogue(i, line)

    def _check_abstract(self, source, text):
        hits = [w for w in sorted(_ABSTRACT_EMOTIONS) if w in text]
        if hits:
            self.lose(source, text,
                      "abstract emotion word(s) " + ", ".join(hits) +
                      "; replace with physical evidence (brow, mouth "
                      "corner, jaw tension, held breath)", "partial")
        return hits

    def _perf_shot(self, i, shot):
        source = f"performance.shots[{i}]"
        if not isinstance(shot, dict):
            self.lose(source, shot, "shot must be an object", "dropped")
            return
        known = {"t_start", "t_end", "who", "shot", "physical",
                 "facs", "forbidden"}
        for k in sorted(set(shot) - known, key=str):
            self.lose(f"{source}.{k}", shot[k],
                      "unknown shot field", "dropped")
        t0, t1 = shot.get("t_start"), shot.get("t_end")
        if _is_number(t0) and _is_number(t1) and float(t1) > float(t0):
            when = f"{t0}–{t1}초"
        else:
            when = "시간 미지정"
            self.lose(source, {"t_start": t0, "t_end": t1},
                      "shot needs numeric t_start < t_end (seconds); "
                      "emotion timeline is per-second", "partial")
        head = f"[샷 타임라인 {when}]"
        if shot.get("who"):
            head += f" {shot['who']}"
        if shot.get("shot"):
            head += f", {shot['shot']}"
        self.fragments.append(head)
        physical = shot.get("physical")
        if isinstance(physical, list) and physical:
            for j, item in enumerate(physical):
                if isinstance(item, str) and item.strip():
                    self._check_abstract(f"{source}.physical[{j}]", item)
                    self.fragments.append(
                        f"[연기 제어 {when}] {item.strip()}")
                else:
                    self.lose(f"{source}.physical[{j}]", item,
                              "physical evidence must be a string",
                              "dropped")
        else:
            self.lose(f"{source}.physical", physical,
                      "no physical evidence declared; abstract "
                      "emotion alone does not compile to acting",
                      "partial")
        if "facs" in shot:
            before = len(self.fragments)
            self.facs(shot["facs"])
            # FACS is auxiliary: mark its fragments as such.
            for idx in range(before, len(self.fragments)):
                self.fragments[idx] = ("[연기 제어 보조 FACS] "
                                       + self.fragments[idx])
            if not (isinstance(physical, list) and physical):
                self.lose(f"{source}.facs", shot["facs"],
                          "FACS without natural-language physical "
                          "description; natural language first, "
                          "AU codes auxiliary", "partial")
        forbidden = shot.get("forbidden")
        if forbidden is not None:
            if isinstance(forbidden, list):
                for j, item in enumerate(forbidden):
                    if isinstance(item, str) and item.strip():
                        self.fragments.append(
                            f"[금지 조건 {when}] 아직 아님: "
                            f"{item.strip()}")
                    else:
                        self.lose(f"{source}.forbidden[{j}]", item,
                                  "forbidden condition must be a "
                                  "string", "dropped")
            else:
                self.lose(f"{source}.forbidden", forbidden,
                          "must be a list of strings", "dropped")

    def _perf_dialogue(self, i, line):
        source = f"performance.dialogue[{i}]"
        if not isinstance(line, dict):
            self.lose(source, line, "dialogue line must be an object",
                      "dropped")
            return
        fields = [("pre_state", "말하기 전"), ("trigger_word", "트리거"),
                  ("emphasis", "강조"), ("gaze_body", "시선·몸"),
                  ("breath_pause", "호흡·멈춤"),
                  ("end_state", "종료 상태")]
        for k in sorted(set(line) - {"line"} - {f for f, _ in fields},
                        key=str):
            self.lose(f"{source}.{k}", line[k],
                      "unknown dialogue field", "dropped")
        text = line.get("line")
        if not (isinstance(text, str) and text.strip()):
            self.lose(f"{source}.line", text,
                      "dialogue line text required", "dropped")
            return
        parts = []
        for field, label in fields:
            v = line.get(field)
            if isinstance(v, str) and v.strip():
                self._check_abstract(f"{source}.{field}", v)
                parts.append(f"{label}: {v.strip()}")
            else:
                self.lose(f"{source}.{field}", v,
                          "dialogue state transition field missing; "
                          "declare pre-state, trigger, emphasis, "
                          "gaze/body, breath/pause, end state",
                          "partial")
        frag = "[대사] \"" + text.strip() + "\""
        if parts:
            frag += " (" + " → ".join(parts) + ")"
        self.fragments.append(frag)


    def timing(self, spec):
        if not isinstance(spec, dict):
            self.lose("timing", spec, "must be an object", "dropped")
            return
        known = {"cadence", "anticipation_ms", "recovery_ms",
                 "strike_frames", "impact_hold_frames", "fps", "bpm",
                 "duration_s"}
        for k in sorted(set(spec) - known, key=str):
            self.lose(f"timing.{k}", spec[k],
                      "unknown timing field", "dropped")
        if "cadence" in spec:
            raw = spec["cadence"]
            m = re.fullmatch(r"(\d+)s?", str(raw).strip()) \
                if isinstance(raw, (int, str)) \
                and not isinstance(raw, bool) else None
            if not m or int(m.group(1)) < 1:
                self.lose("timing.cadence", raw,
                          "cadence must be 1, 2, 3... (frames per "
                          "drawing)", "dropped")
            else:
                n = int(m.group(1))
                phrase = {1: "매 프레임 이어지는 부드러운 움직임",
                          2: "2프레임마다 한 장씩 끊기는 움직임",
                          3: "3프레임마다 한 장씩 끊기는 움직임"}.get(n)
                if phrase is None:
                    phrase = f"{n}프레임마다 한 장씩 끊기는 움직임"
                    self.lose("timing.cadence", raw,
                              "cadence above 3s is outside the "
                              "declared 1s/2s/3s vocabulary; compiled "
                              "literally", "partial")
                self.fragments.append(phrase)
        for field, what, noun in (
                ("anticipation_ms", "anticipation (ms)", "예비 동작"),
                ("recovery_ms", "recovery (ms)", "회복 동작")):
            if field not in spec:
                continue
            raw = spec[field]
            if not _is_number(raw) or float(raw) < 0:
                self.lose(f"timing.{field}", raw,
                          f"{what} must be a number >= 0", "dropped")
                continue
            v = float(raw)
            if v == 0:
                self.fragments.append(f"{noun} 없이 바로 움직임")
                continue
            label, size = (("0-80ms", "아주 짧은") if v < 80 else
                           ("80-200ms", "짧은") if v < 200 else
                           ("200-400ms", "뚜렷한") if v < 400 else
                           ("400ms+", "긴"))
            self.fragments.append(f"{size} {noun} 뒤에 움직임")
            self.quantized(f"timing.{field}", raw, label, what)
        for field, phrase in (
                ("strike_frames", "타격 동작은 {n}프레임으로 빠르게 지나감"),
                ("impact_hold_frames",
                 "충돌 순간 화면이 {n}프레임 멈춰 있음")):
            if field not in spec:
                continue
            raw = spec[field]
            if not isinstance(raw, int) or isinstance(raw, bool) \
                    or raw < 0:
                self.lose(f"timing.{field}", raw,
                          f"{field} must be an integer >= 0",
                          "dropped")
            elif raw > 0:
                self.fragments.append(phrase.format(n=raw))
            else:
                self.lose(f"timing.{field}", raw,
                          "0 frames compiles to no fragment; absence "
                          "is not stated to the model", "dropped")
        if "bpm" in spec:
            raw = spec["bpm"]
            if _is_number(raw) and float(raw) > 0:
                bpm = int(raw) if float(raw).is_integer() else raw
                self.fragments.append(f"분당 {bpm}박의 리듬에 맞춘 움직임")
            else:
                self.lose("timing.bpm", raw,
                          "bpm must be a number > 0", "dropped")
        if "duration_s" in spec:
            raw = spec["duration_s"]
            if _is_number(raw) and float(raw) > 0:
                self.fragments.append(f"약 {raw}초 길이의 장면")
                self.lose("timing.duration_s", raw,
                          "prompt wording cannot enforce clip "
                          "duration; stated approximately", "partial")
            else:
                self.lose("timing.duration_s", raw,
                          "duration_s must be a number > 0", "dropped")
        if "fps" in spec:
            self.lose("timing.fps", spec["fps"],
                      "frame rate is a generation/export setting, "
                      "not prompt wording; not compiled", "dropped")


# --- timeline compile (2026-12-19, directingskill timeline-spec consumer) ---
# Three-way compile: generation prompt / composition timeline JSON /
# inspection checklist, plus a spec+critique pair template. The timeline
# JSON is for subtitle/title/beat composition only; it is not generation
# physics and does not replace previz. Declaration + loss record is the
# ceiling: no model-compliance guarantee. Flat primitive lists must not
# replace choreo DSL causality; this is a declaration layer above it.
_TIMELINE_AXES = ("subject", "scene", "motion", "spatial", "camera")
_TRANSITIONS = {"hard_cut", "match_cut", "action_cut", "j_cut", "l_cut",
                "dissolve", "whip_pan", "neutral_insert"}
_CAMERA_WORDS = ("카메라", "줌인", "줌아웃", "팬", "틸트", "돌리", "트래킹",
                 "zoom", "pan", "tilt", "dolly", "tracking")
_VAGUE_ADJECTIVES = {"웅장하게", "역동적으로", "멋지게", "cinematic",
                     "dynamic", "epic", "dramatic"}

# --- entity_time (2026-12-19, directingskill timeline-spec entity_time) ---
# Per-entity time rate + colour for one segment.  rate=0.0 (freeze) is
# allowed inside entity_time only; global speed_ramp keeps rate>0.
# rate > 1.0 is allowed (per-entity acceleration / relative speed, e.g.
# protagonist 1.5 while surrounding enemies react at 0.8-1.0).
_ENTITY_TIME_COLORS = ("full", "desaturated")
_ENTITY_TIME_KEYS = {"entity", "rate", "color", "release_on_contact"}
_TIME_STOP_WORDS = ("시간정지", "시간 정지", "time stop", "time-stop",
                    "time_stop")
# Physical evidence the model can picture.  Abstract "시간정지" alone is
# banned (lint); these sentences replace it.  Assumed prompt wording.
_TIME_STOP_EVIDENCE = (
    "공중에 떠 있던 물방울이 그대로 멈춰 있음",
    "머리카락과 옷자락이 흔들리지 않고 멈춰 있음",
    "입을 벌린 표정이 그대로 유지됨",
)
_SPEED_EVIDENCE = (
    "빠른 개체의 팔다리 궤적에는 잔상이 길게 끌림",
    "느린 개체는 같은 동작을 여러 프레임에 걸쳐 천천히 이어 감",
    "두 개체가 만나는 순간 빠른 쪽이 먼저 도달함",
)
_RELEASE_EVIDENCE = (
    "멈춰 있던 물방울·옷자락·사람들이 원래 속도로 한꺼번에 다시 움직이기 시작함",
)


def _rate_band(rate):
    """Quantized band (label, description) for an entity rate >= 0."""
    r = float(rate)
    if r == 0.0:
        return "0.0", "완전 정지"
    if r < 0.5:
        return "0.0-0.5", "아주 느린"
    if r < 0.99:
        return "0.5-1.0", "느린"
    if r <= 1.01:
        return "1.0", "정상"
    if r <= 1.5:
        return "1.0-1.5", "빠른"
    return "1.5+", "매우 빠른"


def _rate_word(rate):
    r = float(rate)
    if r == 0.0:
        return "정지"
    if r < 0.5:
        return "아주 느린"
    if r < 0.99:
        return "느린"
    if r <= 1.01:
        return "보통"
    if r <= 1.5:
        return "빠른"
    return "매우 빠른"


def _contact_records(state_diff):
    """Contact start/end records declared in state_diff.

    Accepted shapes:
      {"contacts": [{entity, with|contact_with, contact_start_s|start_s,
                     contact_end_s|end_s}, ...]}
      [{... same record ...}, ...]
      {entity: {with|contact_with, contact_start_s|start_s,
                contact_end_s|end_s}, ...}
    """
    recs = []

    def add_rec(rec, default_entity=None):
        if not isinstance(rec, dict):
            return
        other = rec.get("with", rec.get("contact_with"))
        start = rec.get("contact_start_s", rec.get("start_s"))
        end = rec.get("contact_end_s", rec.get("end_s"))
        if other is None and start is None and end is None:
            return
        recs.append({"entity": rec.get("entity", default_entity),
                     "with": other, "start": start, "end": end})

    if isinstance(state_diff, dict):
        contacts = state_diff.get("contacts")
        if isinstance(contacts, list):
            for rec in contacts:
                add_rec(rec)
        for key, val in state_diff.items():
            if key == "contacts":
                continue
            if isinstance(val, dict):
                add_rec(val, default_entity=key)
    elif isinstance(state_diff, list):
        for rec in state_diff:
            add_rec(rec)
    return recs


def _is_release_entries(entries):
    """True when every entry is a full-speed, full-colour release."""
    return bool(entries) and all(
        e["rate"] == 1.0 and e["color"] == "full"
        and not e["release_on_contact"] for e in entries)


def _parse_entity_time(seg, src, stage, t0, t1, timed, add, unsupported):
    """Validate one segment's entity_time; return normalized info or None.

    Rules: entity unique, 'others' wildcard at most once; rate a number
    >= 0 (rate=0 allowed here only, rate>1 acceleration allowed); color
    full|desaturated; release_on_contact target declared in this
    entity_time with rate 0.0 and contact start/end recorded in
    state_diff inside the segment.  Every declared rate is recorded in
    unsupported as quantized (exact per-entity rate does not reach the
    model).
    """
    et = seg.get("entity_time")
    if et is None:
        return None
    sev = "error" if stage == "execute" else "warning"
    if not isinstance(et, list) or not et:
        add("entity_time", False, "error",
            f"{src}.entity_time must be a non-empty list of objects")
        return {"entries": [], "invalid": True, "frozen": False,
                "frozen_explicit": [], "others_frozen": False,
                "entities": []}
    entries, seen, invalid = [], set(), False
    for j, raw in enumerate(et):
        esrc = f"{src}.entity_time[{j}]"
        if not isinstance(raw, dict):
            add("entity_time", False, "error", f"{esrc} must be an object")
            invalid = True
            continue
        entity = raw.get("entity")
        if not isinstance(entity, str) or not entity.strip():
            add("entity_time", False, "error",
                f"{esrc}.entity is required (non-empty string)")
            invalid = True
            continue
        entity = entity.strip()
        if entity in seen:
            add("entity_time_wildcard", False, "error",
                f"{esrc}: duplicate entity {entity!r} (entities unique, "
                "'others' wildcard at most once per segment)")
            invalid = True
            continue
        seen.add(entity)
        rate = raw.get("rate")
        if not _is_number(rate) or float(rate) < 0:
            add("entity_time_rate", False, "error",
                f"{esrc}.rate must be a number >= 0 (got {rate!r}); "
                "rate=0 is allowed only inside entity_time, negative is "
                "blocked (rate>1.0 acceleration is allowed)")
            invalid = True
            continue
        rate = float(rate)
        color = raw.get("color")
        if color not in _ENTITY_TIME_COLORS:
            add("entity_time_color", False, "error",
                f"{esrc}.color must be 'full' or 'desaturated' "
                f"(got {color!r})")
            invalid = True
            continue
        roc = raw.get("release_on_contact")
        roc = roc.strip() if isinstance(roc, str) and roc.strip() else None
        if "release_on_contact" in raw:
            if roc is None:
                add("entity_time_release_on_contact", False, "error",
                    f"{esrc}.release_on_contact must be an entity name")
                invalid = True
            elif roc == entity:
                add("entity_time_release_on_contact", False, "error",
                    f"{esrc}.release_on_contact cannot point at itself")
                invalid = True
            elif rate != 0.0:
                add("entity_time_release_on_contact", False, "error",
                    f"{esrc}: release_on_contact entry must declare rate "
                    "0.0 (it moves at 1.0 only while in contact)")
                invalid = True
        for k in sorted(set(raw) - _ENTITY_TIME_KEYS, key=str):
            unsupported.append({
                "source": f"{esrc}.{k}", "value": _jsonable(raw[k]),
                "reason": "unknown entity_time field; no compile rule",
                "loss": "dropped"})
        entries.append({"entity": entity, "rate": rate, "color": color,
                        "release_on_contact": roc, "index": j,
                        "source": esrc})
    # per-entity rate quantization loss (always recorded for declared rates)
    for e in entries:
        label, desc = _rate_band(e["rate"])
        unsupported.append({
            "source": f"{e['source']}.rate", "value": _jsonable(e["rate"]),
            "reason": f"entity rate {e['rate']:g} quantized to band {label} "
                      f"({desc}); the exact per-entity rate does not "
                      "reach the model",
            "loss": "quantized"})
        if e["release_on_contact"]:
            unsupported.append({
                "source": f"{e['source']}.release_on_contact",
                "value": e["release_on_contact"],
                "reason": "contact gating compiled as a sentence; exact "
                          "contact start/end seconds are not enforced "
                          "by the model",
                "loss": "partial"})
    # release_on_contact target + state_diff contact window
    names = {e["entity"] for e in entries if e["entity"] != "others"}
    recs = _contact_records(seg.get("state_diff"))
    for e in entries:
        target = e["release_on_contact"]
        if not target:
            continue
        ok_roc = True
        if target not in names:
            add("entity_time_release_on_contact", False, "error",
                f"{e['source']}: release_on_contact target {target!r} is "
                "not declared in this entity_time")
            ok_roc = False
        matches = [r for r in recs
                   if r["entity"] == e["entity"] and r["with"] == target]
        if not matches:
            add("entity_time_release_on_contact", False, "error",
                f"{e['source']}: state_diff must record the contact for "
                f"{e['entity']!r} with {target!r} (contacts: [{{entity, "
                "with, contact_start_s, contact_end_s}}])")
            ok_roc = False
        else:
            rec = matches[0]
            st, en = rec["start"], rec["end"]
            if not (_is_number(st) and _is_number(en)) \
                    or float(en) <= float(st):
                add("entity_time_release_on_contact", False, "error",
                    f"{e['source']}: contact_start_s/contact_end_s must be "
                    f"numbers with start < end (got {st!r}, {en!r})")
                ok_roc = False
            elif timed and not (float(t0) - 1e-6 <= float(st)
                                and float(en) <= float(t1) + 1e-6):
                add("entity_time_release_on_contact", False, "error",
                    f"{e['source']}: contact {st}-{en}s is outside the "
                    f"segment {t0}-{t1}s")
                ok_roc = False
            elif ok_roc:
                e["contact_start_s"] = float(st)
                e["contact_end_s"] = float(en)
        if ok_roc:
            add("entity_time_release_on_contact", True, "error",
                f"{e['source']} contact {e['contact_start_s']:g}–"
                f"{e['contact_end_s']:g}s with {target}")
    frozen_explicit = [e["entity"] for e in entries
                       if e["entity"] != "others"
                       and (e["rate"] == 0.0
                            or e["color"] == "desaturated")]
    others_frozen = any(e["entity"] == "others" and (
        e["rate"] == 0.0 or e["color"] == "desaturated") for e in entries)
    info = {"entries": entries, "invalid": invalid,
            "frozen": bool(frozen_explicit or others_frozen),
            "frozen_explicit": frozen_explicit,
            "others_frozen": others_frozen,
            "entities": [e["entity"] for e in entries]}
    if entries and not invalid:
        add("entity_time", True, sev, f"{src} {len(entries)} entities")
    return info


def _entity_time_fragments(info, label, seg, is_release):
    """Prompt fragments for one entity_time segment (repeated per segment)."""
    entries = info["entries"]
    if not entries:
        return []
    seg_evidence = seg.get("evidence")
    custom = ([str(x).strip() for x in seg_evidence
               if isinstance(x, str) and x.strip()]
              if isinstance(seg_evidence, list) else [])
    frags = []
    if is_release:
        ev = custom or list(_RELEASE_EVIDENCE)
        frags.append(f"{label} 모든 개체의 색이 원래대로 돌아오고, "
                     + "; ".join(ev)
                     + " (해제 순간, 동결 중 바뀐 배치가 한꺼번에 반영됨)")
        return frags
    movers = [e for e in entries if e["rate"] > 0
              and e["color"] == "full" and not e["release_on_contact"]]
    frozen_explicit = [e for e in entries
                       if e["entity"] != "others"
                       and (e["rate"] == 0.0
                            or e["color"] == "desaturated")]
    others_frozen = any(e["entity"] == "others" and (
        e["rate"] == 0.0 or e["color"] == "desaturated") for e in entries)
    if frozen_explicit or others_frozen:
        evidence = custom or list(_TIME_STOP_EVIDENCE)
        mover_names = [e["entity"] for e in movers]
        mover_set = {e["entity"] for e in movers}
        frozen_names = [e["entity"] for e in frozen_explicit
                        if e["entity"] not in mover_set]
        if mover_names and others_frozen:
            head = (f"{', '.join(mover_names)}만 컬러로 움직이고 "
                    "나머지는 회색으로 완전히 정지")
        elif mover_names and frozen_names:
            head = (f"{', '.join(mover_names)}만 컬러로 움직이고 "
                    f"{', '.join(frozen_names)}는 회색으로 완전히 정지")
        elif mover_names:
            head = (f"{', '.join(mover_names)}만 컬러로 움직이고 "
                    "나머지는 회색으로 완전히 정지")
        elif others_frozen:
            head = "모든 개체가 회색으로 완전히 정지"
        else:
            head = f"{', '.join(frozen_names)}는 회색으로 완전히 정지"
        frag = f"{label} {head} — " + "; ".join(evidence)
        notes = []
        for m in movers:
            if m["rate"] != 1.0:
                word = "빠른" if m["rate"] > 1.0 else "느린"
                notes.append(f"{m['entity']}은 일반보다 {word} "
                             f"{m['rate']:g}× 속도로 움직임")
        for e in entries:
            if not e["release_on_contact"]:
                continue
            window = ""
            if "contact_start_s" in e:
                window = (f" ({e['contact_start_s']:g}–"
                          f"{e['contact_end_s']:g}초)")
            notes.append(
                f"{e['entity']}은 {e['release_on_contact']}가 만지는 "
                "동안에만 컬러로 움직이고, 손을 떼면 그 자리에서 다시 "
                f"멈춰 회색으로 돌아감{window}")
        if notes:
            frag += ". " + ". ".join(notes)
        frags.append(frag)
        return frags
    # no freeze: per-entity relative speed (rate > 1.0 acceleration ok)
    rates = [e["rate"] for e in entries]
    if all(r == 1.0 for r in rates):
        if any(e["color"] != "full" for e in entries):
            evidence = custom or ["색이 원래대로 유지됨"]
            frags.append(f"{label} 모든 개체가 움직이며 색 유지 — "
                         + "; ".join(evidence))
        return frags
    distinct = sorted(set(rates))
    ev = custom or list(_SPEED_EVIDENCE)
    if len(distinct) == 1:
        r = distinct[0]
        word = "빠른" if r > 1.0 else "느린"
        frags.append(f"{label} 모든 개체가 일반보다 {word} {r:g}× 속도로 "
                     f"움직임 — " + "; ".join(ev))
        return frags
    fast_r, slow_r = distinct[-1], distinct[0]
    fast_names = [e["entity"] for e in entries if e["rate"] == fast_r]
    slow_names = [e["entity"] for e in entries if e["rate"] == slow_r]
    if len(distinct) == 2:
        head = (f"{', '.join(fast_names)}은 {_rate_word(fast_r)} "
                f"{fast_r:g}× 전투 속도로 움직이고, "
                f"{', '.join(slow_names)}은 눈에 띄게 느린 "
                f"{slow_r:g}× 속도로 반응함")
    else:
        parts = [f"{e['entity']}은 {_rate_word(e['rate'])} {e['rate']:g}× 속도"
                 for e in entries]
        head = ", ".join(parts) + "로 움직임(개체마다 시간율이 다름)"
    frags.append(f"{label} {head} — " + "; ".join(ev))
    return frags


# --- beat trim metadata (2026-12-20, harness principle 1) ----------------
# 4-reference-video analysis: do not stitch raw 8 s Flow clips; trim the
# effective beat (1.5-3.5 s) and assemble in post-edit.  Lengths are
# ASSUMED starting values, shared with Canvaslint beat_window rules.
BEAT_WINDOW_RECOMMENDED = (1.5, 3.5)
BEAT_WINDOW_WARN_BAND = (1.0, 4.0)
BEAT_WINDOW_HARD_BAND = (0.5, 8.0)
BEAT_WINDOW_DEFAULT_LEN = 2.5


def _bw_num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _validate_beat_window(raw, t0, t1, src):
    """Validate a declared segment ``beat_window``.

    Returns ``(start, end, meta, issues)`` where issues are
    ``(rule, severity, detail)`` tuples (rule = beat_window_*).
    """
    issues = []
    start = end = None
    if isinstance(raw, dict):
        start = _bw_num(raw.get("start_s", raw.get("start")))
        end = _bw_num(raw.get("end_s", raw.get("end")))
    elif isinstance(raw, (list, tuple)) and len(raw) == 2:
        start, end = _bw_num(raw[0]), _bw_num(raw[1])
    if start is None or end is None:
        issues.append(("beat_window_format", "error",
                       f"{src}.beat_window must be [start_s, end_s] or "
                       "{start_s, end_s} with finite numbers"))
        return None, None, None, issues
    if start < 0 or end <= start:
        issues.append(("beat_window_range", "error",
                       f"{src}.beat_window [{start:g}, {end:g}] needs "
                       "0 <= start_s < end_s"))
        return None, None, None, issues
    eps = 1e-6
    if start < t0 - eps or end > t1 + eps:
        issues.append(("beat_window_bounds", "error",
                       f"{src}.beat_window [{start:g}, {end:g}] must sit "
                       f"inside the segment {t0}-{t1}s"))
        return None, None, None, issues
    dur = end - start
    if dur < BEAT_WINDOW_HARD_BAND[0] or dur > BEAT_WINDOW_HARD_BAND[1]:
        issues.append(("beat_window_length", "error",
                       f"{src}.beat_window length {dur:.2f}s is outside the "
                       f"hard trim range {BEAT_WINDOW_HARD_BAND[0]:g}-"
                       f"{BEAT_WINDOW_HARD_BAND[1]:g}s (recommended effective "
                       f"beat {BEAT_WINDOW_RECOMMENDED[0]:g}-"
                       f"{BEAT_WINDOW_RECOMMENDED[1]:g}s)"))
    elif dur < BEAT_WINDOW_WARN_BAND[0] or dur > BEAT_WINDOW_WARN_BAND[1]:
        issues.append(("beat_window_length", "warning",
                       f"{src}.beat_window length {dur:.2f}s is outside the "
                       f"{BEAT_WINDOW_WARN_BAND[0]:g}-"
                       f"{BEAT_WINDOW_WARN_BAND[1]:g}s recommended band"))
    meta = {"start_s": round(start, 3), "end_s": round(end, 3),
            "duration_s": round(dur, 3),
            "clip_start_s": round(start - t0, 3),
            "clip_end_s": round(end - t0, 3),
            "source": "declared",
            "anchor_s": round((start + end) / 2.0, 3),
            "anchor_source": "declared",
            "in_recommended_band": bool(
                BEAT_WINDOW_RECOMMENDED[0] <= dur
                <= BEAT_WINDOW_RECOMMENDED[1])}
    return start, end, meta, issues


def _derive_beat_anchor(seg, t0, t1, extra_moves=None):
    """Core-action anchor time (absolute) + source label for a segment."""
    eps = 1e-6

    def clamp(value):
        return max(t0, min(t1, value))

    # 1. state_diff.contacts -> midpoint of the contact window
    sd = seg.get("state_diff") if isinstance(seg.get("state_diff"), dict) else None
    if sd:
        for c_i, c in enumerate(sd.get("contacts") or []):
            if not isinstance(c, dict):
                continue
            cs = _bw_num(c.get("contact_start_s", c.get("start_s")))
            ce = _bw_num(c.get("contact_end_s", c.get("end_s")))
            if cs is not None and ce is not None and ce > cs:
                return clamp((cs + ce) / 2.0), f"state_diff.contacts[{c_i}]"
            if cs is not None:
                return clamp(cs), f"state_diff.contacts[{c_i}].contact_start_s"
    # 2. blocking movements (segment or timeline-level) that fall in range
    moves = []
    blk = seg.get("blocking") if isinstance(seg.get("blocking"), dict) else None
    if blk:
        moves += list(blk.get("movements") or [])
    if extra_moves:
        moves += list(extra_moves)
    for m_i, mv in enumerate(moves):
        if not isinstance(mv, dict):
            continue
        ms, me = _bw_num(mv.get("t_start")), _bw_num(mv.get("t_end"))
        if ms is None or me is None or me <= ms:
            continue
        mid = (ms + me) / 2.0
        if t0 - eps <= mid <= t1 + eps:
            return clamp(mid), f"blocking.movements[{m_i}]"
    # 3. speed_ramp point with the lowest rate (slow-motion impact)
    ramp = seg.get("speed_ramp") or []
    if isinstance(ramp, list) and ramp:
        best = None
        for r_i, r in enumerate(ramp):
            if not isinstance(r, dict):
                continue
            rt, rr = _bw_num(r.get("t")), _bw_num(r.get("rate"))
            if rt is None or rr is None:
                continue
            if t0 - eps <= rt <= t1 + eps:
                if best is None or rr < best[1]:
                    best = (rt, rr, r_i)
        if best is not None:
            return clamp(best[0]), f"speed_ramp[{best[2]}].t"
    # 4. entity_time release_on_contact window inside state_diff (above);
    #    otherwise the segment centre.
    return (t0 + t1) / 2.0, "segment_center"


def _beat_window_meta(seg, t0, t1, src, add, extra_moves=None):
    """Declared or derived effective-beat window for one timed segment."""
    duration = t1 - t0
    if "beat_window" in seg and seg.get("beat_window") is not None:
        start, end, meta, issues = _validate_beat_window(
            seg.get("beat_window"), t0, t1, src)
        for rule, sev, detail in issues:
            add(rule, False, sev, detail)
        if meta is not None:
            add("beat_window", True, "error",
                f"{src} declared [{meta['start_s']:g}–{meta['end_s']:g}s] "
                f"({meta['duration_s']:.2f}s)")
        return meta
    if duration <= 0:
        return None
    length = min(duration, BEAT_WINDOW_DEFAULT_LEN)
    anchor, anchor_src = _derive_beat_anchor(seg, t0, t1, extra_moves)
    start = anchor - length / 2.0
    start = max(t0, min(start, t1 - length))
    end = start + length
    meta = {"start_s": round(start, 3), "end_s": round(end, 3),
            "duration_s": round(length, 3),
            "clip_start_s": round(start - t0, 3),
            "clip_end_s": round(end - t0, 3),
            "source": "derived",
            "anchor_s": round(anchor, 3),
            "anchor_source": anchor_src,
            "in_recommended_band": bool(
                BEAT_WINDOW_RECOMMENDED[0] <= length
                <= BEAT_WINDOW_RECOMMENDED[1]),
            "clamped_to_short_segment": bool(
                duration < BEAT_WINDOW_RECOMMENDED[0])}
    add("beat_window", True, "error",
        f"{src} derived [{meta['start_s']:g}–{meta['end_s']:g}s] "
        f"({meta['duration_s']:.2f}s, anchor {anchor_src})")
    return meta


def _action_blocking_module():
    """Load action_blocking by natural name (film-pipeline loads this module
    by file path, so its own directory may not be on sys.path)."""
    import os as _os
    import sys as _sys
    try:
        import action_blocking as _ab
    except ModuleNotFoundError:
        _here = _os.path.dirname(_os.path.abspath(__file__))
        if _here not in _sys.path:
            _sys.path.insert(0, _here)
        import action_blocking as _ab
    return _ab


def _motion_chain_module():
    """Load motion_chain by natural name (same path caveat as above)."""
    import os as _os
    import sys as _sys
    try:
        import motion_chain as _mc
    except ModuleNotFoundError:
        _here = _os.path.dirname(_os.path.abspath(__file__))
        if _here not in _sys.path:
            _sys.path.insert(0, _here)
        import motion_chain as _mc
    return _mc


def _blocking_text(segs):
    """Segment prose fed to the action-blocking prompt scan."""
    parts = []
    for seg in segs:
        if not isinstance(seg, dict):
            continue
        for axis in ("subject", "scene", "motion", "spatial"):
            val = seg.get(axis)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())
    return "\n".join(parts)


def _merge_blocking_result(blocking, lint, fragments, unsupported, stage):
    """Fold a blocking result's lint/compile/summary into timeline outputs."""
    sev = "error" if stage == "execute" else "warning"
    text_scan = blocking.get("text_lint")
    if text_scan:
        for item in text_scan.get("lint", []):
            # prompt-prose scan is heuristic: explore downgrades to warning
            item_sev = sev if item["severity"] == "error" else item["severity"]
            lint.append({"rule": item["rule"], "ok": item["ok"],
                         "severity": item_sev, "detail": item["detail"]})
    validate = blocking.get("validate")
    if validate:
        for item in validate.get("lint", []):
            lint.append({"rule": item["rule"], "ok": item["ok"],
                         "severity": item["severity"], "detail": item["detail"]})
    compile_res = blocking.get("compile")
    if compile_res:
        fragments.extend(compile_res.get("prompt_fragments") or [])
        unsupported.extend(compile_res.get("unsupported") or [])


def timeline_compile(spec):
    """Compile a timeline-spec dict three ways + lint.

    Input: {trace_id?, stage: explore|execute, segments: [{t_start, t_end,
    subject, scene, motion, spatial, camera{angle,height_m,lens_mm,
    focus_m,move}, speed_ramp[{t,rate}], entity_time[{entity, rate,
    color, release_on_contact?}], evidence?, transition, axis_cross?,
    state_diff?, subtitle?}]}. explore stage: missing axes are warnings;
    execute stage: errors. Returns timeline-compile/1 dict.

    entity_time (per-segment, 2026-12-19): rate=0.0 allowed only here
    (global speed_ramp keeps rate>0); rate >= 0, rate > 1.0 allowed for
    per-entity acceleration; 'others' wildcard; color full|desaturated;
    release_on_contact moves at 1.0 only while in contact (contact
    start/end recorded in state_diff); a frozen segment must be followed
    by a release segment boundary (every entity rate 1.0, color full).
    Abstract "시간정지" wording alone is linted; compiled prompt uses
    "X만 컬러로 움직이고 나머지는 회색으로 완전히 정지" + physical
    evidence. Every entity rate is recorded as a quantized loss.

    beat trim (2026-12-20, harness principle 1): every timed segment gets
    ``recommended_beat_window`` metadata — declared via seg["beat_window"]
    ([start_s, end_s] inside t_start..t_end) or derived (2.5 s default
    centred on the core-action anchor: state_diff contact window, blocking
    movement, slowest speed_ramp point, else segment centre).  Exposed on
    timeline_json.events[].recommended_beat_window and top-level
    ``recommended_beat_windows`` (with clip_start_s/clip_end_s relative to
    the segment/clip start for the post-edit trim).  Lengths 1.5-3.5 s are
    the recommended effective beat; 1.0-4.0 s warns, 0.5-8.0 s hard.
    """
    if not isinstance(spec, dict):
        raise TypeError("timeline spec must be a dict")
    stage = spec.get("stage", "execute")
    lint, unsupported, fragments, events, checklist = [], [], [], [], []

    def add(rule, ok, severity, detail):
        lint.append({"rule": rule, "ok": ok, "severity": severity,
                     "detail": detail})

    if stage not in ("explore", "execute"):
        add("stage", False, "error", f"unknown stage {stage!r}")
        stage = "execute"
    segs = spec.get("segments")
    if not isinstance(segs, list) or not segs:
        add("segments", False, "error", "segments must be a non-empty list")
        segs = []
    prev_end = None
    et_infos = {}
    prev_et_info = None
    beat_windows = []
    timeline_moves = []
    _tblk = spec.get("blocking") if isinstance(spec.get("blocking"), dict) else None
    if _tblk:
        timeline_moves = list(_tblk.get("movements") or [])
    for i, seg in enumerate(segs):
        src = f"timeline.segments[{i}]"
        if not isinstance(seg, dict):
            add("segment", False, "error", f"{src} must be an object")
            prev_et_info = None
            continue
        t0, t1 = seg.get("t_start"), seg.get("t_end")
        timed = _is_number(t0) and _is_number(t1) and t1 > t0
        add("segment_time", bool(timed), "error",
            f"{src} t {t0}-{t1}")
        if timed and prev_end is not None and t0 < prev_end:
            add("segment_overlap", False, "error",
                f"{src} starts {t0} before previous end {prev_end}")
        if timed:
            prev_end = t1
        for axis in _TIMELINE_AXES:
            present = axis in seg and seg[axis] not in (None, "", {})
            sev = "error" if stage == "execute" else "warning"
            add(f"axis_{axis}", bool(present), sev, f"{src}.{axis}")
            if not present:
                unsupported.append({"source": f"{src}.{axis}", "value": None,
                                    "reason": "axis not declared",
                                    "loss": "dropped"})
        motion = str(seg.get("motion", ""))
        camera = seg.get("camera") if isinstance(seg.get("camera"), dict) else {}
        if any(w in motion for w in _CAMERA_WORDS) and not camera.get("move"):
            add("subject_camera_confusion", False, "error",
                f"{src}.motion names camera movement but camera.move unset")
        for axis in ("subject", "scene", "motion", "spatial"):
            v = str(seg.get(axis, "")).strip()
            if v in _VAGUE_ADJECTIVES:
                add("vague_adjective", False, "error",
                    f"{src}.{axis} is adjective-only: {v}")
        if camera and not any(_is_number(camera.get(k)) for k in
                              ("height_m", "lens_mm", "focus_m")):
            add("camera_numeric", False,
                "error" if stage == "execute" else "warning",
                f"{src}.camera has no numeric field")
        trans = seg.get("transition")
        if trans is not None and trans not in _TRANSITIONS:
            add("transition_enum", False, "error", f"{src} {trans!r}")
        if seg.get("axis_cross") and trans != "neutral_insert":
            add("axis_cross", False, "error",
                f"{src} axis_cross without neutral_insert")
        ramp = seg.get("speed_ramp") or []
        if ramp:
            ok = all(isinstance(r, dict) and _is_number(r.get("t"))
                     and _is_number(r.get("rate")) and r["rate"] > 0
                     for r in ramp) and                 [r["t"] for r in ramp] == sorted(r["t"] for r in ramp)
            add("speed_ramp", bool(ok), "error", f"{src}.speed_ramp")
        et_info = _parse_entity_time(seg, src, stage, t0, t1, timed, add,
                                     unsupported)
        et_infos[i] = et_info
        for axis in ("subject", "scene", "motion", "spatial"):
            if any(w in str(seg.get(axis, "")).lower()
                   for w in _TIME_STOP_WORDS):
                add("abstract_time_stop", False,
                    "error" if stage == "execute" else "warning",
                    f"{src}.{axis} uses abstract time-stop wording; declare "
                    "entity_time and translate to physical evidence "
                    "(공중 물방울 고정, 머리카락·옷자락 정지, 표정 유지)")
                break
        if timed:
            label = f"[{t0}–{t1}초]"
            parts = [str(seg[a]) for a in ("subject", "scene", "motion",
                                           "spatial") if seg.get(a)]
            if camera.get("move"):
                parts.append(f"카메라 {camera['move']}")
            if parts:
                fragments.append(label + " " + ", ".join(parts))
            if et_info is not None and et_info["entries"]:
                is_release = bool(prev_et_info and prev_et_info.get("frozen")
                                  and _is_release_entries(et_info["entries"]))
                for efrag in _entity_time_fragments(et_info, label, seg,
                                                    is_release):
                    fragments.append(efrag)
            bw_meta = _beat_window_meta(seg, t0, t1, src, add,
                                        timeline_moves)
            if bw_meta is not None:
                beat_windows.append({"segment": i, "t_start": t0,
                                     "t_end": t1, **bw_meta})
            events.append({"t_start": t0, "t_end": t1,
                           "subtitle": seg.get("subtitle"),
                           "transition": trans,
                           "speed_ramp": _jsonable(ramp),
                           "entity_time": _jsonable(seg.get("entity_time")),
                           "state_diff": _jsonable(seg.get("state_diff")),
                           "recommended_beat_window": bw_meta})
            check_items = ["5축 유지", "축선", "상태 diff", "전환 종류",
                           "후편집 유효 비트 트림(1.5~3.5초)"]
            if et_info is not None:
                check_items.append("개체별 시간율(entity_time)")
                if et_info.get("frozen"):
                    check_items += ["동결 개체 미동(프레임 차분)",
                                    "주인공만 컬러(채도 분리)",
                                    "접촉 물건만 이동",
                                    "해제 첫 프레임 연속성"]
            checklist.append({"segment": i, "t_start": t0, "t_end": t1,
                              "check": check_items,
                              "human_eye": True})
        prev_et_info = et_info

    # ---- action blocking (2026-12-19): figure lock · unannounced move ·
    # reach · causation · off-hand · faction.  Prose scan over the segment
    # axes + optional structured `blocking` declaration.
    blocking_out = None
    blocking_decl = spec.get("blocking") if isinstance(spec.get("blocking"), dict) else None
    seg_text = _blocking_text(segs)
    if seg_text.strip() or blocking_decl is not None:
        ab = _action_blocking_module()
        text_scan = ab.lint_action_text(seg_text, declaration=blocking_decl)
        validate_res = compile_res = None
        if blocking_decl is not None:
            validate_res = ab.validate_blocking(blocking_decl)
            compile_res = ab.compile_blocking(blocking_decl)
        blocking_out = {"text_lint": text_scan, "validate": validate_res,
                        "compile": compile_res}
        _merge_blocking_result(blocking_out, lint, fragments, unsupported,
                               stage)
        if blocking_decl is not None:
            for entry in checklist:
                entry["check"].append("블로킹(레인·방향·접촉 거리·진영)")

    # entity_time release boundary: a frozen segment must be followed by a
    # release segment declaring every entity rate 1.0, color full at the
    # frozen segment's t_end boundary.
    for i in range(len(segs)):
        info = et_infos.get(i)
        if not info or not info.get("frozen"):
            continue
        src = f"timeline.segments[{i}]"
        nxt_seg = segs[i + 1] if i + 1 < len(segs) else None
        nxt = et_infos.get(i + 1)
        if not isinstance(nxt_seg, dict) or nxt is None or not nxt["entries"]:
            add("entity_time_release", False, "error",
                f"{src}.entity_time freezes entities but the next segment "
                "declares no release entity_time (all entities rate 1.0, "
                "color full at the segment boundary)")
            continue
        problems = []
        entries_n = nxt["entries"]
        t1f = segs[i].get("t_end")
        t0n = nxt_seg.get("t_start")
        if _is_number(t1f) and _is_number(t0n) \
                and abs(float(t0n) - float(t1f)) > 1e-6:
            problems.append(
                f"release segment must start at the frozen segment boundary "
                f"t_end={t1f} (got t_start={t0n})")
        not_released = [e["entity"] for e in entries_n
                        if not (e["rate"] == 1.0
                                and e["color"] == "full"
                                and not e["release_on_contact"])]
        if not_released:
            problems.append(
                "release segment must declare rate 1.0, color full for "
                f"every entity (not released: {not_released})")
        explicit_release = {e["entity"] for e in entries_n
                            if e["rate"] == 1.0
                            and e["color"] == "full"
                            and not e["release_on_contact"]}
        has_others_release = "others" in explicit_release
        if info["others_frozen"] and not has_others_release:
            problems.append(
                "'others' wildcard was frozen; release segment must declare "
                "others at rate 1.0, color full")
        need = set(info["entities"]) - {"others"}
        missing = [n for n in sorted(need)
                   if n not in explicit_release and not has_others_release]
        if missing:
            problems.append(
                f"release segment does not restore {missing} (declare them "
                "or 'others' at rate 1.0, color full)")
        if problems:
            add("entity_time_release", False, "error",
                f"{src}: " + "; ".join(problems))
        else:
            add("entity_time_release", True, "error",
                f"{src} released at t_end={t1f}s")

    errors = [x for x in lint if not x["ok"] and x["severity"] == "error"]
    out = {"schema": "timeline-compile/1", "stage": stage,
           "passed": not errors, "lint": lint,
           "errors": errors,
           "warnings": [x for x in lint if not x["ok"]
                        and x["severity"] == "warning"],
           "prompt_fragments": fragments,
           "timeline_json": {"schema": "composition-timeline/1",
                             "events": events,
                             "role": "subtitle/title/beat composition only; "
                                     "not generation physics, not previz"},
           "recommended_beat_windows": beat_windows,
           "checklist": checklist,
           "critique_pair": {"spec": _jsonable(spec), "critique": None,
                             "note": "fill critique after generation; pair "
                                     "is preference data, not a score"},
           "unsupported": unsupported,
           "limit": "declaration + loss record only; model compliance "
                    "not guaranteed"}
    if blocking_out is not None:
        out["blocking"] = blocking_out
    if "trace_id" in spec:
        out["trace_id"] = _jsonable(spec["trace_id"])
    return out


def compile_prompt(spec):
    """Compile a declaration dict into prompt fragments + loss record.

    Input keys: trace_id (passed through), subject (free text),
    character_weights {axis: 0..1}, facs {AU: "A".."E" | 0..1},
    palette [{hex, share, name?, colorspace?}],
    contact {blade_param 0..1, penetration_m, outcome?},
    formation {type, members, spacing_m?, depth_m?},
    timing {cadence, anticipation_ms, recovery_ms, strike_frames,
    impact_hold_frames, bpm, duration_s, fps},
    performance {global, shots[{t_start, t_end, who, shot,
    physical[], facs?, forbidden[]}], dialogue[{line, pre_state,
    trigger_word, emphasis, gaze_body, breath_pause, end_state}]},
    timeline {stage, segments:[...]} (three-way timeline compile),
    vector_layers {dial?, layers?, couplings?, reference_frame?} or
    {declaration, scene} (vector-layer compile with one reference frame),
    motion_chain {actions:[{name?, t_start?, t_end?, decompose?, chain?}]}
    (motion_chain.validate_motion_chain + compile_motion_chain),
    keyframe_loop {source?, steps?, keyframes?, fix_windows?, smoothing?}
    (motion_chain.validate_keyframe_loop + compile_keyframe_loop),
    extra_fragments [str] (verbatim), negative [str] (verbatim).
    Any other key is recorded in unsupported, never silently ignored.
    """
    if not isinstance(spec, dict):
        raise TypeError(f"spec must be a dict, got {type(spec).__name__}")
    c = _Compiler()
    subject = spec.get("subject")
    if subject is not None:
        if isinstance(subject, str) and subject.strip():
            c.fragments.append(subject.strip())
        else:
            c.lose("subject", subject,
                   "subject must be a non-empty string", "dropped")
    if "character_weights" in spec:
        c.character_weights(spec["character_weights"])
    if "facs" in spec:
        c.facs(spec["facs"])
    if "palette" in spec:
        c.palette(spec["palette"])
    if "contact" in spec:
        c.contact(spec["contact"])
    if "formation" in spec:
        c.formation(spec["formation"])
    if "timing" in spec:
        c.timing(spec["timing"])
    if "performance" in spec:
        c.performance(spec["performance"])
    timeline_result = None
    if "timeline" in spec:
        timeline_result = timeline_compile(spec["timeline"])
        c.fragments.extend(timeline_result["prompt_fragments"])
        c.unsupported.extend(timeline_result["unsupported"])
    vector_result = None
    blocking_result = None
    motion_result = None
    keyframe_result = None
    if "blocking" in spec:
        ab = _action_blocking_module()
        blocking_decl = spec["blocking"]
        if isinstance(blocking_decl, dict):
            validate_res = ab.validate_blocking(blocking_decl)
            compile_res = ab.compile_blocking(blocking_decl)
            c.fragments.extend(compile_res["prompt_fragments"])
            c.unsupported.extend(compile_res["unsupported"])
            blocking_result = {"validate": validate_res,
                               "compile": compile_res}
        else:
            c.lose("blocking", blocking_decl,
                   "blocking must be an object declaration", "dropped")
    if "motion_chain" in spec:
        mc = _motion_chain_module()
        motion_decl = spec["motion_chain"]
        if isinstance(motion_decl, dict):
            validate_res = mc.validate_motion_chain(motion_decl)
            compile_res = mc.compile_motion_chain(motion_decl)
            c.fragments.extend(compile_res["prompt_fragments"])
            c.unsupported.extend(compile_res["unsupported"])
            motion_result = {"validate": validate_res,
                             "compile": compile_res}
        else:
            c.lose("motion_chain", motion_decl,
                   "motion_chain must be an object declaration", "dropped")
    if "keyframe_loop" in spec:
        mc = _motion_chain_module()
        loop_decl = spec["keyframe_loop"]
        if isinstance(loop_decl, dict):
            validate_res = mc.validate_keyframe_loop(loop_decl)
            compile_res = mc.compile_keyframe_loop(loop_decl)
            c.fragments.extend(compile_res["prompt_fragments"])
            c.unsupported.extend(compile_res["unsupported"])
            keyframe_result = {"validate": validate_res,
                               "compile": compile_res}
        else:
            c.lose("keyframe_loop", loop_decl,
                   "keyframe_loop must be an object declaration", "dropped")
    if "vector_layers" in spec:
        # local import: works when loaded from the checkout (film-pipeline
        # loads this module by file path, so the module directory may not
        # be on sys.path).
        import os as _os
        import sys as _sys
        try:
            import vector_layers as _vector_layers
        except ModuleNotFoundError:
            _here = _os.path.dirname(_os.path.abspath(__file__))
            if _here not in _sys.path:
                _sys.path.insert(0, _here)
            import vector_layers as _vector_layers
        vl_spec = spec["vector_layers"]
        if isinstance(vl_spec, dict) and (
                "declaration" in vl_spec or "scene" in vl_spec):
            declaration = vl_spec.get("declaration") or {}
            scene = vl_spec.get("scene") or {}
        else:
            declaration, scene = vl_spec, {}
        vector_result = _vector_layers.compile_vector_prompt(declaration,
                                                             scene=scene)
        c.fragments.extend(vector_result["prompt_fragments"])
        c.unsupported.extend(vector_result["unsupported"])
    for field, prefix in (("extra_fragments", ""), ("negative", "피할 것: ")):
        if field not in spec:
            continue
        items = spec[field]
        if not isinstance(items, list):
            c.lose(field, items, "must be a list of strings", "dropped")
            continue
        for i, item in enumerate(items):
            if isinstance(item, str) and item.strip():
                c.fragments.append(prefix + item.strip())
            else:
                c.lose(f"{field}[{i}]", item,
                       "fragment must be a non-empty string", "dropped")
    for k in sorted(set(spec) - _KNOWN_TOP_KEYS, key=str):
        c.lose(str(k), spec[k],
               "unknown declaration key; no compile rule", "dropped")
    out = {"schema": SCHEMA, "prompt_fragments": c.fragments,
           "unsupported": c.unsupported}
    if timeline_result is not None:
        out["timeline_compile"] = timeline_result
    if vector_result is not None:
        out["vector_layer_compile"] = vector_result
    if blocking_result is not None:
        out["blocking_compile"] = blocking_result
    if motion_result is not None:
        out["motion_chain_compile"] = motion_result
    if keyframe_result is not None:
        out["keyframe_loop_compile"] = keyframe_result
    if "trace_id" in spec:
        out["trace_id"] = _jsonable(spec["trace_id"])
    return out


if __name__ == "__main__":  # tiny smoke demo, not a test
    import json
    print(json.dumps(compile_prompt({
        "trace_id": "trace/1:demo",
        "character_weights": {"confidence": 0.15, "aggression": 0.7},
        "facs": {"AU4": "C", "AU23": 0.6, "AU99": "B"},
        "palette": [{"hex": "#1A1A2E", "share": 0.6},
                    {"hex": "#C0392B", "share": 0.4}],
        "contact": {"blade_param": 0.5, "penetration_m": 0},
        "formation": {"type": "v_shape", "members": 5},
        "timing": {"cadence": "3s", "anticipation_ms": 160},
    }), ensure_ascii=False, indent=2))
