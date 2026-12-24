#!/usr/bin/env python3
"""world_loop — 멀티샷 월드 상태 루프 & 교전 공간(chokepoint) 제어.

한 컷에서 20명을 동시에 상대하는 게 아니라, **여러 샷을 트래킹해 시나리오
루프로 만들고 결합**하는 연출 층의 순수 표준 라이브러리 모듈이다.
`server.py` 의 무상태 MCP 도구 `choreo_world_loop_validate` 가 이 모듈을 부른다.

#0 WORLD_LOCK (최상위 불변 원칙 — 모든 샷·검증 규칙에 우선)
----------------------------------------------------------------
[#73372] 캐릭터 전체씬에서의 "공간시간위치흐름과 캐릭터 외형및소품변화흐름까지"고정.
[#73383] 대신 외형변화는 설계치(의도된상처등인지 아니면 트랜스폼인지 묻고정한뒤).

* **공간 · 시간 · 위치 · 흐름 고정** — 지속 개체 `N`(`hero`, `e01`~`zN`,
  props/scars, blade)은 컷을 넘어 같은 3D 공간 `(x,y,z)` · 시간 `t` ·
  위치·방향/축 · 나가는 동작 벡터(outgoing motion vector)를 전체 씬 내내
  유지한다. 이 모듈의 `WorldState` 연속성(텔레포트 없음, 쓰러진 적 `down`
  유지, 흉터·파편 유지, 예비대 섹터 투입)이 그 구현이다.
* **캐릭터 외형 및 소품 변화 흐름 고정** — 마모·찢김, 먼지·젖음, 상처·흉터,
  칼집→발도→피 묻은 칼날, 셔터 찌그러짐→칼자국처럼 **단조 변화만** 이어진다.
  **계획되지 않은 외형·소품 드리프트는 금지.** 설계된 외형 변화만 허용하며,
  생성 전에 **제안 → 선택**으로 "의도된 상처인지 트랜스폼인지" 먼저 묻고
  고정한다 — `appearance_prop_flow: {"mode": "cumulative_damage" |
  "intentional_transform"}` (선택 필드, `ShotStep.appearance_prop_flow`).
* **연출·카메라는 같은 잠근 월드를 어떻게 찍을지뿐** — 카메라 위치·렌즈·
  앵글·컷 타이밍만 바뀐다. 컷마다 새 월드를 다시 그리지 않는다.
* **다중 컷 액션 시퀀스의 단독 T2V 금지(기본값)** — 마스터 개체/환경 앵커 +
  **I2V 체이닝**(직전 샷 끝 프레임 또는 잠근 월드 앵커,
  기본 `generation_mode="i2v_chained"`).

#0.5 ACTION_SPEED_NATURAL (자연 동작 배속 — 2026-12-25 개정)
------------------------------------------------------------
* AI 생성의 자연스러운 재생 속도는 **`1.0–1.35×`(기본 `1.25–1.30×`)**.
  `1.35×` 초과는 비·옷자락·배경·주인공부터 좀비까지 함께 빨라지는
  **전역 빨리감기(global fast-forward)** 경고다 — `intentional_fast_forward=True`
  또는 `speed_ramp_effect=True` 로 명시한 비트만 허용.
* **인접 컷 속도 연속성** — 연속 컷 배속 차이는 `≤ 0.25×`(램프/완화 또는
  `intentional_speed_contrast=True` 제외). `1.5× → 2.43×` 같은 속도 절벽은
  `ADJACENT_SPEED_JUMP` 경고.
* 체감 속도는 균일 `setpts` 가 아니라 코어 트림·컷 타이밍·히트스톱/셰이크·
  휩 전환·디제틱 사운드 트랜지언트로 만든다.
* `1.0×` 미만은 명시적 의도 슬로 모션 비트(`intentional_slowmo=True`) 없으면
  `ValueError`. `ShotStep.playback_speed_x` 기본값은 `1.25`.

설계 원칙
----------
* **연출조건은 선택(preset)이다 — 강제 글로벌 규칙이 아니다.**
  `DIRECTING_PRESETS` (`duel_1v1` · `alley_bottleneck` · `open_brawl` ·
  `unrestricted`)를 `preset=` 로 고르거나, `ChokepointSpec` 필드를 직접 줘서
  (`custom`) 조건을 정한다. 아무것도 고르지 않았으면(`preset=None`) 상한·벽을
  강제하지 않고 `status: "awaiting_selection"` 과 **제안(proposal: suggested +
  reason + options)** 만 돌려준다. 제안은 `suggest_directing_preset()` 으로 먼저
  받을 수도 있다(제안 → 선택).
* **샷 경계에서 상태가 자동으로 이어진다.** `step()` 은 Shot N 의 정확한
  end-state 를 계산해 `self.state` 로 붙잡고, Shot N+1 의 start-state 로 그대로
  쓴다(텔레포트 없음, 쓰러진 적은 down 유지, 흉터·파편 유지, 예비대가 빈
  섹터를 메움).
* **관절 각 클램프 없음 · 새 의존성 없음 · 결정적(deterministic).**

공개 객체
---------
* `ChokepointSpec` — 폭/벽(`width_m` → `x_min..x_max`), 동시 360° 상한
  (`max_simultaneous_360`, 45° 섹터), 전경 활성 상한(`max_front_active`).
  모든 필드 기본값은 `None` (= 제한 없음).
* `WorldState` — 샷을 넘어 이어지는 월드 상태(`entities`, `reserve_enemy_ids`,
  `scars_and_debris`, `decals`, `phase_step`, `loop_index`, `callbacks`).
  `decals` 는 `surface_decals.DecalSystem.to_state()["decals"]` 스냅샷으로, 샷 end-state
  에서 다음 샷 start-state 로 그대로 이어진다(기본 `[]`, 기존 동작 비파괴).
* `ShotStep` — 한 샷의 정의(`shot_id`, `duration_s`, `events`, `chokepoint`,
  `preset`, `camera_convention`, `playback_speed_x`, `generation_mode`,
  `intentional_slowmo`, `appearance_prop_flow`). `preset` 은 샷마다 바꿀 수 있다.
* `WorldLoop` — 샷 순서 실행기. `step(shot)` / `run(shots)`,
  `select_preset(name, **overrides)`, `to_story_contract_beats()`,
  `to_clip_gate_cards()`. 표면 데칼 연결은 선택형: `attach_decal_system(system)`,
  `set_decal_state(state)` / `decal_state()`, `restore_decal_system()`, `sync_decal_system()`.

이벤트(`ShotStep.events` 의 dict, `type` 키)
-------------------------------------------
`move` {"entity", "to"|"delta", "facing_deg"?, "speed_mps"?}
`hit` {"attacker"?, "target", "hp_state"?, "knockback_m"?, "major"?,
       "decisive"?}
`defeat` {"entity"}
`enter` {"entity", "pos"?, "facing_deg"?} — `reserve_enemy_ids` 에서만 입장
`mark` {"kind", "pos", "label"?} — 영구 흉터/파편
`plant` {"anchor"} / `payoff` {"anchor"} — 콜백 앵커 심기/회수
`stillness` — 결전 직전 정지·침묵 비트
`ending_hook` — 엔딩 훅(대형 타격 뒤 후유 예외)
`phase_shift` {"step"} — 에스컬레이션 단계 상승(이전보다 커야 함)
`escalation` {"step"} — 단계 선언(내려가면 `ESCALATION_REGRESSION`)
`aftermath` {"consequence"?} — 전 샷 대형 타격의 후유/결과 명시
`revive` {"entity", "override": true, "hp_state"?} — 쓰러진 개체 소생(명시
       override 필수)

검증 코드(violations)
---------------------
`SECTOR_CAP_EXCEEDED` · `FRONT_ACTIVE_CAP_EXCEEDED` ·
`CHOKEPOINT_OUT_OF_BOUNDS` · `CONTINUITY_TELEPORT` · `DEAD_ENTITY_ACTED`
(+ 보조: `UNKNOWN_ENTITY`, `UNKNOWN_EVENT`, `INVALID_EVENT`,
`ENTITY_ALREADY_ACTIVE`, `ESCALATION_REGRESSION`, `PHASE_SHIFT_WITHOUT_STEP`,
`INVALID_HP_TRANSITION`).

스토리 계약 비트 내보내기
-------------------------
`to_story_contract_beats()` 는 `story-integrity` 의
`check_beat_contract(beats)` 가 읽는 상태변화 계약 필드만 담는다
(`beat_id`, `kind`, `escalation`, `phase_shift`, `plant`, `payoff`,
`major_hit`, `aftermath`/`consequence`, `decisive_clash`, `stillness`,
`ending_hook`). 카메라·hex·dB·Hz·프레임 수 같은 연출 수치는 넣지 않는다.
"""

from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass, field

__all__ = [
    "LOOP_SCHEMA", "HP_STATES", "ROLES", "DIRECTING_PRESETS", "PRESET_ALIASES",
    "VALID_PRESETS", "ACTION_SPEED_FLOOR", "ACTION_SPEED_DEFAULT",
    "ACTION_SPEED_RECOMMENDED", "ACTION_SPEED_FAST_FORWARD_ABOVE",
    "ACTION_SPEED_MAX_DELTA", "GENERATION_MODES", "APPEARANCE_PROP_FLOW_MODES",
    "ChokepointSpec", "WorldState", "ShotStep", "WorldLoop",
    "normalize_preset", "suggest_directing_preset", "run_world_loop_spec",
    "initial_state_from_spec",
]

