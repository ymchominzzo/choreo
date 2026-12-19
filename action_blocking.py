#!/usr/bin/env python3
"""action_blocking — 실사 액션 블로킹 린트·컴파일 (2026-12-19).

〈좀비 대량 학살전〉 4컷 실사 실패 포스트모템(`work/zombie_action/
postmortem_lessons.md`, 2026-12-19)의 6대 교정 원칙 + 진영(faction) 분리 +
사격 off-hand 고정을 선언 어휘·린트·컴파일로 옮긴 층이다. 생성기 밖의
선언·검사 층이며, 모델이 지시를 따르는지 보장하지 않는다.

두 가지 진입점:

1. ``validate_blocking(decl)`` — 구조화 선언 린트(verdict/1).
   ``decl`` (blocking 선언)::

       {"layout": "diagonal_3q",
        "cast": [{"id": "minsu", "faction": "ally", "lane": "left", "at": [-1.6, 0.2],
                  "facing": "outward", "weapon": "pistol",
                  "off_hand": "tucked at chest", "silhouette": "light gray shirt",
                  "colors": ["#C9C9C9"]},
                 {"id": "zombie_fl", "faction": "enemy", "zone": "foreground_left",
                  "silhouette": "dark gray ragged silhouette",
                  "colors": ["#1E1E1E"]}],
        "actions": [{"actor": "taeho", "verb": "kick", "target": "zombie_fl",
                     "range": "melee",
                     "contact": {"part": "sole -> chest", "distance_m": 0.8},
                     "causation": {"contact_part": "sole -> chest",
                                   "force_dir": "backward",
                                   "collapse": "flat on back"}},
                    {"actor": "minsu", "verb": "shoot", "target": "zombie_fl",
                     "range": "ranged", "off_hand": "tucked at chest",
                     "line": "over sujin's shoulder"}],
        "movements": [{"actor": "sujin", "kind": "lane_change",
                       "from": "right", "to": "center",
                       "t_start": 2.6, "t_end": 4.0, "path": "behind taeho"}]}

   Rules (severity error unless noted):

   - ``blocking_figure_lock``         cast 항목에 위치(lane/at 또는 zone/at)와
                                      facing 이 없음. 주연(ally)은 lane(left/
                                      center/right) 또는 at(x,z) + facing 필수.
   - ``blocking_lane_collision``      두 주연이 같은 레인에 있고 at 분리·이동
                                      선언이 없음.
   - ``blocking_layout_missing``      (warning) layout 미선언/비사선 — 3/4
                                      사선 깊이를 권장.
   - ``blocking_layout_plane_split``  layout 이 ``front=.., back=..`` 같은 2D
                                      앞뒤 평면 분할.
   - ``blocking_move_unannounced``    교차·등 뒤로 파고들기·위로 올라서기 등
                                      이동 action 이 movements 선언(경로·시각)에
                                      없음 (도구가 넘겨주지 않은 임의 이동 차단).
   - ``blocking_melee_range``         근접 action 의 contact 거리가 팔 닿는
                                      거리 0.5~1.0m 밖이거나 contact 미선언.
   - ``blocking_target_unknown``      action 대상이 cast 에 없음.
   - ``blocking_friendly_fire``       faction=ally → faction=ally 공격/사격/타격,
                                      ally facing 이 다른 ally, 등 뒤로 쏘는 사선.
                                      (faction 미선언 legacy 결투 씬은 통과.)
   - ``blocking_faction_contrast``    (error/warning) ally·enemy 공존 시 진영
                                      실루엣/색 분리가 없거나 겹침.
   - ``blocking_exaggeration_trigger``(warning) sparks·spinning brass casing·
                                      bright muzzle flash 등 과장 트리거 단어.
   - ``blocking_physics_causation``   넘어짐·밀림·낮춤 결과만 쓰고
                                      [접촉 부위 → 힘 방향 → 붕괴/회피 자세]
                                      3박자가 없음.
   - ``blocking_offhand_unpinned``    총기 사격에 off-hand 고정(two-handed
                                      pistol grip / off-hand tucked at chest/hip
                                      guard)이 없거나, 잡기와 사격을 한 동작에
                                      섞었거나, 대상 없는 허공 잡기.

2. ``lint_action_text(text, declaration=None)`` — 프롬프트 산문 스캔 린트.
   같은 원칙을 자유 텍스트(세그먼트 문장)에서 잡는다. 규칙 이름은
   ``blocking_prompt_weave`` / ``blocking_prompt_depth_plane`` /
   ``blocking_prompt_melee_range`` / ``blocking_prompt_friendly_fire`` /
   ``blocking_prompt_exaggeration`` / ``blocking_prompt_physics_causation`` /
   ``blocking_prompt_offhand``. 선언(declaration)이 movements 를 넘겨주면
   그 종류의 교차는 통과하고, cast off-hand 가 고정돼 있으면 off-hand 를
   통과시킨다.

``compile_blocking(decl)`` 은 선언을 영어 시각 문장 조각으로 번역한다
(``brief crisp muzzle pop`` / ``black liquid splash`` 같은 물리적 결과 어휘).
번역에서 버려진 것은 ``unsupported`` 에 ``dropped``/``partial`` 로 남는다.
"""

from __future__ import annotations

import math
import re

__all__ = [
    "validate_blocking", "lint_action_text", "compile_blocking",
    "LANES", "ENEMY_ZONES", "FACTIONS", "DIAGONAL_LAYOUTS",
    "MELEE_CONTACT_BAND", "OFF_HAND_PINS", "EXAGGERATION_TRIGGERS",
    "MOVE_KIND_ALIASES", "MELEE_VERBS", "RANGED_VERBS", "FIREARM_VERBS",
    "GRAPPLE_VERBS", "MOVEMENT_VERBS", "KNOCKDOWN_VERBS",
    "BLOCKING_RULES", "PROMPT_RULES",
]

# ------------------------------------------------------------------ vocab
LANES = ("left", "center", "right")
ENEMY_ZONES = (
    "foreground_left", "foreground_center", "foreground_right",
    "midground_left", "midground_center", "midground_right",
    "background",
)
FACTIONS = ("ally", "enemy")
_FACTION_ALIASES = {
    "ally": "ally", "allies": "ally", "hero": "ally", "heroes": "ally",
    "protagonist": "ally", "team": "ally", "아군": "ally",
    "enemy": "enemy", "enemies": "enemy", "hostile": "enemy",
    "hostiles": "enemy", "적군": "enemy",
}
DIAGONAL_LAYOUTS = (
    "diagonal_3q", "diagonal", "three_quarter", "three-quarter",
    "three_quarter_diagonal", "3q_diagonal", "3q", "diagonal_depth",
)
# Assumed arm-reach contact band for close action (postmortem rule 3):
# krav-maga / knife / elbow / kick only exist while the enemy is within
# arm's reach (0.5-1.0 m).  Assumption, not a measurement.
MELEE_CONTACT_BAND = (0.5, 1.0)

OFF_HAND_PINS = (
    "two-handed pistol grip", "two-handed grip", "two_handed_grip",
    "two-handed", "off-hand tucked at chest", "off-hand tucked at hip guard",
    "off-hand tucked at chest/hip guard", "off_hand_tucked_at_chest",
    "off_hand_tucked_at_hip_guard", "off hand tucked at chest",
    "off hand tucked at hip guard", "support-hand grip",
)
_PIN_NORM = {p.lower().replace("_", " ") for p in OFF_HAND_PINS}

MELEE_VERBS = {
    "punch", "elbow", "knee", "pommel", "shield_bash", "grapple",
    "wrist_twist", "wrist twist", "kick", "front_kick", "thrust", "slash",
    "cut", "chop", "stab", "headbutt", "clinch", "guard_cross", "shove",
    "shield shove", "strike", "greatsword_slash", "twin_blade_slash",
    "krav_maga", "krav maga",
}
RANGED_VERBS = {
    "shoot", "fire", "pistol", "pistol_shot", "gun", "revolver", "rifle",
    "rifle_shot", "snipe", "bow", "crossbow", "smg", "shotgun",
    "over_shoulder_shot", "covering_shot", "point_blank_shot",
}
FIREARM_VERBS = {
    "shoot", "fire", "pistol", "pistol_shot", "gun", "revolver", "rifle",
    "rifle_shot", "snipe", "smg", "shotgun", "over_shoulder_shot",
    "covering_shot", "point_blank_shot",
}
GRAPPLE_VERBS = {
    "grapple", "wrist_twist", "wrist twist", "grab", "catch", "clinch",
    "krav_maga", "krav maga",
}
# Movement that must be handed over by a declared movement (path + time).
MOVEMENT_VERBS = {
    "weave": "weave", "weaves": "weave", "weaving": "weave",
    "cross": "cross", "crosses": "cross", "crossing": "cross",
    "cross_behind": "cross_behind", "dart_behind": "dart_behind",
    "darts_behind": "dart_behind", "dart_past": "dart_behind",
    "step_over": "step_over", "steps_over": "step_over",
    "slide_between": "slide_between", "slides_between": "slide_between",
    "vault_over": "vault_over", "vaults_over": "vault_over",
    "pass_by": "pass_each_other", "pass_each_other": "pass_each_other",
    "lane_change": "lane_change",
}
MOVE_KIND_ALIASES = {
    "weave": {"weave", "cross", "lane_change"},
    "cross": {"cross", "lane_change", "cross_behind"},
    "cross_behind": {"cross_behind", "cross", "lane_change"},
    "dart_behind": {"dart_behind", "lane_change", "cross"},
    "step_over": {"step_over", "cross"},
    "slide_between": {"slide_between", "cross"},
    "vault_over": {"vault_over", "cross"},
    "pass_each_other": {"pass_each_other", "pass_by", "lane_change", "cross"},
    "lane_change": {"lane_change"},
}
KNOCKDOWN_VERBS = {
    "shove", "kick", "front_kick", "thrust", "slam", "punch", "elbow",
    "knee", "pommel", "shield_bash", "guard_cross", "ram", "tackle",
    "throw", "hurl", "fling", "shove_flat", "guard_cross_shove",
    "greatsword_slam",
}
RESULT_ONLY_EFFECTS = {
    "shove_flat", "hurled_backward", "drops_low", "flung_backward",
    "knocked_back", "ragdoll", "sends_flying",
}
_INWARD_FACING = {"inward", "ally", "toward_ally", "facing_ally", "center_ally"}
_BACKWARD_LINES = {
    "backward", "behind", "behind_self", "behind_himself", "behind_herself",
    "over_own_back", "back",
}

BLOCKING_RULES = (
    "blocking_figure_lock", "blocking_lane_collision", "blocking_layout_missing",
    "blocking_layout_plane_split", "blocking_move_unannounced",
    "blocking_melee_range", "blocking_target_unknown", "blocking_friendly_fire",
    "blocking_faction_contrast", "blocking_exaggeration_trigger",
    "blocking_physics_causation", "blocking_offhand_unpinned",
)
PROMPT_RULES = (
    "blocking_prompt_weave", "blocking_prompt_depth_plane",
    "blocking_prompt_melee_range", "blocking_prompt_friendly_fire",
    "blocking_prompt_exaggeration", "blocking_prompt_physics_causation",
    "blocking_prompt_offhand",
)

# -------------------------------------------------------- exaggeration
# Postmortem rule 4: delete these triggers.  (pattern, label, replacement)
EXAGGERATION_TRIGGERS = (
    (re.compile(r"\borange\s+sparks?\b", re.I), "orange sparks",
     "black liquid splash"),
    (re.compile(r"\bspin(?:ning|s)?\s+brass\s+casings?\b", re.I),
     "spinning brass casing", "remove the casing emphasis"),
    (re.compile(r"\bbrass\s+casings?\b", re.I), "brass casing",
     "remove the casing emphasis"),
    (re.compile(r"\bbright\s+muzzle\s+flash\b", re.I), "bright muzzle flash",
     "brief crisp muzzle pop"),
    (re.compile(r"\bmuzzle\s+flash\s+floods?\b", re.I),
     "muzzle flash floods the frame", "brief crisp muzzle pop"),
    (re.compile(r"\bmuzzle\s+flash\b", re.I), "muzzle flash",
     "brief crisp muzzle pop"),
    (re.compile(r"\bsparks?\b", re.I), "sparks", "black liquid splash"),
    (re.compile(r"\brolling\s+blast\b|\berupts?\s+(?:a|an)\s+(?:rolling\s+)?blast\b",
                re.I), "blast eruption", "black liquid splash"),
    (re.compile(r"\bcolossal\s+(?:diagonal\s+)?arc\b", re.I),
     "colossal arc", "keep weapon scale physical"),
    (re.compile(r"불꽃|스파크|회전하는\s*탄피|머즐\s*플래시|화염\s*폭발", re.I),
     "과장 이펙트", "black liquid splash / brief crisp muzzle pop"),
)

# ------------------------------------------------------------- text scan
_WEAVE_PATTERNS = (
    ("weave", re.compile(r"weav(?:e|es|ing)\s+past", re.I),
     "weaving past each other"),
    ("weave", re.compile(r"weav(?:e|es|ing)\s+(?:through|between)", re.I),
     "weaving through/between"),
    ("dart_behind", re.compile(r"\bdarts?\s+(?:past|behind)\b", re.I),
     "darts past/behind"),
    ("dart_behind", re.compile(r"\bdarting\s+(?:past|behind)\b", re.I),
     "darting past/behind"),
    ("step_over", re.compile(r"\bsteps?\s+over\b", re.I), "steps over"),
    ("step_over", re.compile(r"\bstepping\s+over\b", re.I), "stepping over"),
    ("cross_behind", re.compile(r"\bcross(?:es|ing)?\s+behind\b", re.I),
     "crosses behind"),
    ("pass_each_other", re.compile(r"\bpass(?:es|ing)?\s+each\s+other\b",
                                   re.I), "passing each other"),
    ("slide_between", re.compile(r"\bslid(?:e|es|ing)\s+(?:low\s+)?between\b",
                                 re.I), "slides between"),
    ("vault_over", re.compile(r"\bvaults?\s+over\b", re.I), "vaults over"),
    ("weave", re.compile(r"서로\s*교차|엇갈려\s*지나|스쳐\s*지나"), "서로 교차"),
    ("dart_behind", re.compile(r"등\s*뒤를\s*스(?:쳐|치)|등\s*뒤로\s*파고"),
     "등 뒤를 스침"),
    ("step_over", re.compile(r"위로\s*올라서"), "위로 올라서기"),
    ("slide_between", re.compile(r"다리\s*사이로|사이로\s*(?:파고들|미끄러)"),
     "사이로 파고들기"),
)