LOOP_SCHEMA = "choreo-world-loop/1"
HP_STATES = ("ok", "winded", "injured", "down")
ROLES = ("protagonist", "ally", "enemy")
# #0.5 ACTION_SPEED_NATURAL — natural generative playback is 1.0–1.35×
# (default 1.25–1.30×); above 1.35× is global fast-forward, delta > 0.25× is a cliff.
ACTION_SPEED_FLOOR = 1.0
ACTION_SPEED_DEFAULT = 1.25
ACTION_SPEED_RECOMMENDED = (1.0, 1.35)
ACTION_SPEED_FAST_FORWARD_ABOVE = 1.35
ACTION_SPEED_MAX_DELTA = 0.25
# #0 WORLD_LOCK — generation mode & planned appearance/prop change flow.
GENERATION_MODES = ("i2v_chained", "i2v", "t2v")
APPEARANCE_PROP_FLOW_MODES = ("cumulative_damage", "intentional_transform")
_HP_ORDER = {name: i for i, name in enumerate(HP_STATES)}
_SPEC_FIELDS = ("width_m", "x_min", "x_max", "max_simultaneous_360",
                "max_front_active", "angular_sector_deg", "front_band_m")

# 연출조건 프리셋 — 전부 선택형. 아무것도 기본 강제되지 않는다.
# `unrestricted` 는 판타지·스타일라이즈·무쌍처럼 상한 없이 가는 연출용이며,
# 그때도 상태 연속성(쓰러진 적 유지·흉터 유지·이동 한계)은 계속 검증된다.
DIRECTING_PRESETS = {
    "duel_1v1": {
        "summary": "1대1 결투 — 상대 1명, 전경 활성 1명",
        "summary_en": "1v1 duel — one opponent, one front active",
        "width_m": None, "x_min": None, "x_max": None,
        "max_simultaneous_360": 1, "max_front_active": 1,
        "angular_sector_deg": 45.0, "front_band_m": 1.2,
    },
    "alley_bottleneck": {
        "summary": "골목 병목 — 폭 3.0m, 동시 360° 8명(45° 섹터), 전경 활성 3명",
        "summary_en": "alley bottleneck — 3.0m wide, 8 simultaneous in 360° (45° sectors), 3 front active",
        "width_m": 3.0, "x_min": None, "x_max": None,
        "max_simultaneous_360": 8, "max_front_active": 3,
        "angular_sector_deg": 45.0, "front_band_m": 1.2,
    },
    "open_brawl": {
        "summary": "개방 난전 — 벽 없음, 동시 360° 8명, 전경 활성 5명",
        "summary_en": "open brawl — no walls, 8 simultaneous in 360°, 5 front active",
        "width_m": None, "x_min": None, "x_max": None,
        "max_simultaneous_360": 8, "max_front_active": 5,
        "angular_sector_deg": 45.0, "front_band_m": 1.2,
    },
    "unrestricted": {
        "summary": "제한 없음 — 판타지·스타일라이즈·무쌍 연출용 (상한/벽 경고 없음, 연속성은 검증)",
        "summary_en": "unrestricted — fantasy/stylized/musou; no cap or wall warnings, continuity still checked",
        "width_m": None, "x_min": None, "x_max": None,
        "max_simultaneous_360": None, "max_front_active": None,
        "angular_sector_deg": 45.0, "front_band_m": 1.2,
    },
}
PRESET_ALIASES = {"none": "unrestricted"}
VALID_PRESETS = tuple(DIRECTING_PRESETS) + ("custom",)

_KNOWN_EVENT_TYPES = (
    "move", "movement", "hit", "defeat", "enter", "mark", "plant", "payoff",
    "stillness", "ending_hook", "phase_shift", "escalation", "aftermath",
    "revive",
)
_EVENT_ALIASES = {"movement": "move"}


def normalize_preset(name):
    """프리셋 이름 정규화(별칭 `none`→`unrestricted`). None/빈 문자열 → None."""
    if name is None:
        return None
    if not isinstance(name, str):
        raise ValueError("preset must be a string or None")
    key = name.strip().lower()
    if not key:
        return None
    key = PRESET_ALIASES.get(key, key)
    if key not in VALID_PRESETS:
        raise ValueError(
            f"unknown directing preset {name!r}; choose from {', '.join(VALID_PRESETS)}")
    return key


def _num(value, name, *, positive=False, nonneg=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if positive and not value > 0:
        raise ValueError(f"{name} must be > 0")
    if nonneg and value < 0:
        raise ValueError(f"{name} must be >= 0")
    return value


def _cap(value, name):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer >= 0 or None")
    if value < 0:
        raise ValueError(f"{name} must be >= 0")
    return value


def _vec3(value, name="pos"):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{name} must be [x, y, z]")
    out = []
    for v in value:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise ValueError(f"{name} components must be finite numbers")
        out.append(float(v))
    return tuple(out)


# ---------------------------------------------------------------------------
# ChokepointSpec — 연출 조건 (선택형)
# ---------------------------------------------------------------------------


@dataclass
class ChokepointSpec:
    """한 샷에 적용할 교전 공간/병목 조건.

    기본값은 모두 `None` = 제한 없음. 프리셋에서 만들려면
    `ChokepointSpec.from_preset("alley_bottleneck")` 처럼 쓴다.
    """

    width_m: float | None = None
    x_min: float | None = None
    x_max: float | None = None
    max_simultaneous_360: int | None = None
    max_front_active: int | None = None
    angular_sector_deg: float = 45.0
    front_band_m: float = 1.2
    preset: str = "custom"

    def __post_init__(self):
        p = normalize_preset(self.preset)
        self.preset = p if p is not None else "custom"

        if self.width_m is not None:
            self.width_m = _num(self.width_m, "width_m", positive=True)
        if self.x_min is not None or self.x_max is not None:
            if self.x_min is None or self.x_max is None:
                raise ValueError("give both x_min and x_max, or neither")
            self.x_min = _num(self.x_min, "x_min")
            self.x_max = _num(self.x_max, "x_max")
            if not self.x_min < self.x_max:
                raise ValueError("x_min must be < x_max")
        if self.width_m is not None and self.x_min is None:
            self.x_min = -self.width_m / 2.0
            self.x_max = self.width_m / 2.0
        elif self.width_m is not None and self.x_min is not None:
            span = self.x_max - self.x_min
            if abs(span - self.width_m) > 1e-6:
                raise ValueError(
                    f"width_m ({self.width_m:g}) must match x_max - x_min ({span:g})")
        elif self.width_m is None and self.x_min is not None:
            self.width_m = self.x_max - self.x_min

        self.max_simultaneous_360 = _cap(
            self.max_simultaneous_360, "max_simultaneous_360")
        self.max_front_active = _cap(self.max_front_active, "max_front_active")
        self.angular_sector_deg = _num(
            self.angular_sector_deg, "angular_sector_deg", positive=True)
        if self.angular_sector_deg > 360.0:
            raise ValueError("angular_sector_deg must be <= 360")
        self.front_band_m = _num(self.front_band_m, "front_band_m", positive=True)

    @property
    def has_walls(self):
        return self.x_min is not None and self.x_max is not None

    @property
    def sector_count(self):
        n = 360.0 / self.angular_sector_deg
        if abs(n - round(n)) < 1e-9:
            return int(round(n))
        return int(math.ceil(n))

    @classmethod
    def from_preset(cls, name, **overrides):
        """프리셋에서 조건 생성. `custom` 은 overrides 로 필드를 직접 지정."""
        key = normalize_preset(name)
        if key is None:
            raise ValueError("preset name required")
        unknown = set(overrides) - set(_SPEC_FIELDS)
        if unknown:
            raise ValueError(f"unknown ChokepointSpec field(s): {sorted(unknown)}")
        base = {}
        if key != "custom":
            base = {k: DIRECTING_PRESETS[key][k] for k in _SPEC_FIELDS}
        # 폭/벽 override 가 서로 어긋나지 않게 파생 필드를 정리한다.
        wall_override = "x_min" in overrides or "x_max" in overrides
        width_override = "width_m" in overrides
        if wall_override and not width_override and base.get("width_m") is not None:
            base["width_m"] = None
            base["x_min"] = None
            base["x_max"] = None
        if width_override and not wall_override and base.get("x_min") is not None:
            base["x_min"] = None
            base["x_max"] = None
        base.update(overrides)
        return cls(preset=key, **base)

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, ChokepointSpec):
            return data
        if not isinstance(data, dict):
            raise ValueError("chokepoint must be a dict")
        kwargs = {k: data[k] for k in _SPEC_FIELDS if k in data and data[k] is not None}
        if "angular_sector_deg" in data and data["angular_sector_deg"] is not None:
            kwargs["angular_sector_deg"] = data["angular_sector_deg"]
        if "front_band_m" in data and data["front_band_m"] is not None:
            kwargs["front_band_m"] = data["front_band_m"]
        kwargs["preset"] = data.get("preset") or "custom"
        return cls(**kwargs)

    def to_dict(self):
        return {
            "preset": self.preset,
            "width_m": self.width_m,
            "x_min": self.x_min,
            "x_max": self.x_max,
            "has_walls": self.has_walls,
            "max_simultaneous_360": self.max_simultaneous_360,
            "max_front_active": self.max_front_active,
            "angular_sector_deg": self.angular_sector_deg,
            "sector_count": self.sector_count,
            "front_band_m": self.front_band_m,
        }


# ---------------------------------------------------------------------------
# 제안 → 선택 (propose -> select)
# ---------------------------------------------------------------------------