_DEPTH_PLANE_PATTERNS = (
    re.compile(r"\bfront\s*=\s*[^,;]+[,;]\s*back\s*=", re.I),
    re.compile(r"\bfront\s*/\s*back\s+(?:split|layer|rows?|planes?)\b", re.I),
    re.compile(r"\bfront\s+(?:row|layer)\b[^.;]{0,60}\bback\s+(?:row|layer)\b",
               re.I),
    re.compile(r"앞줄[^.]{0,40}뒷줄"),
    re.compile(r"앞\s*=\s*[^,]+,\s*뒤\s*="),
)

_MELEE_CUE = re.compile(
    r"\bkrav[\s-]*maga\b|\bwrist\s*twist\b|\btwists?\s+(?:\w+\s+){0,3}wrist\b|"
    r"\belbows?\b|\belbowed\b|\bknee\s+strike\b|\bkicks?\b|\bkicked\b|"
    r"\bkicking\b|\bpunches?\b|\bpunched\b|\bgrapples?\b|\bgrabbed\b|"
    r"\bstabs?\b|\bstabbed\b|\bthrusts?\b|\bslashes?\b|\bslashed\b|"
    r"\bcleaves?\b|\bshoves?\b|\bshoved\b|\bheadbutts?\b|"
    r"크라브\s*마가|손목\s*비틀|팔꿈치|무릎\s*타격|발차기|주먹|베기|찌르기|밀치",
    re.I)

_CONTACT_DECL_CUE = re.compile(
    r"(?:contact|distance|reach)\s*(?:distance)?\s*[:=]?\s*(?:0?\.[5-9]|1(?:\.0)?)|"
    r"\b(?:0?\.[5-9]|1(?:\.0)?)\s*m(?:etre|eter)?s?\b[^.;]{0,30}"
    r"\b(?:contact|touch|reach|apart|away)\b|"
    r"\bwithin\s+arm'?s\s+reach\b|\bat\s+arm'?s\s+length\b|"
    r"\bcontact\s+distance\b|접촉\s*거리|(?:0\.5|1(?:\.0)?)\s*m[^.]{0,20}접촉",
    re.I)

_SHOOT_CUE = re.compile(
    r"\b(?:fires?|firing|fired|shoots?|shooting|gunshots?|pistol\s+shot|"
    r"pistol\s+fire|point-blank\s+shot|covering\s+shot)\b|"
    r"사격|총을\s*쏘|총성|권총을?\s*발사", re.I)

_PIN_CUE = re.compile(
    r"two[\s-]*handed(?:\s+pistol)?\s+grip|\btwo[\s-]*handed\b|"
    r"off[\s-]*hand\s+(?:tucked|at|rests?|braced|pinned)|"
    r"off[\s-]*hand\s+(?:at|against)\s+(?:chest|hip|waist)|"
    r"support[\s-]*hand(?:\s+grip)?|weak[\s-]*hand|양손\s*그립|보조수|비무장\s*손",
    re.I)

_GRAPPLE_CUE = re.compile(
    r"krav[\s-]*maga|\bwrist\s*twist\b|\btwists?\s+(?:\w+\s+){0,3}wrist\b|"
    r"\bgrapples?\b|\bgrabs?\b|\bgrabbed\b|"
    r"\bcatches?\s+(?:\w+\s+){0,4}(?:wrist|arm|throat|neck)\b|"
    r"\bclinch(?:es|ed)?\b|크라브\s*마가|손목\s*비틀|멱살", re.I)

_FRIENDLY_FIRE_PATTERNS = (
    re.compile(r"\bfacing\s+each\s+other\b|\bface\s+each\s+other\b", re.I),
    re.compile(r"\b(?:sword|blade|knife|fist)\s+duel\b|\bblade\s+against\s+blade\b",
               re.I),
    re.compile(r"\bshoots?\s+(?:at\s+)?(?:his|her|their)\s+(?:own\s+)?"
               r"(?:ally|allies|teammate|partner|friend)s?\b", re.I),
    re.compile(r"\b(?:back|behind)\s+(?:his|her|own)\s+back\s+(?:shot|fire)\b",
               re.I),
    re.compile(r"마주\s*보(?:고|며)|칼을\s*맞부딪|결투", re.I),
)

_RESULT_ONLY_PATTERNS = (
    re.compile(r"\bshov(?:e|es|ed|ing)\b[^.;!?]{0,40}"
               r"\b(?:flat|back(?:ward)?|down|away)\b", re.I),
    re.compile(r"\bhurl(?:ed|s|ing)?\b[^.;!?]{0,25}\bback(?:ward)?\b", re.I),
    re.compile(r"\bflung\b[^.;!?]{0,25}\bback(?:ward)?\b", re.I),
    re.compile(r"\bragdoll(?:s|ed|ing)?\b", re.I),
    re.compile(r"\b(?:sends?|sent|sending)\b[^.;!?]{0,30}"
               r"\b(?:flat|flying|sprawling|sliding\s+across)\b", re.I),
    re.compile(r"\bdrops?\s+low\b|\bdropping\s+low\b|\bdropped\s+low\b", re.I),
    re.compile(r"\bknock(?:s|ed|ing)?\s+(?:flat|back(?:ward)?|down|off\s+\w+\s+feet)\b",
               re.I),
    re.compile(r"밀쳐\s*쓰러|뒤로\s*날려|낮게\s*숙여|엎어|튕겨\s*나가|주저앉"),
)
_CONTACT_PART_CUE = re.compile(
    r"\b(?:sole|boot|palm|fist|shoulder|heel|forearm|elbow|knee|wrist|chest|"
    r"ankle|hip|blade|guard|cross-?guard|knuckles?)\b|"
    r"발바닥|가슴|발목|손바닥|어깨|팔꿈치|무릎|칼날", re.I)
_FORCE_DIR_CUE = re.compile(
    r"(?:->|→)|\b(?:into|against|toward|towards|backward|backwards|downward|"
    r"forward|sideways|away|down)\b|뒤로|앞으로|아래로|쪽으로|향해", re.I)
_COLLAPSE_CUE = re.compile(
    r"\b(?:flat|sprawl|sprawling|collapse|collapsing|collapsed|prone|stumble|"
    r"stumbling|stagger|staggering|roll|rolling|fell|fall|falling|crouch|"
    r"crouching|crouched|duck|ducking|kneel|kneeling|slump\w*)\b|"
    r"엎어|쓰러|무너|주저앉|웅크|피하|숙하", re.I)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+")


# ------------------------------------------------------------- helpers
def _number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


def _faction(entry):
    raw = entry.get("faction") if isinstance(entry, dict) else None
    if raw is None:
        return None
    return _FACTION_ALIASES.get(str(raw).strip().lower(), str(raw).strip().lower())


def _norm_token(value):
    return re.sub(r"[\s_]+", " ", str(value).strip().lower())


def _pin_value(value):
    """Normalised off-hand pin string when ``value`` pins the off-hand.

    Canonical: 'two-handed pistol grip' / 'off-hand tucked at chest' /
    'off-hand tucked at hip guard' (underscores and case tolerated).
    """
    if value is None:
        return None
    norm = _norm_token(value)
    if norm in _PIN_NORM:
        return norm
    if re.search(r"two[\s-]*handed(?:\s+pistol)?\s+grip|^two[\s-]*handed$", norm):
        return norm
    if re.search(r"(?:off[\s-]*hand\s+)?tucked\s+(?:at|against)?\s*"
                 r"(?:chest|hip|waist)", norm):
        return norm
    return None


def _layout_norm(value):
    return re.sub(r"[\s-]+", "_", str(value).strip().lower()) if value is not None else ""


def _sentences(text):
    return [s.strip() for s in _SENTENCE_SPLIT.split(text or "") if s.strip()]


def _verdict(checks, extra=None, tool="action_blocking"):
    errors = [c for c in checks if not c["ok"] and c["severity"] == "error"]
    warnings = [c for c in checks if not c["ok"] and c["severity"] == "warning"]
    out = {"schema": "verdict/1", "tool": tool, "passed": not errors,
           "lint": checks, "errors": errors, "warnings": warnings}
    if extra:
        out.update(extra)
    return out


def _triggers_in(text):
    """Return [(span_start, label, replacement)] de-duplicated by span."""
    found = []
    taken = []
    for rx, label, repl in EXAGGERATION_TRIGGERS:
        for m in rx.finditer(text or ""):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            taken.append((m.start(), m.end()))
            found.append((m.start(), label, repl))
    found.sort(key=lambda item: item[0])
    return found


def _declared_move_kinds(declaration):
    kinds = set()
    if not isinstance(declaration, dict):
        return kinds
    for mv in declaration.get("movements") or []:
        if isinstance(mv, dict) and isinstance(mv.get("kind"), str):
            kinds.add(_norm_token(mv["kind"]).replace(" ", "_"))
    return kinds


def _declared_cast(declaration):
    if not isinstance(declaration, dict):
        return {}
    cast = {}
    for c in declaration.get("cast") or []:
        if isinstance(c, dict) and isinstance(c.get("id"), str):
            cast[c["id"]] = c
    return cast


def _cast_offhand_pinned(cast):
    for c in cast.values():
        if _faction(c) == "ally" and (_pin_value(c.get("off_hand"))
                                      or _pin_value(c.get("grip"))):
            return True
    return False


# ------------------------------------------------------- text prompt lint
def lint_action_text(text, declaration=None, cast_names=None):
    """Scan prompt prose against the action-blocking principles.

    Returns verdict/1 with rule names ``blocking_prompt_*``.  When a
    ``declaration`` is passed, its declared movements allow matching weave
    kinds and a pinned cast off-hand allows shooting.
    """
    text = str(text or "")
    checks = []

    def add(rule, ok, severity, detail):
        checks.append({"rule": rule, "ok": bool(ok), "severity": severity,
                       "detail": detail})

    sentences = _sentences(text)
    declared_kinds = _declared_move_kinds(declaration)
    cast = _declared_cast(declaration)
    names = [str(n) for n in (cast_names or []) if str(n).strip()]
    if not names:
        names = [n for n in cast if n]
    pinned = _cast_offhand_pinned(cast)

    # ---- 1. unannounced movement / crossing
    seen_kinds = {}
    for kind, rx, label in _WEAVE_PATTERNS:
        for m in rx.finditer(text):
            seen_kinds.setdefault(kind, (label, m.group(0)))
    for kind, (label, hit) in seen_kinds.items():
        allowed = MOVE_KIND_ALIASES.get(kind, {kind})
        if declared_kinds & allowed:
            add("blocking_prompt_weave", True, "error",
                f"{label} is declared as movement {sorted(declared_kinds & allowed)}")
        else:
            add("blocking_prompt_weave", False, "error",
                f"unannounced crossing/movement '{hit.strip()}' ({label}): "
                "declare the movement (kind, path, t_start/t_end) in "
                "blocking.movements, or keep each figure in its own lane — "
                "the tool did not hand over this movement")

    # ---- 2. 2D front/back plane split
    plane_hits = [m.group(0).strip() for rx in _DEPTH_PLANE_PATTERNS
                  for m in rx.finditer(text)]
    if plane_hits:
        add("blocking_prompt_depth_plane", False, "warning",
            f"2D front/back plane split wording '{plane_hits[0]}': use "
            "three-quarter diagonal depth — enemies press in from foreground/"
            "midground left·right and pour in from the background")
    else:
        add("blocking_prompt_depth_plane", True, "warning",
            "no 2D front/back plane split wording")

    # ---- 3. melee range
    melee_hits = [m.group(0).strip() for m in _MELEE_CUE.finditer(text)]
    has_contact = bool(_CONTACT_DECL_CUE.search(text))
    if melee_hits and not has_contact:
        add("blocking_prompt_melee_range", False, "warning",
            f"melee action '{melee_hits[0]}' without a declared contact "
            "distance: krav-maga / blade / kick only exist while the enemy is "
            "within arm's reach (0.5-1.0 m) — declare contact distance")
    else:
        add("blocking_prompt_melee_range", True, "warning",
            "melee range ok" if melee_hits
            else "no melee action wording")

    # ---- 4. friendly fire
    ff_hit = None
    for rx in _FRIENDLY_FIRE_PATTERNS:
        m = rx.search(text)
        if m:
            ff_hit = m.group(0).strip()
            break
    if ff_hit is None and names:
        name_alt = "|".join(re.escape(n) for n in names)
        m = re.search(r"\b(?:shoot|fire|aim|point)\w*\s+(?:at|toward|into)\s+"
                      r"(?:" + name_alt + r")\b", text, re.I)
        if m:
            ff_hit = m.group(0).strip()
    if ff_hit:
        add("blocking_prompt_friendly_fire", False, "warning",
            f"ally-facing / duel wording '{ff_hit}': heroes face outward only; "
            "no hero points a weapon at another hero (faction ally→ally)")
    else:
        add("blocking_prompt_friendly_fire", True, "warning",
            "no ally-facing / duel wording")

    # ---- 5. exaggeration triggers
    trig = _triggers_in(text)
    for _, label, repl in trig[:6]:
        add("blocking_prompt_exaggeration", False, "warning",
            f"exaggeration trigger '{label}': scale-breaking effect — replace "
            f"with '{repl}' (brief crisp muzzle pop / black liquid splash)")
    if not trig:
        add("blocking_prompt_exaggeration", True, "warning",
            "no exaggeration trigger wording")

    # ---- 6. physics causation 3-beat
    missing_triad = []
    for sent in sentences:
        hit = None
        for rx in _RESULT_ONLY_PATTERNS:
            m = rx.search(sent)
            if m:
                hit = m.group(0).strip()
                break
        if not hit:
            continue
        lacking = []
        if not _CONTACT_PART_CUE.search(sent):
            lacking.append("contact part")
        if not _FORCE_DIR_CUE.search(sent):
            lacking.append("force direction")
        if not _COLLAPSE_CUE.search(sent):
            lacking.append("collapse/avoid pose")
        if lacking:
            missing_triad.append((hit, lacking))
    for hit, lacking in missing_triad[:3]:
        add("blocking_prompt_physics_causation", False, "error",
            f"result-only action '{hit}' lacks {', '.join(lacking)}: write "
            "[contact part → force direction → collapse/avoid pose] so nobody "
            "falls without a cause")
    if not missing_triad:
        add("blocking_prompt_physics_causation", True, "error",
            "no result-only knockdown without the 3-beat triad")

    # ---- 7. off-hand pin / grapple+shoot mix / empty-hand grab
    pin_in_text = bool(_PIN_CUE.search(text))
    shoot_sents = [s for s in sentences if _SHOOT_CUE.search(s)]
    unpinned = [] if (pinned or pin_in_text) else shoot_sents[:2]
    for sent in unpinned:
        add("blocking_prompt_offhand", False, "error",
            "shooting sentence without an off-hand pin: name 'two-handed "
            "pistol grip' or 'off-hand tucked at chest/hip guard' — the "
            "free hand must not reach into empty air")
    mixed = []
    for sent in sentences:
        if _SHOOT_CUE.search(sent) and _GRAPPLE_CUE.search(sent):
            target_contact = re.search(
                r"\b(?:contact|within\s+arm|0?\.[5-9]\s*m|1(?:\.0)?\s*m|"
                r"its\s+(?:wrist|arm|throat|neck)|the\s+zombie'?s?\s+"
                r"(?:wrist|arm|throat|neck))\b", sent, re.I)
            if not target_contact:
                mixed.append(sent.strip()[:80])
    for snippet in mixed[:2]:
        add("blocking_prompt_offhand", False, "error",
            "grapple and shooting mixed in one sentence without a declared "
            f"contact target ('{snippet}'): split them — grapple only with a "
            "named target at 0.5-1.0 m, then a separate shooting sentence "
            "with the off-hand pinned")
    # grapple wording with no named target at all (catching empty air)
    empty_grab = []
    for sent in sentences:
        if _GRAPPLE_CUE.search(sent):
            m = re.search(r"\b(?:catches?|grabs?|grapples?|twists?)\s+"
                          r"(?:at\s+|on\s+|toward\s+)?"
                          r"(?:a|an|the|his|her|its)?\s*(\w+)", sent, re.I)
            if m and m.group(1).strip().lower() in {
                    "air", "nothing", "empty", "space", "hand", "fist"}:
                empty_grab.append(sent.strip()[:80])
    for snippet in empty_grab[:2]:
        add("blocking_prompt_offhand", False, "error",
            f"grapple against empty air ('{snippet}'): a grab needs a named "
            "contact target within 0.5-1.0 m")
    if not (unpinned or mixed or empty_grab):
        add("blocking_prompt_offhand", True, "error",
            "off-hand pinned / no grapple+shoot mix")

    return _verdict(checks, {
        "text_chars": len(text),
        "declared_movements": sorted(declared_kinds),
        "off_hand_pinned": bool(pinned or pin_in_text),
    }, tool="action_blocking_text")