def suggest_directing_preset(enemy_count, terrain_width_m=None, stylized=False):
    """연출조건 **제안**만 반환한다(강제 아님).

    반환: `{"suggested", "reason", "options", "applied": False,
    "awaiting_selection": True, ...}`. `options` 는 4개 프리셋 각각의 요약과
    `recommended` 표시를 담는다. 선택은 호출자(사람/메인 에이전트)의 몫이다.
    """
    if isinstance(enemy_count, bool) or not isinstance(enemy_count, int) or enemy_count < 0:
        raise ValueError("enemy_count must be an integer >= 0")
    if terrain_width_m is not None:
        if isinstance(terrain_width_m, bool) or not isinstance(terrain_width_m, (int, float)) \
                or not math.isfinite(float(terrain_width_m)) or float(terrain_width_m) <= 0:
            raise ValueError("terrain_width_m must be > 0 or None")
        terrain_width_m = float(terrain_width_m)

    if stylized:
        suggested = "unrestricted"
        reason = ("스타일라이즈/판타지 연출 — 물리 상한을 벗어난 과장 동시 교전을 허용하는 "
                  "unrestricted 제안 (상태 연속성은 계속 검증).")
    elif enemy_count <= 1:
        suggested = "duel_1v1"
        reason = "상대가 1명뿐인 1대1 구도 — duel_1v1 제안."
    elif terrain_width_m is not None and terrain_width_m <= 4.0:
        suggested = "alley_bottleneck"
        reason = (f"폭 {terrain_width_m:g}m의 좁은 지형 — 한 번에 360°에서 물리적으로 상대할 수 있는 "
                  "8명(45° 섹터)과 전경 3명으로 제한하는 alley_bottleneck 제안.")
    else:
        suggested = "open_brawl"
        reason = (f"개방 지형에서 적 {enemy_count}명 — 동시 360° 8명, 전경 5명으로 두고 나머지는 "
                  "깊이/실루엣/예비대로 돌리는 open_brawl 제안.")

    options = []
    for name in ("duel_1v1", "alley_bottleneck", "open_brawl", "unrestricted"):
        p = DIRECTING_PRESETS[name]
        options.append({
            "preset": name,
            "recommended": name == suggested,
            "summary": p["summary"],
            "width_m": p["width_m"],
            "max_simultaneous_360": p["max_simultaneous_360"],
            "max_front_active": p["max_front_active"],
        })
    return {
        "suggested": suggested,
        "reason": reason,
        "options": options,
        "applied": False,
        "awaiting_selection": True,
        "inputs": {
            "enemy_count": enemy_count,
            "terrain_width_m": terrain_width_m,
            "stylized": bool(stylized),
        },
        "custom_fields": list(_SPEC_FIELDS),
    }


# ---------------------------------------------------------------------------
# WorldState
# ---------------------------------------------------------------------------


def make_entity(pos, facing_deg=0.0, role="enemy", hp_state="ok",
                weapon=None, props=None, **extra):
    """엔티티 상태 dict 생성(내부 pos 는 tuple)."""
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if hp_state not in HP_STATES:
        raise ValueError(f"hp_state must be one of {HP_STATES}")
    facing = _num(facing_deg, "facing_deg") % 360.0
    ent = {
        "pos": _vec3(pos),
        "facing_deg": facing,
        "role": role,
        "hp_state": hp_state,
        "weapon": weapon,
        "props": copy.deepcopy(props) if props else {},
    }
    for k, v in extra.items():
        if k not in ent:
            ent[k] = copy.deepcopy(v)
    return ent


@dataclass
class WorldState:
    """샷을 넘어 연속으로 이어지는 월드 상태."""

    entities: dict = field(default_factory=dict)
    reserve_enemy_ids: list = field(default_factory=list)
    scars_and_debris: list = field(default_factory=list)
    # surface_decals.DecalSystem.to_state()["decals"] 스냅샷 — 컷 경계를 넘어
    # 표면 데칼(흉터·파편 착지 자국)을 그대로 이어 나른다(scars_and_debris 와 동일 원칙).
    decals: list = field(default_factory=list)
    phase_step: float = 0.0
    loop_index: int = 0
    callbacks: dict = field(default_factory=lambda: {"planted": [], "paid_off": []})
    reserve_spawns: dict = field(default_factory=dict)
    shot_index: int = 0
    current_shot_id: str | None = None

    def __post_init__(self):
        norm = {}
        if not isinstance(self.entities, dict):
            raise ValueError("entities must be a dict of id -> entity")
        for eid, ent in self.entities.items():
            if not isinstance(eid, str) or not eid.strip():
                raise ValueError("entity id must be a non-empty string")
            if not isinstance(ent, dict):
                raise ValueError(f"entity {eid!r} must be a dict")
            base = make_entity(
                ent.get("pos"), ent.get("facing_deg", 0.0),
                ent.get("role", "enemy"), ent.get("hp_state", "ok"),
                ent.get("weapon"), ent.get("props"))
            for k, v in ent.items():
                if k not in base:
                    base[k] = copy.deepcopy(v)
            norm[eid] = base
        self.entities = norm

        if not isinstance(self.reserve_enemy_ids, (list, tuple)):
            raise ValueError("reserve_enemy_ids must be a list")
        self.reserve_enemy_ids = [str(x) for x in self.reserve_enemy_ids]
        if len(set(self.reserve_enemy_ids)) != len(self.reserve_enemy_ids):
            raise ValueError("reserve_enemy_ids contains duplicates")
        overlap = set(self.entities) & set(self.reserve_enemy_ids)
        if overlap:
            raise ValueError(f"reserve_enemy_ids overlaps entities: {sorted(overlap)}")

        scars = []
        for s in self.scars_and_debris:
            if not isinstance(s, dict):
                raise ValueError("scars_and_debris items must be dicts")
            kind = s.get("kind")
            if not isinstance(kind, str) or not kind.strip():
                raise ValueError("scar kind must be a non-empty string")
            item = {"kind": kind.strip(), "pos": _vec3(s.get("pos", [0.0, 0.0, 0.0]), "scar pos")}
            if s.get("shot_id") is not None:
                item["shot_id"] = str(s["shot_id"])
            for k, v in s.items():
                if k not in ("kind", "pos", "shot_id"):
                    item[k] = copy.deepcopy(v)
            scars.append(item)
        self.scars_and_debris = scars

        # decals — 선택 필드(기본 []) · JSON 안전한 데칼 상태 dict 목록.
        if self.decals is None:
            self.decals = []
        if not isinstance(self.decals, (list, tuple)):
            raise ValueError("decals must be a list of decal state dicts")
        decals = []
        for i, d in enumerate(self.decals):
            if not isinstance(d, dict):
                raise ValueError(f"decals[{i}] must be a dict")
            decals.append(copy.deepcopy(d))
        self.decals = decals

        self.phase_step = _num(self.phase_step, "phase_step", nonneg=True)
        if isinstance(self.loop_index, bool) or not isinstance(self.loop_index, int) or self.loop_index < 0:
            raise ValueError("loop_index must be an integer >= 0")
        if isinstance(self.shot_index, bool) or not isinstance(self.shot_index, int) or self.shot_index < 0:
            raise ValueError("shot_index must be an integer >= 0")

        cb = self.callbacks if isinstance(self.callbacks, dict) else {}
        planted = cb.get("planted", [])
        paid = cb.get("paid_off", [])
        if not isinstance(planted, (list, tuple)) or not isinstance(paid, (list, tuple)):
            raise ValueError("callbacks.planted / paid_off must be lists")
        self.callbacks = {"planted": [str(x) for x in planted],
                          "paid_off": [str(x) for x in paid]}

        spawns = {}
        if not isinstance(self.reserve_spawns, dict):
            raise ValueError("reserve_spawns must be a dict")
        for rid, sp in self.reserve_spawns.items():
            if not isinstance(sp, dict):
                raise ValueError("reserve_spawns entries must be dicts")
            spawns[str(rid)] = {
                "pos": _vec3(sp.get("pos"), "reserve spawn pos"),
                "facing_deg": _num(sp.get("facing_deg", 0.0), "facing_deg") % 360.0,
            }
        self.reserve_spawns = spawns

    def clone(self):
        return copy.deepcopy(self)

    def to_dict(self):
        entities = {}
        for eid, ent in self.entities.items():
            d = copy.deepcopy(ent)
            d["pos"] = list(ent["pos"])
            entities[eid] = d
        scars = []
        for s in self.scars_and_debris:
            d = copy.deepcopy(s)
            d["pos"] = list(s["pos"])
            scars.append(d)
        spawns = {rid: {"pos": list(sp["pos"]), "facing_deg": sp["facing_deg"]}
                  for rid, sp in self.reserve_spawns.items()}
        return {
            "entities": entities,
            "reserve_enemy_ids": list(self.reserve_enemy_ids),
            "scars_and_debris": scars,
            "decals": copy.deepcopy(self.decals),
            "phase_step": float(self.phase_step),
            "loop_index": int(self.loop_index),
            "callbacks": {"planted": list(self.callbacks["planted"]),
                          "paid_off": list(self.callbacks["paid_off"])},
            "reserve_spawns": spawns,
            "shot_index": int(self.shot_index),
            "current_shot_id": self.current_shot_id,
        }

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, WorldState):
            return data.clone()
        if not isinstance(data, dict):
            raise ValueError("WorldState must be a dict")
        return cls(
            entities=copy.deepcopy(data.get("entities", {})),
            reserve_enemy_ids=list(data.get("reserve_enemy_ids", [])),
            scars_and_debris=copy.deepcopy(data.get("scars_and_debris", [])),
            decals=copy.deepcopy(data.get("decals", [])),
            phase_step=data.get("phase_step", 0.0),
            loop_index=data.get("loop_index", 0),
            callbacks=copy.deepcopy(data.get("callbacks",
                                              {"planted": [], "paid_off": []})),
            reserve_spawns=copy.deepcopy(data.get("reserve_spawns", {})),
            shot_index=data.get("shot_index", 0),
            current_shot_id=data.get("current_shot_id"),
        )


# ---------------------------------------------------------------------------
# ShotStep
# ---------------------------------------------------------------------------