# ----------------------------------------------------- structured validate
def validate_blocking(decl):
    """Validate a blocking declaration (see module docstring)."""
    checks = []

    def add(rule, ok, severity, detail):
        checks.append({"rule": rule, "ok": bool(ok), "severity": severity,
                       "detail": detail})

    if not isinstance(decl, dict):
        add("blocking_format", False, "error",
            "blocking declaration must be an object")
        return _verdict(checks, {"cast_count": 0, "action_count": 0,
                                 "movement_count": 0})

    cast = [c for c in (decl.get("cast") or []) if isinstance(c, dict)]
    cast_by_id = {c.get("id"): c for c in cast if isinstance(c.get("id"), str)}
    actions = [a for a in (decl.get("actions") or []) if isinstance(a, dict)]
    movements = [m for m in (decl.get("movements") or []) if isinstance(m, dict)]
    allies = [c for c in cast if _faction(c) == "ally"]
    enemies = [c for c in cast if _faction(c) == "enemy"]

    # ---- layout (3D diagonal depth vs 2D plane split)
    layout = decl.get("layout")
    layout_txt = _layout_norm(layout)
    if layout is None:
        add("blocking_layout_missing", False, "warning",
            "layout not declared: use three-quarter diagonal depth "
            "(diagonal_3q) with enemies in foreground/midground around the "
            "cast and more pouring in from the background")
    elif (("front" in layout_txt and "back" in layout_txt)
          or layout_txt in {
              "plane_split", "front_back", "two_planes", "two_layer",
              "front=back", "2d_layers", "flat_layers", "front_back_split"}):
        add("blocking_layout_plane_split", False, "error",
            f"layout '{layout}' is a 2D front/back plane split: use 3/4 "
            "diagonal depth — enemies press in from foreground and midground "
            "left/right and pour in from the background")
    elif layout_txt in {x.replace("-", "_") for x in DIAGONAL_LAYOUTS}:
        add("blocking_layout_missing", True, "warning",
            f"layout {layout} (3/4 diagonal depth)")
    else:
        add("blocking_layout_missing", False, "warning",
            f"layout '{layout}' is not a recognised 3/4 diagonal depth value "
            f"(known: {', '.join(DIAGONAL_LAYOUTS)})")

    # ---- figure lock: position (lane/at/zone) + facing
    locked_ok = True
    for i, c in enumerate(cast):
        cid = c.get("id") if isinstance(c.get("id"), str) else f"cast[{i}]"
        faction = _faction(c)
        has_lane = str(c.get("lane", "")).strip().lower() in LANES
        has_at = (isinstance(c.get("at"), (list, tuple)) and len(c["at"]) >= 2
                  and all(_number(v) for v in c["at"][:2]))
        has_zone = str(c.get("zone", "")).strip().lower() in ENEMY_ZONES
        if faction == "enemy":
            if not (has_zone or has_at):
                locked_ok = False
                add("blocking_figure_lock", False, "error",
                    f"cast '{cid}' (enemy) needs a zone "
                    f"({', '.join(ENEMY_ZONES)}) or at [x, z]")
        else:
            if not (has_lane or has_at):
                locked_ok = False
                add("blocking_figure_lock", False, "error",
                    f"cast '{cid}' needs a locked lane ({'/'.join(LANES)}) "
                    "or at [x, z] coordinates")
            facing = c.get("facing")
            facing_txt = str(facing).strip().lower() if facing is not None else ""
            if not facing_txt:
                locked_ok = False
                add("blocking_figure_lock", False, "error",
                    f"cast '{cid}' has no facing: lock it (outward / angle / "
                    "an enemy id) so the figure never turns toward another ally")
            elif facing_txt == str(c.get("id", "")).lower():
                locked_ok = False
                add("blocking_figure_lock", False, "error",
                    f"cast '{cid}' faces itself: lock facing outward / angle / "
                    "an enemy id")
            elif facing_txt in _INWARD_FACING or any(
                    facing_txt == a.get("id", "").lower() for a in allies
                    if a is not c):
                locked_ok = False
                add("blocking_friendly_fire", False, "error",
                    f"cast '{cid}' facing '{facing}': allies face outward at "
                    "enemies only — never toward another ally")
            elif (facing_txt in {"outward", "left", "right", "front", "back",
                                 "away"}
                  or facing_txt in cast_by_id
                  or re.fullmatch(r"[-+]?\d+(?:\.\d+)?|angle[:=][-+]?\d+(?:\.\d+)?",
                                  facing_txt)):
                pass  # outward / direction / enemy id / angle"
            else:
                locked_ok = False
                add("blocking_figure_lock", False, "error",
                    f"cast '{cid}' facing '{facing}' is not recognised "
                    "(outward / left / right / angle:<deg> / an id)")
            # firearm carrier should pin the off-hand up front
            weapon = _norm_token(c.get("weapon", ""))
            if any(w in weapon for w in ("pistol", "gun", "rifle", "revolver",
                                         "smg", "shotgun")):
                if not (_pin_value(c.get("off_hand")) or _pin_value(c.get("grip"))):
                    add("blocking_offhand_unpinned", False, "error",
                        f"cast '{cid}' carries '{weapon}' without an off-hand "
                        "pin: declare off_hand 'two-handed pistol grip' or "
                        "'off-hand tucked at chest/hip guard'")
    if locked_ok and cast:
        add("blocking_figure_lock", True, "error",
            f"{len(cast)} cast entries have locked position and facing")

    # ---- lane collision: two allies in the same lane with no at separation
    lane_users = {}
    for c in allies:
        lane = str(c.get("lane", "")).strip().lower()
        if lane in LANES:
            lane_users.setdefault(lane, []).append(c)
    collided = []
    for lane, users in lane_users.items():
        if len(users) < 2:
            continue
        separated = all(isinstance(u.get("at"), (list, tuple)) and len(u["at"]) >= 2
                        for u in users)
        ids = {str(u.get("id")) for u in users}
        moved = any(str(m.get("actor")) in ids and
                    str(m.get("kind", "")).lower() in {"lane_change", "cross"}
                    for m in movements)
        if not separated and not moved:
            collided.append((lane, sorted(ids)))
    for lane, ids in collided:
        add("blocking_lane_collision", False, "error",
            f"allies {ids} share the {lane} lane with no at [x, z] separation "
            "and no declared lane_change movement")
    if not collided:
        add("blocking_lane_collision", True, "error",
            "no ally shares a lane without separation")

    # ---- declared movements
    mv_ok = True
    for i, m in enumerate(movements):
        actor = str(m.get("actor", ""))
        kind = _norm_token(m.get("kind", "")).replace(" ", "_")
        t0, t1 = m.get("t_start"), m.get("t_end")
        path = str(m.get("path", "")).strip()
        problems = []
        if actor not in cast_by_id:
            problems.append(f"actor '{actor}' is not in cast")
        if not kind:
            problems.append("kind missing")
        if not path:
            problems.append("path missing")
        if not (_number(t0) and _number(t1) and float(t1) > float(t0)):
            problems.append("t_start/t_end must be numbers with t_start < t_end")
        if kind == "lane_change":
            if str(m.get("from", "")).lower() not in LANES or \
                    str(m.get("to", "")).lower() not in LANES:
                problems.append("lane_change needs from/to in left/center/right")
        if problems:
            mv_ok = False
            add("blocking_move_unannounced", False, "error",
                f"movements[{i}] ({actor or '?'} {kind or '?'}): "
                + "; ".join(problems))
    if movements and mv_ok:
        add("blocking_move_unannounced", True, "error",
            f"{len(movements)} declared movements carry path and time window")

    # ---- actions
    declared_move_kinds = {_norm_token(m.get("kind", "")).replace(" ", "_")
                           for m in movements if isinstance(m, dict)}
    moves_by_actor = {}
    for m in movements:
        if isinstance(m, dict):
            moves_by_actor.setdefault(str(m.get("actor")), set()).add(
                _norm_token(m.get("kind", "")).replace(" ", "_"))

    def _verb_tokens(v_key, v_norm):
        raw = v_key.replace("-", "_")
        toks = set(raw.split("_")) | set(raw.replace("_", " ").split())
        toks |= set(v_norm.split("_"))
        return {t for t in toks if t}

    for i, a in enumerate(actions):
        actor = str(a.get("actor", ""))
        verb_raw = str(a.get("verb", "")).strip()
        verb = _norm_token(verb_raw).replace(" ", "_")
        verb_key = verb_raw.strip().lower().replace("-", "_")
        toks = _verb_tokens(verb_key, verb)
        target = a.get("target")
        tag = f"actions[{i}] {actor or '?'} {verb_raw or '?'}"
        src = cast_by_id.get(actor)
        tgt = cast_by_id.get(str(target)) if target is not None else None

        if src is None:
            add("blocking_target_unknown", False, "error",
                f"{tag}: actor '{actor}' is not in cast")
        if target is None:
            # ranged without a target can't prove a clear line of fire
            if verb in RANGED_VERBS or verb_key in RANGED_VERBS:
                add("blocking_friendly_fire", False, "error",
                    f"{tag}: ranged action has no target — shooting is allowed "
                    "only at an enemy beyond a clear line")
            else:
                add("blocking_target_unknown", False, "error",
                    f"{tag}: target missing")
        elif tgt is None:
            add("blocking_target_unknown", False, "error",
                f"{tag}: target '{target}' is not in cast")

        # ally -> ally targeting (only when factions are declared)
        if src is not None and tgt is not None and tgt is not src:
            if _faction(src) == "ally" and _faction(tgt) == "ally":
                add("blocking_friendly_fire", False, "error",
                    f"{tag}: ally '{actor}' targets ally '{target}' — allies "
                    "attack enemies outward only")
        if src is not None and tgt is src:
            add("blocking_friendly_fire", False, "error",
                f"{tag}: actor targets itself")
        line = str(a.get("line", "")).strip().lower()
        if line in _BACKWARD_LINES:
            add("blocking_friendly_fire", False, "error",
                f"{tag}: line '{line}' fires over the shooter's own back — "
                "shoot only past a clear line at enemies")

        # movement handed over by declarations (per actor)?
        mv_kind = MOVEMENT_VERBS.get(verb_key) or MOVEMENT_VERBS.get(verb)
        if mv_kind is not None:
            allowed = MOVE_KIND_ALIASES.get(mv_kind, {mv_kind})
            actor_moves = moves_by_actor.get(actor, set())
            if not (actor_moves & allowed):
                add("blocking_move_unannounced", False, "error",
                    f"{tag}: movement '{verb_raw}' is not declared in "
                    "movements (kind, path, t_start/t_end) for this actor — "
                    "the tool did not hand over this crossing")
            continue  # movement verb, not a combat reach check

        # melee / close contact range
        is_firearm = (verb in FIREARM_VERBS or verb_key in FIREARM_VERBS
                      or bool(toks & {"shoot", "shooting", "fire", "firing",
                                      "pistol", "gun", "shot", "rifle",
                                      "revolver", "smg", "shotgun"}))
        is_melee = (verb in MELEE_VERBS or verb_key in MELEE_VERBS
                    or bool(toks & {"punch", "elbow", "knee", "kick", "thrust",
                                    "slash", "stab", "krav", "grapple",
                                    "shove", "strike", "slam", "cleave"})
                    or str(a.get("range", "")).lower() == "melee")
        is_ranged = (verb in RANGED_VERBS or verb_key in RANGED_VERBS
                     or is_firearm
                     or str(a.get("range", "")).lower() == "ranged")
        if is_melee and not is_ranged:
            contact = a.get("contact")
            problems = []
            if not isinstance(contact, dict):
                problems.append("contact {part, distance_m} missing")
            else:
                dist = contact.get("distance_m")
                if not _number(dist):
                    problems.append("contact.distance_m missing")
                elif not (MELEE_CONTACT_BAND[0] - 1e-9 <= float(dist)
                          <= MELEE_CONTACT_BAND[1] + 1e-9):
                    problems.append(
                        f"contact.distance_m {dist} outside the arm-reach band "
                        f"{MELEE_CONTACT_BAND[0]}-{MELEE_CONTACT_BAND[1]} m")
                if not str(contact.get("part", "")).strip():
                    problems.append("contact.part missing")
            if problems:
                add("blocking_melee_range", False, "error",
                    f"{tag}: " + "; ".join(problems))
            else:
                add("blocking_melee_range", True, "error",
                    f"{tag}: contact at {contact['distance_m']} m "
                    f"({contact.get('part')})")

        # grapple: needs a real contact target (no empty-air grabbing)
        is_grapple = (verb in GRAPPLE_VERBS or verb_key in GRAPPLE_VERBS
                      or bool(toks & {"grapple", "grab", "catch", "clinch",
                                      "wrist", "krav"}))
        if is_grapple:
            contact = a.get("contact") if isinstance(a.get("contact"), dict) else {}
            dist = contact.get("distance_m")
            if tgt is None or not _number(dist):
                add("blocking_offhand_unpinned", False, "error",
                    f"{tag}: grapple needs a named target at 0.5-1.0 m — no "
                    "grabbing empty air")

        # shooting: off-hand pin + no grapple/shoot mix in one action
        if is_firearm or verb in FIREARM_VERBS or verb_key in FIREARM_VERBS:
            off = _pin_value(a.get("off_hand")) or _pin_value(a.get("grip"))
            if off is None and src is not None:
                off = _pin_value(src.get("off_hand")) or _pin_value(src.get("grip"))
            if off is None:
                add("blocking_offhand_unpinned", False, "error",
                    f"{tag}: gun shot without an off-hand pin — declare "
                    "'two-handed pistol grip' or 'off-hand tucked at chest/hip "
                    "guard'")
            else:
                add("blocking_offhand_unpinned", True, "error",
                    f"{tag}: off-hand pinned ({off})")
            if is_grapple or "wrist_twist" in verb_key or "krav" in verb_key \
                    or ("wrist" in verb_key and "twist" in verb_key):
                add("blocking_offhand_unpinned", False, "error",
                    f"{tag}: grapple and shooting are mixed in one action — "
                    "split them into a grapple action (named target at 0.5-1.0 "
                    "m) and a separate shoot action")

        # physics causation 3-beat
        effect = _norm_token(a.get("effect", a.get("result", ""))).replace(" ", "_")
        is_knock = (verb in KNOCKDOWN_VERBS or verb_key in KNOCKDOWN_VERBS
                    or effect in RESULT_ONLY_EFFECTS)
        if is_knock:
            caus = a.get("causation")
            contact = a.get("contact") if isinstance(a.get("contact"), dict) else {}
            contact_part = ""
            force_dir = ""
            collapse = ""
            if isinstance(caus, dict):
                contact_part = str(caus.get("contact_part")
                                   or caus.get("contact") or "").strip()
                force_dir = str(caus.get("force_dir") or caus.get("force")
                                or caus.get("direction") or "").strip()
                collapse = str(caus.get("collapse") or caus.get("pose")
                               or caus.get("collapse_pose") or "").strip()
            if not contact_part:
                contact_part = str(contact.get("part", "")).strip()
            lacking = []
            if not contact_part:
                lacking.append("contact part")
            if not force_dir:
                lacking.append("force direction")
            if not collapse:
                lacking.append("collapse/avoid pose")
            if lacking:
                add("blocking_physics_causation", False, "error",
                    f"{tag}: knockdown/push result without "
                    f"{', '.join(lacking)} — write the 3-beat triad "
                    "[contact part → force direction → collapse/avoid pose]")
            else:
                add("blocking_physics_causation", True, "error",
                    f"{tag}: causation {contact_part} -> {force_dir} -> "
                    f"{collapse}")

    # ---- faction contrast (only when both factions are present)
    contrast = {"checked": False, "ally_count": len(allies),
                "enemy_count": len(enemies), "ok": None}
    if allies and enemies:
        contrast["checked"] = True
        ok = True
        for label, group in (("ally", allies), ("enemy", enemies)):
            sil = [str(c.get("silhouette") or c.get("outfit") or "").strip()
                   for c in group]
            if not any(sil):
                ok = False
                add("blocking_faction_contrast", False, "warning",
                    f"faction '{label}' has no silhouette/outfit declaration: "
                    "state the visual split (brightness, clothing, silhouette) "
                    "between allies and enemies so clones/friendly fire do not "
                    "happen")
            else:
                add("blocking_faction_contrast", True, "warning",
                    f"faction '{label}' silhouette: {sil[0][:60]}")
        ally_sil = {str(c.get("silhouette") or "").strip().lower()
                    for c in allies if str(c.get("silhouette") or "").strip()}
        enemy_sil = {str(c.get("silhouette") or "").strip().lower()
                     for c in enemies if str(c.get("silhouette") or "").strip()}
        shared_sil = ally_sil & enemy_sil
        if shared_sil:
            ok = False
            add("blocking_faction_contrast", False, "error",
                f"ally and enemy share silhouette/outfit '{sorted(shared_sil)[0]}': "
                "separate the factions (bright allies vs dark ragged enemy "
                "silhouettes)")
        ally_colors = {str(x).strip().lower() for c in allies
                       for x in (c.get("colors") or []) if str(x).strip()}
        enemy_colors = {str(x).strip().lower() for c in enemies
                        for x in (c.get("colors") or []) if str(x).strip()}
        shared_colors = ally_colors & enemy_colors
        if shared_colors:
            ok = False
            add("blocking_faction_contrast", False, "error",
                f"ally and enemy share colour {sorted(shared_colors)[0]}: "
                "factions must differ in colour/brightness so a viewer can "
                "tell ally from enemy at a glance")
        contrast["ok"] = ok

    # ---- exaggeration triggers anywhere in the declaration text
    flat = _flatten_strings(decl)
    trig = _triggers_in(flat)
    for _, label, repl in trig[:6]:
        add("blocking_exaggeration_trigger", False, "warning",
            f"exaggeration trigger '{label}' in the blocking declaration: "
            f"replace with '{repl}'")

    return _verdict(checks, {
        "cast_count": len(cast), "action_count": len(actions),
        "movement_count": len(movements), "faction_contrast": contrast,
    })


def _flatten_strings(obj):
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return " ".join(_flatten_strings(v) for v in obj.values())
    if isinstance(obj, (list, tuple)):
        return " ".join(_flatten_strings(v) for v in obj)
    return ""


# ------------------------------------------------------------- compile
_LAYOUT_FRAGMENT = (
    "blocking layout (3D diagonal depth): three-quarter diagonal staging — "
    "each survivor holds their own lane facing outward at the surrounding "
    "enemies; enemies press in from the foreground left and right and the "
    "midground left and right, and more pour in from the background; "
    "never a flat front-row/back-row split"
)
_VOCAB_FRAGMENT = (
    "effect vocabulary (locked): compact 9mm pistol with a brief crisp "
    "muzzle pop; every hit throws a black liquid splash — no sparks, no "
    "spinning brass casing, no muzzle-flash flood"
)


def compile_blocking(decl):
    """Compile a blocking declaration into English prompt fragments."""
    if not isinstance(decl, dict):
        raise TypeError("blocking declaration must be a dict")
    fragments, unsupported = [], []
    cast = [c for c in (decl.get("cast") or []) if isinstance(c, dict)]
    cast_ids = {str(c.get("id")) for c in cast if c.get("id") is not None}
    allies = [c for c in cast if _faction(c) == "ally"]
    enemies = [c for c in cast if _faction(c) == "enemy"]
    actions = [a for a in (decl.get("actions") or []) if isinstance(a, dict)]
    movements = [m for m in (decl.get("movements") or []) if isinstance(m, dict)]

    layout_txt = _layout_norm(decl.get("layout"))
    if not layout_txt or layout_txt in {
            x.replace("-", "_") for x in DIAGONAL_LAYOUTS}:
        fragments.append(_LAYOUT_FRAGMENT)
    else:
        unsupported.append({
            "source": "blocking.layout", "value": decl.get("layout"),
            "reason": "layout is not a 3/4 diagonal depth value; the 3D "
                      "diagonal staging fragment was not emitted",
            "loss": "dropped"})

    # ---- cast lock lines
    for c in allies:
        cid = str(c.get("id") or "?")
        pos = []
        if str(c.get("lane", "")).strip():
            pos.append(f"{c['lane']} lane")
        if isinstance(c.get("at"), (list, tuple)) and len(c["at"]) >= 2:
            pos.append(f"at x={c['at'][0]}m z={c['at'][1]}m")
        weapon = str(c.get("weapon") or "").strip()
        off = c.get("off_hand") or c.get("grip")
        pin = ""
        if _pin_value(off):
            pin = f", {str(off).strip()}"
        elif weapon:
            pin = ""
        if pin and any(w in _norm_token(weapon) for w in
                       ("pistol", "gun", "rifle", "revolver", "smg", "shotgun")):
            pin = f", off-hand locked ({str(off).strip()})"
        sil = str(c.get("silhouette") or "").strip()
        sil_txt = f", {sil}" if sil else ""
        fragments.append(
            f"blocking cast (ally, locked): {cid} — "
            f"{', '.join(pos) if pos else 'position locked'}, facing "
            f"{c.get('facing', 'outward')} away from the other survivors; "
            f"{weapon or 'weapon'}{pin}{sil_txt}")
    for c in enemies:
        cid = str(c.get("id") or "?")
        zone = str(c.get("zone") or "").strip() or (
            f"at x={c['at'][0]}m z={c['at'][1]}m"
            if isinstance(c.get("at"), (list, tuple)) and len(c["at"]) >= 2
            else "position locked")
        sil = str(c.get("silhouette") or "").strip()
        fragments.append(
            f"blocking enemy: {cid} — {zone}, facing the survivors"
            + (f", {sil}" if sil else ""))

    # ---- faction contrast
    if allies and enemies:
        ally_sil = [str(c.get("silhouette") or c.get("outfit") or "").strip()
                    for c in allies if str(c.get("silhouette") or c.get("outfit") or "").strip()]
        enemy_sil = [str(c.get("silhouette") or c.get("outfit") or "").strip()
                     for c in enemies if str(c.get("silhouette") or c.get("outfit") or "").strip()]
        parts = []
        if ally_sil:
            parts.append("allies — " + "; ".join(ally_sil[:3]))
        if enemy_sil:
            parts.append("enemies — " + "; ".join(enemy_sil[:3]))
        body = " | ".join(parts) if parts else (
            "allies and enemies differ in brightness, clothing and silhouette")
        fragments.append(
            f"faction contrast (locked): {body}; the two factions never share "
            "an outfit, colour or silhouette")

    # ---- movements
    for m in movements:
        kind = _norm_token(m.get("kind", "")).replace(" ", "_")
        t0, t1 = m.get("t_start"), m.get("t_end")
        window = (f"between {t0} s and {t1} s"
                  if _number(t0) and _number(t1) else "on the declared window")
        lane = ""
        if kind == "lane_change":
            lane = f" from the {m.get('from')} lane to the {m.get('to')} lane"
        fragments.append(
            f"declared movement (only this move may cross): {m.get('actor')} "
            f"{kind}{lane} {window}, path {m.get('path')}")

    # ---- actions
    for i, a in enumerate(actions):
        actor = str(a.get("actor") or "?")
        verb_raw = str(a.get("verb") or "").strip()
        verb = _norm_token(verb_raw).replace(" ", "_")
        verb_key = verb_raw.lower()
        target = a.get("target")
        if target is not None and str(target) not in cast_ids:
            unsupported.append({
                "source": f"blocking.actions[{i}].target", "value": target,
                "reason": "target is not in blocking.cast; action not compiled",
                "loss": "dropped"})
            continue
        if verb in RANGED_VERBS or verb_key in RANGED_VERBS:
            off = str(a.get("off_hand") or a.get("grip") or "").strip()
            if not _pin_value(off):
                off = "two-handed pistol grip"
            line = str(a.get("line") or "a clear line past the contact distance").strip()
            fragments.append(
                f"{actor} fires a compact 9mm pistol at {target} from {line}, "
                f"{off}, brief crisp muzzle pop, black liquid splash")
        elif verb in MELEE_VERBS or verb_key in MELEE_VERBS \
                or str(a.get("range", "")).lower() == "melee":
            contact = a.get("contact") if isinstance(a.get("contact"), dict) else {}
            part = str(contact.get("part") or "").strip() or "contact"
            dist = contact.get("distance_m")
            dist_txt = f" at {dist} m" if _number(dist) else ""
            caus = a.get("causation") if isinstance(a.get("causation"), dict) else {}
            force = str(caus.get("force_dir") or "").strip()
            collapse = str(caus.get("collapse") or caus.get("pose") or "").strip()
            tail = ""
            if force or collapse:
                tail = (f"; force {force or 'forward'}, then "
                        f"{collapse or 'collapse pose'}")
            verb_en = verb_raw.replace("_", " ")
            fragments.append(
                f"{actor} {verb_en}s {target} — contact {part}{dist_txt}{tail}, "
                "black liquid splash")
            if not (_number(dist) and MELEE_CONTACT_BAND[0] - 1e-9
                    <= float(dist) <= MELEE_CONTACT_BAND[1] + 1e-9):
                unsupported.append({
                    "source": f"blocking.actions[{i}].contact.distance_m",
                    "value": dist,
                    "reason": "melee contact distance not in the 0.5-1.0 m "
                              "arm-reach band; compiled sentence kept generic "
                              "contact",
                    "loss": "partial"})
        else:
            mv_kind = MOVEMENT_VERBS.get(verb_key) or MOVEMENT_VERBS.get(verb)
            if mv_kind is not None:
                fragments.append(
                    f"declared movement: {actor} {verb_raw} ({target or '-'})")
            else:
                unsupported.append({
                    "source": f"blocking.actions[{i}].verb", "value": verb_raw,
                    "reason": "unknown action verb; no compile rule",
                    "loss": "dropped"})

    # ---- effect vocabulary (always emitted when actions exist)
    if actions:
        fragments.append(_VOCAB_FRAGMENT)

    # ---- exaggeration triggers in the declaration are dropped, recorded
    flat = _flatten_strings(decl)
    for pos, label, repl in _triggers_in(flat)[:8]:
        unsupported.append({
            "source": "blocking.text", "value": label,
            "reason": f"exaggeration trigger '{label}' dropped; use '{repl}'",
            "loss": "dropped"})

    return {"schema": "blocking-compile/1", "prompt_fragments": fragments,
            "unsupported": unsupported}