@dataclass
class ShotStep:
    """한 샷의 정의. `preset` / `chokepoint` 를 샷마다 바꿀 수 있다.

    #0 WORLD_LOCK / #0.5 ACTION_SPEED_NATURAL 메타데이터(기본값은 비파괴):
    * `playback_speed_x` — 기본 `1.25`(자연 생성 배속 `1.0–1.35×`).
      `1.0` 미만은 `intentional_slowmo=True` 일 때만 허용. `1.35×` 초과는
      전역 빨리감기 경고 — `intentional_fast_forward=True` 또는
      `speed_ramp_effect=True` 로 명시한 비트만. 인접 컷 배속 차이 `> 0.25×` 는
      `ADJACENT_SPEED_JUMP` 경고(`intentional_speed_contrast=True` 제외).
    * `generation_mode` — 기본 `"i2v_chained"`(직전 샷 끝 프레임/월드 앵커
      체이닝). 다중 컷 액션 시퀀스의 단독 `"t2v"` 금지.
    * `appearance_prop_flow` — 선택. 설계된 외형·소품 변화를 생성 전에 묻고
      고정한 결과(`{"mode": "cumulative_damage" | "intentional_transform"}`).
      선언 없는 외형·소품 드리프트는 금지.
    """

    shot_id: str
    duration_s: float = 2.0
    events: list = field(default_factory=list)
    chokepoint: ChokepointSpec | None = None
    preset: str | None = None
    camera_convention: str | None = None
    playback_speed_x: float = ACTION_SPEED_DEFAULT
    generation_mode: str = "i2v_chained"
    intentional_slowmo: bool = False
    intentional_fast_forward: bool = False
    speed_ramp_effect: bool = False
    intentional_speed_contrast: bool = False
    appearance_prop_flow: dict | None = None

    def __post_init__(self):
        if not isinstance(self.shot_id, str) or not self.shot_id.strip():
            raise ValueError("shot_id must be a non-empty string")
        self.shot_id = self.shot_id.strip()
        self.duration_s = _num(self.duration_s, "duration_s", positive=True)
        self.preset = normalize_preset(self.preset)
        if isinstance(self.chokepoint, dict):
            self.chokepoint = ChokepointSpec.from_dict(self.chokepoint)
        if self.chokepoint is not None and not isinstance(self.chokepoint, ChokepointSpec):
            raise ValueError("chokepoint must be a ChokepointSpec, dict or None")
        if self.camera_convention is not None \
                and self.camera_convention not in ("physical", "legacy"):
            raise ValueError("camera_convention must be 'physical', 'legacy' or None")
        if not isinstance(self.intentional_slowmo, bool):
            raise ValueError("intentional_slowmo must be a bool")
        for flag in ("intentional_fast_forward", "speed_ramp_effect",
                     "intentional_speed_contrast"):
            if not isinstance(getattr(self, flag), bool):
                raise ValueError(f"{flag} must be a bool")
        self.playback_speed_x = _num(
            self.playback_speed_x, "playback_speed_x", positive=True)
        if self.playback_speed_x < ACTION_SPEED_FLOOR and not self.intentional_slowmo:
            raise ValueError(
                f"playback_speed_x={self.playback_speed_x:g} is below the "
                f"{ACTION_SPEED_FLOOR:g}× action speed floor — natural generative "
                "playback is 1.0–1.35× (default 1.25–1.30×); set "
                "intentional_slowmo=True for a deliberate slow-motion beat")
        if not isinstance(self.generation_mode, str) or not self.generation_mode.strip():
            raise ValueError("generation_mode must be a non-empty string")
        mode = self.generation_mode.strip().lower()
        if mode not in GENERATION_MODES:
            raise ValueError(
                f"generation_mode must be one of {GENERATION_MODES}")
        self.generation_mode = mode
        if self.appearance_prop_flow is not None:
            flow = self.appearance_prop_flow
            if isinstance(flow, str):
                flow = {"mode": flow}
            if not isinstance(flow, dict):
                raise ValueError(
                    "appearance_prop_flow must be a dict, mode string or None")
            flow_mode = flow.get("mode")
            if not isinstance(flow_mode, str) \
                    or flow_mode.strip().lower() not in APPEARANCE_PROP_FLOW_MODES:
                raise ValueError(
                    "appearance_prop_flow.mode must be one of "
                    f"{APPEARANCE_PROP_FLOW_MODES}")
            flow = copy.deepcopy(flow)
            flow["mode"] = flow_mode.strip().lower()
            self.appearance_prop_flow = flow
        if not isinstance(self.events, (list, tuple)):
            raise ValueError("events must be a list of dicts")
        clean = []
        for i, ev in enumerate(self.events):
            if not isinstance(ev, dict):
                raise ValueError(f"events[{i}] must be a dict")
            clean.append(copy.deepcopy(ev))
        self.events = clean

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, ShotStep):
            return data
        if not isinstance(data, dict):
            raise ValueError("shot must be a dict")
        slowmo = data.get("intentional_slowmo", False)
        if slowmo is None:
            slowmo = False
        return cls(
            shot_id=data.get("shot_id", ""),
            duration_s=data.get("duration_s", 2.0),
            events=copy.deepcopy(data.get("events", [])),
            chokepoint=data.get("chokepoint"),
            preset=data.get("preset"),
            camera_convention=data.get("camera_convention"),
            playback_speed_x=data.get("playback_speed_x",
                                    data.get("speed_multiplier",
                                             ACTION_SPEED_DEFAULT)),
            generation_mode=data.get("generation_mode", "i2v_chained"),
            intentional_slowmo=slowmo,
            intentional_fast_forward=bool(data.get("intentional_fast_forward", False)),
            speed_ramp_effect=bool(data.get("speed_ramp_effect", False)),
            intentional_speed_contrast=bool(data.get("intentional_speed_contrast", False)),
            appearance_prop_flow=data.get("appearance_prop_flow"),
        )

    def to_dict(self):
        return {
            "shot_id": self.shot_id,
            "duration_s": self.duration_s,
            "events": copy.deepcopy(self.events),
            "chokepoint": self.chokepoint.to_dict() if self.chokepoint else None,
            "preset": self.preset,
            "camera_convention": self.camera_convention,
            "playback_speed_x": self.playback_speed_x,
            "generation_mode": self.generation_mode,
            "intentional_slowmo": self.intentional_slowmo,
            "intentional_fast_forward": self.intentional_fast_forward,
            "speed_ramp_effect": self.speed_ramp_effect,
            "intentional_speed_contrast": self.intentional_speed_contrast,
            "appearance_prop_flow": copy.deepcopy(self.appearance_prop_flow),
        }


# ---------------------------------------------------------------------------
# 내부 헬퍼
# ---------------------------------------------------------------------------


def _find_protagonist(state):
    for eid, ent in state.entities.items():
        if ent.get("role") == "protagonist":
            return eid, ent
    return None, None


def _active_enemy_ids(state):
    return [eid for eid, ent in state.entities.items()
            if ent.get("role") == "enemy" and ent.get("hp_state") != "down"]


def _front_active_ids(state, band_m):
    _, prot = _find_protagonist(state)
    if prot is None:
        return []
    px, _, pz = prot["pos"]
    out = []
    for eid in _active_enemy_ids(state):
        ex, _, ez = state.entities[eid]["pos"]
        if math.hypot(ex - px, ez - pz) <= band_m + 1e-9:
            out.append(eid)
    return out