# ------------------------------------------------------------- CLI smoke
if __name__ == "__main__":  # tiny smoke demo, not a test
    import json
    demo = {
        "layout": "diagonal_3q",
        "cast": [
            {"id": "minsu", "faction": "ally", "lane": "left",
             "at": [-1.6, 0.2], "facing": "outward", "weapon": "pistol",
             "off_hand": "tucked at chest", "silhouette": "light gray shirt"},
            {"id": "taeho", "faction": "ally", "lane": "center",
             "facing": "outward", "weapon": "greatsword",
             "silhouette": "navy work vest"},
            {"id": "zombie_fl", "faction": "enemy", "zone": "foreground_left",
             "silhouette": "dark gray ragged silhouette"},
        ],
        "actions": [
            {"actor": "taeho", "verb": "kick", "target": "zombie_fl",
             "range": "melee",
             "contact": {"part": "sole -> chest", "distance_m": 0.8},
             "causation": {"contact_part": "sole -> chest",
                           "force_dir": "backward",
                           "collapse": "flat on back"}},
            {"actor": "minsu", "verb": "shoot", "target": "zombie_fl",
             "range": "ranged", "off_hand": "tucked at chest",
             "line": "over sujin's shoulder"},
        ],
    }
    print(json.dumps(validate_blocking(demo), ensure_ascii=False, indent=1))