def _sector_occupancy(state, sector_deg):
    _, prot = _find_protagonist(state)
    if prot is None:
        return {}
    px, _, pz = prot["pos"]
    occ = {}
    for eid in _active_enemy_ids(state):
        ex, _, ez = state.entities[eid]["pos"]
        ang = math.degrees(math.atan2(ex - px, ez - pz)) % 360.0
        idx = int(ang // sector_deg)
        occ.setdefault(str(idx), []).append(eid)
    return occ


def _facing_toward(pos, target_pos):
    dx = target_pos[0] - pos[0]
    dz = target_pos[2] - pos[2]
    return math.degrees(math.atan2(dx, dz)) % 360.0


def _unique_extend(dest, items):
    for item in items:
        if item not in dest:
            dest.append(item)


# ---------------------------------------------------------------------------
# WorldLoop
# ---------------------------------------------------------------------------


class WorldLoop:
    """샷 순서 실행기 — end-state 를 다음 샷 start-state 로 자동 결합한다."""

    def __init__(self, state=None, preset=None, spec=None,
                 camera_convention=None, max_speed_mps=8.0,
                 auto_refill=True, refill_distance_m=4.0,
                 terrain_width_m=None, stylized=False):
        if camera_convention is not None \
                and camera_convention not in ("physical", "legacy"):
            raise ValueError("camera_convention must be 'physical', 'legacy' or None")
        self.camera_convention = camera_convention
        self.max_speed_mps = _num(max_speed_mps, "max_speed_mps", positive=True)
        self.auto_refill = bool(auto_refill)
        self.refill_distance_m = _num(refill_distance_m, "refill_distance_m", positive=True)
        if terrain_width_m is not None:
            terrain_width_m = _num(terrain_width_m, "terrain_width_m", positive=True)
        self.terrain_width_m = terrain_width_m
        self.stylized = bool(stylized)

        if isinstance(state, WorldState):
            self.state = state.clone()
        elif isinstance(state, dict):
            self.state = WorldState.from_dict(state)
        elif state is None:
            self.state = WorldState()
        else:
            raise ValueError("state must be a WorldState, dict or None")

        if isinstance(spec, dict):
            spec = ChokepointSpec.from_dict(spec)
        if spec is not None and not isinstance(spec, ChokepointSpec):
            raise ValueError("spec must be a ChokepointSpec, dict or None")
        p = normalize_preset(preset)

        if spec is not None:
            self.spec = spec
            self.preset = spec.preset if spec.preset else "custom"
        elif p == "custom":
            self.spec = ChokepointSpec(preset="custom")
            self.preset = "custom"
        elif p is not None:
            self.spec = ChokepointSpec.from_preset(p)
            self.preset = p
        else:
            self.spec = None
            self.preset = None

        self.results = []
        self._shots = []
        self._meta = []
        # 선택: surface_decals.DecalSystem — 붙이면 샷이 끝날 때마다 데칼 상태를
        # end_state.decals 로 스냅샷해 다음 샷 start_state 로 이어 나른다.
        self.decal_system = None
        self.advance_decals_on_step = True

    # --- 선택 ---------------------------------------------------------------

    def attach_decal_system(self, system):
        """표면 데칼 시스템 연결 — 현재 상태를 self.state.decals 에 즉시 반영한다.

        `step()` 마다 `system.update(shot.duration_s)` 로 시간을 진행하고
        `system.to_state()["decals"]` 를 end-state 에 싣는다(기본 동작; 끄려면
        `advance_decals_on_step=False`). 반환: 연결된 system.
        """
        if system is None:
            self.decal_system = None
            return None
        if not hasattr(system, "to_state") or not callable(system.to_state):
            raise ValueError("decal system must provide to_state() (DecalSystem)")
        self.decal_system = system
        self.state.decals = copy.deepcopy(system.to_state().get("decals", []))
        return system

    def set_decal_state(self, state):
        """직렬화된 데칼 상태를 WorldState.decals 에 싣는다(다음 샷으로 이어짐).

        인자: DecalSystem | to_state() dict | decal state dict 목록.
        반환: state.decals (list, deepcopy).
        """
        if state is None:
            decals = []
        elif hasattr(state, "to_state") and callable(state.to_state):
            decals = state.to_state().get("decals", [])
        elif isinstance(state, dict):
            decals = state.get("decals", [])
        elif isinstance(state, (list, tuple)):
            decals = list(state)
        else:
            raise ValueError("decal state must be DecalSystem, dict or list")
        out = []
        for i, d in enumerate(decals):
            if not isinstance(d, dict):
                raise ValueError(f"decals[{i}] must be a dict")
            out.append(copy.deepcopy(d))
        self.state.decals = out
        return copy.deepcopy(self.state.decals)

    def decal_state(self):
        """현재 WorldState.decals 스냅샷(deepcopy)."""
        return copy.deepcopy(self.state.decals)

    def restore_decal_system(self, system=None, **kwargs):
        """현재 WorldState.decals 로 surface_decals.DecalSystem 을 복원한다.

        `system` 을 주면 그 표면 레지스트리/설정을 재사용한다(`from_state`).
        반환: DecalSystem.
        """
        import surface_decals
        if system is not None:
            surfaces = kwargs.pop("surfaces", list(system.surfaces.values()))
            kwargs.setdefault("capacity", system.capacity)
            kwargs.setdefault("exclude_characters", system.exclude_characters)
            kwargs.setdefault("allow_unbound", system.allow_unbound)
            kwargs.setdefault("character_ids", system.character_ids)
            return surface_decals.DecalSystem.from_state(
                {"decals": self.state.decals, **kwargs.pop("state_extra", {})},
                surfaces=surfaces, **kwargs)
        return surface_decals.DecalSystem.from_state(
            {"decals": self.state.decals}, **kwargs)

    def sync_decal_system(self, system=None):
        """연결된 데칼 시스템 상태를 지금 즉시 self.state.decals 로 스냅샷한다."""
        system = system if system is not None else self.decal_system
        if system is None:
            raise ValueError("no decal system attached")
        self.state.decals = copy.deepcopy(system.to_state().get("decals", []))
        return copy.deepcopy(self.state.decals)

    def select_preset(self, preset, **overrides):
        """연출조건 프리셋을 명시적으로 선택한다(제안을 채택하거나 다른 걸 고름)."""
        p = normalize_preset(preset)
        if p is None:
            raise ValueError("preset name required")
        spec = ChokepointSpec.from_preset(p, **overrides)
        self.preset = p
        self.spec = spec
        return spec

    def clear_preset(self):
        """선택을 해제해 다시 awaiting_selection(제안) 상태로 둔다."""
        self.preset = None
        self.spec = None

    def _resolve_for_shot(self, shot):
        if shot.chokepoint is not None:
            return shot.chokepoint, (shot.chokepoint.preset or "custom")
        if shot.preset == "custom":
            if self.preset == "custom" and self.spec is not None:
                return self.spec, "custom"
            raise ValueError(
                "shot preset 'custom' needs an explicit shot.chokepoint or "
                "WorldLoop(spec=..., preset='custom')")
        if shot.preset is not None:
            return ChokepointSpec.from_preset(shot.preset), shot.preset
        return self.spec, self.preset

    # --- 실행 ---------------------------------------------------------------

    def step(self, shot):
        if isinstance(shot, dict):
            shot = ShotStep.from_dict(shot)
        if not isinstance(shot, ShotStep):
            raise ValueError("shot must be a ShotStep or dict")

        spec, applied_preset = self._resolve_for_shot(shot)
        index = len(self.results) + 1
        prev_end = copy.deepcopy(self.results[-1]["end_state"]) if self.results else None
        start = self.state.clone()
        end = start.clone()
        duration = shot.duration_s

        violations = []
        seen = set()

        def add_violation(code, message, detail=None, severity="error"):
            detail = detail or {}
            key = (code, json.dumps(detail, sort_keys=True, default=str))
            if key in seen:
                return
            seen.add(key)
            violations.append({
                "code": code,
                "severity": severity,
                "shot_id": shot.shot_id,
                "message": message,
                "detail": detail,
            })

        meta = {
            "major_hit": False,
            "major_hit_targets": [],
            "decisive_clash": False,
            "stillness": False,
            "ending_hook": False,
            "phase_shift": False,
            "aftermath": False,
            "consequence": "",
            "plant": [],
            "payoff": [],
            "marks_added": [],
            "defeated": [],
        }
        entered_this_shot = []

        # #0.5 ACTION_SPEED_NATURAL — non-blocking speed warnings (2026-12-25)
        if shot.playback_speed_x > ACTION_SPEED_FAST_FORWARD_ABOVE + 1e-9 \
                and not (shot.intentional_fast_forward or shot.speed_ramp_effect):
            add_violation(
                "GLOBAL_FAST_FORWARD",
                f"playback_speed_x={shot.playback_speed_x:g} exceeds "
                f"{ACTION_SPEED_FAST_FORWARD_ABOVE:g}× — uniform setpts speeds up "
                "rain, cloth, background and all characters together (global "
                "fast-forward, not action speed). Keep natural generative playback "
                "1.0–1.35× (default 1.25–1.30×) and get punch from core trimming, "
                "tight cut timing, impact hitstop/shake, whip transitions and "
                "diegetic audio transients — or mark intentional_fast_forward=True "
                "/ speed_ramp_effect=True.",
                {"playback_speed_x": shot.playback_speed_x,
                 "recommended_max": ACTION_SPEED_FAST_FORWARD_ABOVE},
                severity="warning")
        if self._shots:
            prev = self._shots[-1]
            delta = abs(shot.playback_speed_x - prev.playback_speed_x)
            if delta > ACTION_SPEED_MAX_DELTA + 1e-9 \
                    and not any(x.speed_ramp_effect or x.intentional_speed_contrast
                                for x in (shot, prev)):
                add_violation(
                    "ADJACENT_SPEED_JUMP",
                    f"speed delta {delta:.2f}× from {prev.shot_id} "
                    f"({prev.playback_speed_x:g}×) to {shot.shot_id} "
                    f"({shot.playback_speed_x:g}×) exceeds the "
                    f"{ACTION_SPEED_MAX_DELTA:g}× adjacent-cut continuity limit — "
                    "ease/ramp it or mark intentional_speed_contrast=True.",
                    {"prev_shot_id": prev.shot_id,
                     "prev_speed_x": prev.playback_speed_x,
                     "speed_x": shot.playback_speed_x,
                     "delta_x": round(delta, 4),
                     "max_delta_x": ACTION_SPEED_MAX_DELTA},
                    severity="warning")

        for ev_idx, ev in enumerate(shot.events):
            etype = ev.get("type", ev.get("event"))
            if etype is None and ev.get("kind") in _KNOWN_EVENT_TYPES:
                etype = ev.get("kind")
            if not isinstance(etype, str) or not etype.strip():
                add_violation("UNKNOWN_EVENT", f"event[{ev_idx}] has no type",
                              {"event_index": ev_idx})
                continue
            etype = etype.strip().lower()
            etype = _EVENT_ALIASES.get(etype, etype)

            if etype == "move":
                eid = ev.get("entity", ev.get("id"))
                ent = end.entities.get(eid)
                if ent is None:
                    add_violation("UNKNOWN_ENTITY",
                                  f"move references unknown entity {eid!r}",
                                  {"entity": eid, "event_index": ev_idx})
                    continue
                if ent["hp_state"] == "down":
                    add_violation(
                        "DEAD_ENTITY_ACTED",
                        f"{eid} is down (hp_state='down') and cannot move.",
                        {"entity": eid, "action": "move", "event_index": ev_idx})
                    continue
                x, y, z = ent["pos"]
                if "to" in ev:
                    tx, ty, tz = _vec3(ev["to"], "to")
                elif "delta" in ev:
                    dx, dy, dz = _vec3(ev["delta"], "delta")
                    tx, ty, tz = x + dx, y + dy, z + dz
                else:
                    add_violation("INVALID_EVENT",
                                  "move needs 'to' or 'delta'",
                                  {"entity": eid, "event_index": ev_idx})
                    continue
                speed = self.max_speed_mps
                if ev.get("speed_mps") is not None:
                    speed = _num(ev["speed_mps"], "speed_mps", positive=True)
                limit = speed * duration
                dist = math.sqrt((tx - x) ** 2 + (ty - y) ** 2 + (tz - z) ** 2)
                if dist > limit + 1e-6:
                    add_violation(
                        "CONTINUITY_TELEPORT",
                        f"{eid} moves {dist:.2f}m in {duration:g}s (limit {limit:.2f}m at "
                        f"{speed:g}m/s) — beyond plausible delta / teleport.",
                        {"entity": eid, "distance_m": round(dist, 4),
                         "max_distance_m": round(limit, 4), "speed_mps": speed,
                         "event_index": ev_idx})
                ent["pos"] = (tx, ty, tz)
                if ev.get("facing_deg") is not None:
                    ent["facing_deg"] = _num(ev["facing_deg"], "facing_deg") % 360.0

            elif etype == "hit":
                attacker_id = ev.get("attacker", ev.get("by"))
                target_id = ev.get("target", ev.get("entity"))
                target = end.entities.get(target_id)
                if target is None:
                    add_violation("UNKNOWN_ENTITY",
                                  f"hit references unknown target {target_id!r}",
                                  {"entity": target_id, "event_index": ev_idx})
                    continue
                attacker = None
                if attacker_id is not None:
                    attacker = end.entities.get(attacker_id)
                    if attacker is None:
                        add_violation("UNKNOWN_ENTITY",
                                      f"hit references unknown attacker {attacker_id!r}",
                                      {"entity": attacker_id, "event_index": ev_idx})
                        continue
                    if attacker["hp_state"] == "down":
                        add_violation(
                            "DEAD_ENTITY_ACTED",
                            f"{attacker_id} is down (hp_state='down') and cannot attack.",
                            {"entity": attacker_id, "action": "hit",
                             "event_index": ev_idx})
                        continue
                if target["hp_state"] == "down":
                    add_violation(
                        "DEAD_ENTITY_ACTED",
                        f"{target_id} is already down (hp_state='down'); "
                        "reviving requires an explicit revive override.",
                        {"entity": target_id, "action": "hit_target",
                         "event_index": ev_idx})
                    continue
                cur = target["hp_state"]
                nxt = ev.get("hp_state")
                if nxt is not None:
                    if nxt not in HP_STATES:
                        add_violation("INVALID_EVENT",
                                      f"hit hp_state must be one of {HP_STATES}",
                                      {"entity": target_id, "event_index": ev_idx})
                        continue
                    if _HP_ORDER[nxt] < _HP_ORDER[cur]:
                        add_violation(
                            "INVALID_HP_TRANSITION",
                            f"{target_id} would heal from {cur!r} to {nxt!r} by a hit "
                            "(use revive with explicit override).",
                            {"entity": target_id, "from": cur, "to": nxt,
                             "event_index": ev_idx})
                        continue
                    new_state = nxt
                else:
                    new_state = HP_STATES[min(_HP_ORDER[cur] + 1, len(HP_STATES) - 1)]
                target["hp_state"] = new_state
                if new_state == "down" and target_id not in meta["defeated"]:
                    meta["defeated"].append(target_id)
                kb = ev.get("knockback_m")
                if kb is not None:
                    kb = _num(kb, "knockback_m", nonneg=True)
                    tx, ty, tz = target["pos"]
                    if attacker is not None:
                        ax, _, az = attacker["pos"]
                    else:
                        _, prot = _find_protagonist(end)
                        ax, _, az = prot["pos"] if prot is not None else (0.0, 0.0, 0.0)
                    dx, dz = tx - ax, tz - az
                    norm = math.hypot(dx, dz)
                    if norm < 1e-9:
                        dx, dz, norm = 0.0, 1.0, 1.0
                    target["pos"] = (tx + dx / norm * kb, ty, tz + dz / norm * kb)
                if ev.get("major") or ev.get("kind") in ("major_hit", "decisive_hit"):
                    meta["major_hit"] = True
                    if target_id not in meta["major_hit_targets"]:
                        meta["major_hit_targets"].append(target_id)
                if ev.get("decisive") or ev.get("decisive_clash") \
                        or ev.get("kind") == "decisive_clash":
                    meta["decisive_clash"] = True

            elif etype == "defeat":
                eid = ev.get("entity", ev.get("target"))
                ent = end.entities.get(eid)
                if ent is None:
                    add_violation("UNKNOWN_ENTITY",
                                  f"defeat references unknown entity {eid!r}",
                                  {"entity": eid, "event_index": ev_idx})
                    continue
                if ent["hp_state"] != "down":
                    ent["hp_state"] = "down"
                    if eid not in meta["defeated"]:
                        meta["defeated"].append(eid)

            elif etype == "enter":
                eid = ev.get("entity", ev.get("id"))
                if not isinstance(eid, str) or not eid:
                    add_violation("INVALID_EVENT", "enter needs an entity id",
                                  {"event_index": ev_idx})
                    continue
                existing = end.entities.get(eid)
                if existing is not None:
                    if existing["hp_state"] == "down" and not ev.get("override"):
                        add_violation(
                            "DEAD_ENTITY_ACTED",
                            f"{eid} was down and cannot re-enter without explicit override.",
                            {"entity": eid, "action": "enter", "event_index": ev_idx})
                        continue
                    if existing["hp_state"] != "down":
                        add_violation(
                            "ENTITY_ALREADY_ACTIVE",
                            f"{eid} is already in the scene.",
                            {"entity": eid, "event_index": ev_idx})
                        continue
                    if eid in end.reserve_enemy_ids:
                        end.reserve_enemy_ids.remove(eid)
                elif eid in end.reserve_enemy_ids:
                    end.reserve_enemy_ids.remove(eid)
                else:
                    add_violation(
                        "UNKNOWN_ENTITY",
                        f"enter {eid!r} must be listed in reserve_enemy_ids.",
                        {"entity": eid, "event_index": ev_idx})
                    continue
                spawn = end.reserve_spawns.get(eid)
                pos = ev.get("pos")
                if pos is None and spawn is not None:
                    pos = spawn["pos"]
                if pos is None:
                    _, prot = _find_protagonist(end)
                    dist = max(self.refill_distance_m, 1.0)
                    if prot is not None:
                        pos = [prot["pos"][0], 0.0, prot["pos"][2] + dist]
                    else:
                        pos = [0.0, 0.0, dist]
                facing = ev.get("facing_deg")
                if facing is None:
                    if spawn is not None:
                        facing = spawn["facing_deg"]
                    else:
                        _, prot = _find_protagonist(end)
                        tgt = prot["pos"] if prot is not None else (0.0, 0.0, 0.0)
                        facing = _facing_toward(_vec3(pos), tgt)
                end.entities[eid] = make_entity(
                    pos, facing, "enemy", ev.get("hp_state", "ok"),
                    ev.get("weapon"), ev.get("props"))
                entered_this_shot.append(eid)

            elif etype == "mark":
                kind = ev.get("kind", ev.get("scar", ev.get("name")))
                if not isinstance(kind, str) or not kind.strip():
                    add_violation("INVALID_EVENT", "mark needs a non-empty 'kind'",
                                  {"event_index": ev_idx})
                    continue
                pos = _vec3(ev.get("pos", [0.0, 0.0, 0.0]), "mark pos")
                scar = {"kind": kind.strip(), "pos": pos, "shot_id": shot.shot_id}
                if ev.get("label") is not None:
                    scar["label"] = str(ev["label"])
                duplicate = any(
                    s.get("kind") == scar["kind"]
                    and tuple(s.get("pos", ())) == pos
                    for s in end.scars_and_debris)
                if not duplicate:
                    end.scars_and_debris.append(scar)
                if not any(m["kind"] == scar["kind"] and m["pos"] == pos
                           for m in meta["marks_added"]):
                    meta["marks_added"].append(copy.deepcopy(scar))

            elif etype == "plant":
                anchor = ev.get("anchor", ev.get("name"))
                if not isinstance(anchor, str) or not anchor.strip():
                    add_violation("INVALID_EVENT", "plant needs a non-empty 'anchor'",
                                  {"event_index": ev_idx})
                    continue
                anchor = anchor.strip()
                if anchor not in end.callbacks["planted"]:
                    end.callbacks["planted"].append(anchor)
                if anchor not in meta["plant"]:
                    meta["plant"].append(anchor)

            elif etype == "payoff":
                anchor = ev.get("anchor", ev.get("name"))
                if not isinstance(anchor, str) or not anchor.strip():
                    add_violation("INVALID_EVENT", "payoff needs a non-empty 'anchor'",
                                  {"event_index": ev_idx})
                    continue
                anchor = anchor.strip()
                if anchor not in end.callbacks["paid_off"]:
                    end.callbacks["paid_off"].append(anchor)
                if anchor not in meta["payoff"]:
                    meta["payoff"].append(anchor)

            elif etype == "stillness":
                meta["stillness"] = True

            elif etype == "ending_hook":
                meta["ending_hook"] = True

            elif etype == "phase_shift":
                step_val = ev.get("step", ev.get("escalation", ev.get("stakes_step")))
                meta["phase_shift"] = True
                if step_val is None or isinstance(step_val, bool) \
                        or not isinstance(step_val, (int, float)):
                    add_violation(
                        "PHASE_SHIFT_WITHOUT_STEP",
                        "phase_shift needs a numeric 'step' raising the stakes.",
                        {"event_index": ev_idx})
                    continue
                step_val = float(step_val)
                if step_val < end.phase_step - 1e-9:
                    add_violation(
                        "ESCALATION_REGRESSION",
                        f"phase_shift step {step_val:g} is below the current phase step "
                        f"{end.phase_step:g} — escalation must step up.",
                        {"step": step_val, "previous_step": end.phase_step,
                         "event_index": ev_idx})
                elif step_val <= end.phase_step + 1e-9:
                    add_violation(
                        "PHASE_SHIFT_WITHOUT_STEP",
                        f"phase_shift step {step_val:g} does not rise above the current "
                        f"phase step {end.phase_step:g}.",
                        {"step": step_val, "previous_step": end.phase_step,
                         "event_index": ev_idx})
                else:
                    end.phase_step = step_val

            elif etype == "escalation":
                step_val = ev.get("step", ev.get("escalation", ev.get("stakes_step")))
                if step_val is None or isinstance(step_val, bool) \
                        or not isinstance(step_val, (int, float)):
                    add_violation("INVALID_EVENT",
                                  "escalation needs a numeric 'step'",
                                  {"event_index": ev_idx})
                    continue
                step_val = float(step_val)
                if step_val < end.phase_step - 1e-9:
                    add_violation(
                        "ESCALATION_REGRESSION",
                        f"escalation step {step_val:g} is below the current phase step "
                        f"{end.phase_step:g} — escalation must step up, not down.",
                        {"step": step_val, "previous_step": end.phase_step,
                         "event_index": ev_idx})
                else:
                    end.phase_step = max(end.phase_step, step_val)

            elif etype == "aftermath":
                meta["aftermath"] = True
                text = ev.get("consequence", ev.get("text"))
                meta["consequence"] = (str(text).strip() if text else
                                       f"aftermath in {shot.shot_id}")

            elif etype == "revive":
                eid = ev.get("entity", ev.get("target"))
                ent = end.entities.get(eid)
                if ent is None:
                    add_violation("UNKNOWN_ENTITY",
                                  f"revive references unknown entity {eid!r}",
                                  {"entity": eid, "event_index": ev_idx})
                    continue
                if ent["hp_state"] != "down":
                    add_violation("INVALID_EVENT",
                                  f"revive target {eid!r} is not down.",
                                  {"entity": eid, "event_index": ev_idx})
                    continue
                if not ev.get("override"):
                    add_violation(
                        "DEAD_ENTITY_ACTED",
                        f"{eid} is down; revive requires explicit override: true.",
                        {"entity": eid, "action": "revive", "event_index": ev_idx})
                    continue
                new_state = ev.get("hp_state", "winded")
                if new_state not in HP_STATES or new_state == "down":
                    add_violation("INVALID_EVENT",
                                  "revive hp_state must be ok|winded|injured",
                                  {"entity": eid, "event_index": ev_idx})
                    continue
                ent["hp_state"] = new_state
                if ev.get("pos") is not None:
                    ent["pos"] = _vec3(ev["pos"], "pos")
                if ev.get("facing_deg") is not None:
                    ent["facing_deg"] = _num(ev["facing_deg"], "facing_deg") % 360.0

            else:
                add_violation("UNKNOWN_EVENT",
                              f"unknown event type {etype!r}",
                              {"event_index": ev_idx, "type": etype})

        # --- 예비대 자동 투입(선택된 상한이 있을 때만) -------------------------
        auto_entered = []
        if self.auto_refill and spec is not None \
                and spec.max_simultaneous_360 is not None:
            auto_entered = self._auto_refill(end, spec)

        # --- 표면 데칼 상태 이어가기(연결된 경우만, 기본 동작은 그대로) -------
        if self.decal_system is not None:
            if self.advance_decals_on_step:
                try:
                    self.decal_system.update(duration)
                except TypeError:
                    pass
            end.decals = copy.deepcopy(
                self.decal_system.to_state().get("decals", []))

        end.shot_index = index
        end.current_shot_id = shot.shot_id

        # --- 불변식 검증(선택된 spec 이 있을 때만 상한/벽 강제) -----------------
        if spec is not None:
            active_ids = _active_enemy_ids(end)
            if spec.max_simultaneous_360 is not None \
                    and len(active_ids) > spec.max_simultaneous_360:
                add_violation(
                    "SECTOR_CAP_EXCEEDED",
                    f"{len(active_ids)} active enemies exceed "
                    f"max_simultaneous_360={spec.max_simultaneous_360} — keep the excess "
                    "in reserve/depth or defeat some first.",
                    {"count": len(active_ids), "cap": spec.max_simultaneous_360,
                     "active_ids": list(active_ids), "preset": applied_preset})
            if spec.max_front_active is not None:
                front_ids = _front_active_ids(end, spec.front_band_m)
                if len(front_ids) > spec.max_front_active:
                    add_violation(
                        "FRONT_ACTIVE_CAP_EXCEEDED",
                        f"{len(front_ids)} foreground active attackers exceed "
                        f"max_front_active={spec.max_front_active} — move the excess to "
                        "silhouette/depth/reserve.",
                        {"count": len(front_ids), "cap": spec.max_front_active,
                         "front_ids": list(front_ids), "band_m": spec.front_band_m,
                         "preset": applied_preset})
            if spec.has_walls:
                for eid, ent in end.entities.items():
                    x = ent["pos"][0]
                    if x < spec.x_min - 1e-9 or x > spec.x_max + 1e-9:
                        add_violation(
                            "CHOKEPOINT_OUT_OF_BOUNDS",
                            f"{eid} at x={x:.2f} is outside the chokepoint walls "
                            f"[{spec.x_min:.2f}, {spec.x_max:.2f}].",
                            {"entity": eid, "x": x, "x_min": spec.x_min,
                             "x_max": spec.x_max, "pos": list(ent["pos"]),
                             "preset": applied_preset})

        active_ids = _active_enemy_ids(end)
        sector_deg = spec.angular_sector_deg if spec is not None else 45.0
        front_band = spec.front_band_m if spec is not None else 1.2
        front_ids = _front_active_ids(end, front_band)

        proposal = None
        if spec is None:
            enemy_total = sum(1 for ent in end.entities.values()
                              if ent.get("role") == "enemy") + len(end.reserve_enemy_ids)
            proposal = suggest_directing_preset(
                enemy_total, terrain_width_m=self.terrain_width_m,
                stylized=self.stylized)

        errors = [v for v in violations if v["severity"] == "error"]
        warnings = [v for v in violations if v["severity"] == "warning"]
        passed = not errors
        if spec is None:
            status = "awaiting_selection"
        else:
            status = "ok" if passed else "violations"

        self.state = end.clone()
        self._shots.append(copy.deepcopy(shot))

        result = {
            "shot_id": shot.shot_id,
            "shot_index": index,
            "duration_s": duration,
            "camera_convention": shot.camera_convention or self.camera_convention,
            "status": status,
            "passed": passed,
            "selected_preset": applied_preset,
            "enforcement": spec is not None,
            "chokepoint": spec.to_dict() if spec is not None else None,
            "proposal": copy.deepcopy(proposal),
            "options": copy.deepcopy(proposal["options"]) if proposal else [],
            "prev_end_state": copy.deepcopy(prev_end),
            "start_state": start.to_dict(),
            "end_state": end.to_dict(),
            "active_enemy_count": len(active_ids),
            "front_active_count": len(front_ids),
            "reserve_remaining": len(end.reserve_enemy_ids),
            "sector_occupancy": _sector_occupancy(end, sector_deg),
            "phase_step": float(end.phase_step),
            "scars_carried": copy.deepcopy(end.to_dict()["scars_and_debris"]),
            "decals": copy.deepcopy(end.decals),
            "callbacks": copy.deepcopy(end.callbacks),
            "flags": {
                "major_hit": meta["major_hit"],
                "decisive_clash": meta["decisive_clash"],
                "stillness": meta["stillness"],
                "ending_hook": meta["ending_hook"],
                "phase_shift": meta["phase_shift"],
                "aftermath": meta["aftermath"],
            },
            "ending_hook": meta["ending_hook"],
            "marks_added": copy.deepcopy(meta["marks_added"]),
            "defeated": list(meta["defeated"]),
            "entered": list(entered_this_shot),
            "auto_entered": list(auto_entered),
            "violations": violations,
            "errors": errors,
            "warnings": warnings,
        }
        self.results.append(result)
        self._meta.append(copy.deepcopy(meta))
        return result

    add_shot = step

    def run(self, shots):
        return [self.step(shot) for shot in shots]

    def _auto_refill(self, state, spec):
        cap = spec.max_simultaneous_360
        if cap is None:
            return []
        auto = []
        _, prot = _find_protagonist(state)
        dist = max(self.refill_distance_m, spec.front_band_m + 0.5)
        while state.reserve_enemy_ids and len(_active_enemy_ids(state)) < cap:
            eid = state.reserve_enemy_ids.pop(0)
            if eid in state.entities:
                continue
            spawn = state.reserve_spawns.get(eid)
            if spawn is not None:
                pos = spawn["pos"]
                facing = spawn["facing_deg"]
            else:
                if prot is not None:
                    pos = (prot["pos"][0], 0.0, prot["pos"][2] + dist)
                    facing = _facing_toward(pos, prot["pos"])
                else:
                    pos = (0.0, 0.0, dist)
                    facing = 180.0
            state.entities[eid] = make_entity(pos, facing, "enemy", "ok")
            auto.append(eid)
        return auto

    # --- 내보내기 -----------------------------------------------------------

    def to_story_contract_beats(self):
        """`story-integrity.check_beat_contract(beats)` 호환 비트 목록.

        시나리오(상태변화) 층 전용 — 카메라·hex·dB·Hz·프레임 수 없음.
        """
        beats = []
        prev_major = False
        prev_ending = False
        prev_meta = None
        prev_shot_id = None
        for shot, res, meta in zip(self._shots, self.results, self._meta):
            beat = {
                "beat_id": shot.shot_id,
                "kind": "shot",
                "escalation": float(res["phase_step"]),
            }
            if meta["phase_shift"]:
                beat["phase_shift"] = True
            if meta["plant"]:
                beat["plant"] = list(dict.fromkeys(meta["plant"]))
            if meta["payoff"]:
                beat["payoff"] = list(dict.fromkeys(meta["payoff"]))
            if meta["major_hit"]:
                beat["major_hit"] = True
            if meta["decisive_clash"]:
                beat["decisive_clash"] = True
            if meta["stillness"]:
                beat["stillness"] = True
            if meta["ending_hook"]:
                beat["ending_hook"] = True
            if meta["aftermath"] or meta["consequence"]:
                beat["aftermath"] = True
                beat["consequence"] = (meta["consequence"]
                                       or f"aftermath in {shot.shot_id}")
            elif prev_major and not prev_ending:
                beat["aftermath"] = True
                beat["consequence"] = self._describe_aftermath(prev_meta, prev_shot_id)
            beats.append(beat)
            prev_major = meta["major_hit"]
            prev_ending = meta["ending_hook"]
            prev_meta = meta
            prev_shot_id = shot.shot_id
        return beats

    @staticmethod
    def _describe_aftermath(prev_meta, prev_shot_id):
        parts = []
        if prev_meta.get("defeated"):
            parts.append("downed " + ", ".join(prev_meta["defeated"]))
        elif prev_meta.get("major_hit_targets"):
            parts.append("reeling " + ", ".join(prev_meta["major_hit_targets"]))
        if prev_meta.get("marks_added"):
            parts.append("new marks: " + ", ".join(
                m["kind"] for m in prev_meta["marks_added"]))
        tail = "; ".join(parts) if parts else "recoil/cost carried into this shot"
        return f"aftermath of {prev_shot_id}: {tail}"

    def to_clip_gate_cards(self):
        """샷별 연속성 카드 — prev_end_state == start_state 가 다음 샷의 계약.

        #0 WORLD_LOCK / #0.5 ACTION_SPEED_NATURAL 메타데이터를 실은다(기본값
        비파괴): `entity_lock`(잠근 월드 — 개체 목록·직전 샷 id·앵커 참조),
        `generation_mode`(기본 `i2v_chained`), `playback_speed_x`(기본 `1.25`),
        `intentional_slowmo`, `intentional_fast_forward`, `speed_ramp_effect`,
        `intentional_speed_contrast`, 선택 `appearance_prop_flow`.
        `film-pipeline-mcp` `clip_gate_check` 의 `entity_lock_missing` /
        `action_speed_too_slow` 가 이 필드를 읽는다.
        """
        cards = []
        for i, res in enumerate(self.results):
            shot = self._shots[i] if i < len(self._shots) else None
            prev = None if i == 0 else copy.deepcopy(self.results[i - 1]["end_state"])
            prev_shot_id = self.results[i - 1]["shot_id"] if i > 0 else None
            start_state = res["start_state"]
            locked_entities = sorted(start_state.get("entities", {}))
            anchor = (f"{prev_shot_id}:end_frame" if prev_shot_id
                      else f"{res['shot_id']}:master_anchor")
            cards.append({
                "shot_id": res["shot_id"],
                "shot_index": res["shot_index"],
                "seq_index": res["shot_index"],
                "duration_s": res["duration_s"],
                "preset": res.get("selected_preset"),
                "status": res["status"],
                "passed": res["passed"],
                "prev_end_state": prev,
                "start_state": copy.deepcopy(start_state),
                "end_state": copy.deepcopy(res["end_state"]),
                "entity_lock": {
                    "source": "world_loop",
                    "shot_id": res["shot_id"],
                    "prev_shot_id": prev_shot_id,
                    "anchor": anchor,
                    "locked_entities": locked_entities,
                },
                "generation_mode": (shot.generation_mode if shot is not None
                                    else "i2v_chained"),
                "playback_speed_x": (shot.playback_speed_x if shot is not None
                                     else ACTION_SPEED_DEFAULT),
                "intentional_slowmo": (shot.intentional_slowmo
                                       if shot is not None else False),
                "intentional_fast_forward": (shot.intentional_fast_forward
                                             if shot is not None else False),
                "speed_ramp_effect": (shot.speed_ramp_effect
                                      if shot is not None else False),
                "intentional_speed_contrast": (shot.intentional_speed_contrast
                                               if shot is not None else False),
                "appearance_prop_flow": (copy.deepcopy(shot.appearance_prop_flow)
                                         if shot is not None else None),
                "active_enemy_count": res["active_enemy_count"],
                "front_active_count": res["front_active_count"],
                "reserve_remaining": res["reserve_remaining"],
                "ending_hook": res["ending_hook"],
                "scars_carried": copy.deepcopy(res["end_state"]["scars_and_debris"]),
                "decals_carried": copy.deepcopy(res["end_state"].get("decals", [])),
                "callbacks": copy.deepcopy(res["end_state"]["callbacks"]),
                "violations": copy.deepcopy(res["violations"]),
            })
        return cards


# ---------------------------------------------------------------------------
# 스펙(JSON) 실행 — 무상태 MCP 도구 코어
# ---------------------------------------------------------------------------


def initial_state_from_spec(spec):
    """편의 스펙(`protagonist`/`allies`/`enemies`/`reserve_enemy_ids`) → WorldState."""
    if not isinstance(spec, dict):
        raise ValueError("spec must be a dict")
    if spec.get("initial_state") is not None:
        return WorldState.from_dict(spec["initial_state"])

    entities = {}
    prot = spec.get("protagonist")
    if isinstance(prot, dict):
        pid = str(prot.get("id", "hero"))
        entities[pid] = make_entity(
            prot.get("pos", [0.0, 0.0, 0.0]), prot.get("facing_deg", 0.0),
            prot.get("role", "protagonist"), prot.get("hp_state", "ok"),
            prot.get("weapon"), prot.get("props"))
    counter = 0
    for group, role in (("allies", "ally"), ("enemies", "enemy")):
        items = spec.get(group, [])
        if isinstance(items, dict):
            items = [{"id": k, **v} for k, v in items.items()]
        if not isinstance(items, (list, tuple)):
            raise ValueError(f"{group} must be a list or dict")
        for ent in items:
            if not isinstance(ent, dict):
                raise ValueError(f"{group} entries must be dicts")
            counter += 1
            eid = ent.get("id", ent.get("name"))
            if not eid:
                eid = ("a" if role == "ally" else "e") + str(counter)
            eid = str(eid)
            if eid in entities:
                raise ValueError(f"duplicate entity id {eid!r}")
            entities[eid] = make_entity(
                ent.get("pos", [0.0, 0.0, 0.0]), ent.get("facing_deg", 0.0),
                ent.get("role", role), ent.get("hp_state", "ok"),
                ent.get("weapon"), ent.get("props"))
    state = WorldState(
        entities=entities,
        reserve_enemy_ids=list(spec.get("reserve_enemy_ids", [])),
        scars_and_debris=copy.deepcopy(spec.get("scars_and_debris", [])),
        decals=copy.deepcopy(spec.get("decals", [])),
        phase_step=spec.get("phase_step", 0.0),
        loop_index=spec.get("loop_index", 0),
        callbacks=copy.deepcopy(spec.get("callbacks",
                                          {"planted": [], "paid_off": []})),
        reserve_spawns=copy.deepcopy(spec.get("reserve_spawns", {})),
    )
    return state


def _shot_summary(res):
    return {
        "shot_id": res["shot_id"],
        "shot_index": res["shot_index"],
        "duration_s": res["duration_s"],
        "status": res["status"],
        "passed": res["passed"],
        "selected_preset": res["selected_preset"],
        "active_enemy_count": res["active_enemy_count"],
        "front_active_count": res["front_active_count"],
        "reserve_remaining": res["reserve_remaining"],
        "ending_hook": res["ending_hook"],
        "violation_codes": [v["code"] for v in res["violations"]],
        "defeated": list(res["defeated"]),
        "auto_entered": list(res["auto_entered"]),
    }


def run_world_loop_spec(spec, preset=None):
    """JSON 스펙 한 벌로 멀티샷 루프를 무상태 실행하고 검증 요약을 반환한다.

    `preset` 이 None/빈 문자열이고 스펙에도 선택된 프리셋/조건이 없으면
    상한·벽을 강제하지 않고 `status: "awaiting_selection"` + proposal 을 돌려준다.
    """
    if isinstance(spec, str):
        spec = json.loads(spec)
    if not isinstance(spec, dict):
        raise ValueError("spec must be a JSON object")

    state = initial_state_from_spec(spec)
    p = preset if preset not in (None, "") else spec.get("preset")
    p = normalize_preset(p)

    common = {
        "camera_convention": spec.get("camera_convention"),
        "max_speed_mps": spec.get("max_speed_mps", 8.0),
        "auto_refill": spec.get("auto_refill", True),
        "refill_distance_m": spec.get("refill_distance_m", 4.0),
        "terrain_width_m": spec.get("terrain_width_m"),
        "stylized": bool(spec.get("stylized", False)),
    }
    chokepoint = spec.get("chokepoint")
    if chokepoint is not None:
        loop = WorldLoop(state=state, spec=chokepoint, **common)
    else:
        loop = WorldLoop(state=state, preset=p, **common)

    raw_shots = spec.get("shots", [])
    if not isinstance(raw_shots, (list, tuple)):
        raise ValueError("shots must be a list")
    shots = []
    for i, sd in enumerate(raw_shots):
        if isinstance(sd, ShotStep):
            shots.append(sd)
            continue
        if not isinstance(sd, dict):
            raise ValueError(f"shots[{i}] must be a dict")
        data = copy.deepcopy(sd)
        data.setdefault("shot_id", f"shot_{i + 1}")
        shots.append(ShotStep.from_dict(data))

    results = loop.run(shots)
    all_violations = [v for r in results for v in r["violations"]]
    errors = [v for v in all_violations if v["severity"] == "error"]
    warnings = [v for v in all_violations if v["severity"] == "warning"]
    passed = not errors

    awaiting = any(r["status"] == "awaiting_selection" for r in results)
    if not results and loop.preset is None:
        awaiting = True

    proposal = None
    if awaiting:
        awaiting_results = [r for r in results
                            if r["status"] == "awaiting_selection" and r.get("proposal")]
        if awaiting_results:
            proposal = copy.deepcopy(awaiting_results[-1]["proposal"])
        else:
            enemy_total = sum(1 for ent in loop.state.entities.values()
                              if ent.get("role") == "enemy") + len(loop.state.reserve_enemy_ids)
            proposal = suggest_directing_preset(
                enemy_total, terrain_width_m=loop.terrain_width_m,
                stylized=loop.stylized)
        status = "awaiting_selection"
    elif errors:
        status = "violations"
    else:
        status = "ok"

    return {
        "schema": LOOP_SCHEMA,
        "ok": True,
        "status": status,
        "passed": passed,
        "selected_preset": loop.preset,
        "presets_used": sorted({r["selected_preset"] for r in results
                                if r.get("selected_preset")}),
        "proposal": proposal,
        "options": copy.deepcopy(proposal["options"]) if proposal else [],
        "shot_count": len(results),
        "shots": [_shot_summary(r) for r in results],
        "violations": all_violations,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "beats": loop.to_story_contract_beats(),
        "clip_gate_cards": loop.to_clip_gate_cards(),
        "final_state": loop.state.to_dict(),
    }
