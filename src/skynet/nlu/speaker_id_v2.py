"""Multi-user trusted timbre verification store & role policy (`runtime-<profile>/speaker_passport.json`).

Design invariants:
- 100% pure Python stdlib (0 numpy/onnxruntime/torch imports inside `src/skynet/`).
- Strictly R42-isolated in `runtime-<profile>/speaker_passport.json` (`0` writes inside `foundation-*`),
  guarded against symlinks, junctions, and NTFS reparse points (`_check_safe_runtime_file`),
  with atomic `.tmp` + `fsync` + `os.replace` writes.
- Toggling `enabled = False` NEVER deletes or clears saved `profiles` or their `embeddings`,
  so the owner can disable voice verification in 1 click when hoarse/sick and re-enable it later.
- Up to 5 named profiles (`role in {"owner", "guest"}`), up to 8 L2-normalized embeddings per profile
  (3 enrollment phrases + extra `+ Образец` samples for a 2nd mic, whisper, or cold).
- Safety invariant: cannot leave active `"guest"` profiles without at least one active `"owner"` profile.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import secrets
from typing import Iterable, Sequence

from .. import profile as skynet_profile

SPEAKER_PASSPORT_FILENAME = "speaker_passport.json"
SPEAKER_PASSPORT_SCHEMA = "sv-speaker-passport-v2"

MAX_SPEAKER_PROFILES = 5
MAX_SAMPLES_PER_PROFILE = 8
MIN_SPEAKER_NAME_CHARS = 1
MAX_SPEAKER_NAME_CHARS = 32

VALID_SPEAKER_ROLES: tuple[str, ...] = ("owner", "guest")
DEFAULT_SPEAKER_ROLE = "owner"
ROLE_LABELS_RU: dict[str, str] = {
    "owner": "Владелец",
    "guest": "Домашний",
}
ROLE_FULL_LABELS_RU: dict[str, str] = {
    "owner": "Владелец · полный доступ",
    "guest": "Домашний · без системных действий",
}

VALID_SPEAKER_STRICTNESS: tuple[str, ...] = ("soft", "standard", "strict")
DEFAULT_SPEAKER_STRICTNESS = "soft"
STRICTNESS_LABELS_RU: dict[str, str] = {
    "soft": "Мягкий · прощает простуду и шёпот",
    "standard": "Стандартный",
    "strict": "Строгий",
}

# Calibrated cosine similarity thresholds for 192-dim 3D-Speaker / WeSpeaker CAM++ embeddings:
# empirical same-speaker = 0.72..0.92 (hoarse/noisy ~0.50..0.65), cross-speaker = 0.03..0.28.
STRICTNESS_THRESHOLDS: dict[str, float] = {
    "soft": 0.46,
    "standard": 0.55,
    "strict": 0.64,
}
SHORT_UTTERANCE_THRESHOLD_DELTA = 0.05
SHORT_UTTERANCE_MAX_SEC = 0.80

STAGE_STRANGER_HINT_RU = (
    "Голос не узнан (фильтр тембра активен — при простуде можно выключить тумблером в Настройках)"
)
NO_OWNER_PASSTHROUGH_HINT_RU = "Запишите хотя бы один голос владельца"

EXPERIMENTAL_SPEAKER_ID_LOCKED: bool = True
SPEAKER_ID_LOCKED_REPLY_RU = (
    "Проверка тембра (Speaker ID) временно отключена и находится на доработке."
)
SPEAKER_ID_LOCKED_HEADER_RU = (
    "ДОВЕРЕННЫЕ ГОЛОСА · SPEAKER ID (ВРЕМЕННО ОТКЛЮЧЕНО · В ДОРАБОТКЕ)"
)
SPEAKER_ID_LOCKED_EXPLAIN_RU = (
    "Функция временно отключена и заблокирована до переработки ручной записи голоса "
    "(Старт / Стоп без таймера). Микрофон работает без ограничений."
)
EXPERIMENTAL_LOCKED_TOOLTIP_RU = "Временно отключено · находится в доработке"


def is_speaker_id_locked_v2() -> bool:
    return bool(EXPERIMENTAL_SPEAKER_ID_LOCKED)


@contextmanager
def unlock_experimental_speaker_id_for_tests():
    """Temporarily unlock runtime Speaker ID gate in unit tests while keeping default locked."""
    global EXPERIMENTAL_SPEAKER_ID_LOCKED
    prev = EXPERIMENTAL_SPEAKER_ID_LOCKED
    EXPERIMENTAL_SPEAKER_ID_LOCKED = False
    try:
        yield
    finally:
        EXPERIMENTAL_SPEAKER_ID_LOCKED = prev

GUEST_RESTRICTED_SKILLS: frozenset[str] = frozenset(
    {
        "EMPTY_RECYCLE_BIN",
        "LOCK_SCREEN",
        "CLOSE_APP",
        "CLOSE_ACTIVE_WINDOW",
        "EXIT_SKYNETVS",
        "RESTART_SKYNETVS",
        "VOICE_UPDATE_CHECK",
        "DEVTUNNEL",
    }
)

_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
_WAKE_PREFIX_RE = re.compile(r"(?i)^\s*(?:эй\s*,?\s*)?(?:скайнет|skynet)(?:\s*vs)?[\s,.:;!?—–-]+")

_STOP_WORDS_SET: frozenset[str] = frozenset(
    {
        "стоп",
        "замолчи",
        "тихо",
        "хватит",
        "молчи",
        "остановись",
        "прекрати",
        "не говори",
        "пауза речи",
    }
)
_ASK_REJECT_WORDS_SET: frozenset[str] = frozenset(
    {
        "отмена",
        "отменить",
        "отмени",
        "нет",
        "не надо",
        "не нужно",
        "отбой",
    }
)

_TOGGLE_OFF_CMD_RE = re.compile(
    r"(?i)^\s*(?:пожалуйста[\s,]+)?(?:отключи|выключи|деактивируй|убери|сними)\s+"
    r"(?:проверку\s+(?:голоса|тембра)|фильтр\s+(?:голоса|тембра)|доверенные\s+голоса|speaker\s*id)"
    r"(?:\s+сейчас|\s+временно)?[\s.!?]*$"
)
_TOGGLE_ON_CMD_RE = re.compile(
    r"(?i)^\s*(?:пожалуйста[\s,]+)?(?:включи|активируй|верни)\s+"
    r"(?:проверку\s+(?:голоса|тембра)|фильтр\s+(?:голоса|тембра)|доверенные\s+голоса|speaker\s*id)"
    r"[\s.!?]*$"
)


# ---------------------------------------------------------------------------
# R42 & Reparse-Point Safety Guard
# ---------------------------------------------------------------------------

def speaker_passport_path(profile_path: Path) -> Path:
    prof = Path(profile_path).resolve(strict=False)
    return skynet_profile.runtime_dir(prof) / SPEAKER_PASSPORT_FILENAME


def _check_safe_runtime_file(profile_path: Path, target_path: Path) -> None:
    prof = Path(profile_path).resolve(strict=False)
    rt = skynet_profile.runtime_dir(prof)
    tgt = Path(target_path)
    if tgt.parent != rt:
        raise ValueError("unsafe_speaker_passport_path")
    for part in (*reversed(rt.parents), rt, tgt):
        if os.path.lexists(part):
            if part.is_symlink():
                raise ValueError("symlink_speaker_passport_path")
            is_junc = getattr(part, "is_junction", None)
            if callable(is_junc) and is_junc():
                raise ValueError("junction_speaker_passport_path")
            st = os.lstat(part)
            if getattr(st, "st_file_attributes", 0) & 0x400:
                raise ValueError("reparse_speaker_passport_path")


# ---------------------------------------------------------------------------
# Pure-Stdlib Vector Math & Sanitization
# ---------------------------------------------------------------------------

def sanitize_speaker_name(name: str) -> str:
    cleaned = _CTRL_CHARS_RE.sub(" ", str(name or ""))
    cleaned = " ".join(cleaned.split()).strip()
    if len(cleaned) > MAX_SPEAKER_NAME_CHARS:
        cleaned = cleaned[:MAX_SPEAKER_NAME_CHARS].rstrip()
    return cleaned


def normalize_embedding_v2(vec: Sequence[float] | None, *, round_digits: int | None = None) -> tuple[float, ...] | None:
    if vec is None:
        return None
    try:
        vals = [float(x) for x in vec]
    except (TypeError, ValueError):
        return None
    if len(vals) < 16 or any((not math.isfinite(x)) for x in vals):
        return None
    sq = sum(x * x for x in vals)
    if sq <= 1e-20:
        return None
    inv = 1.0 / math.sqrt(sq)
    unit = [x * inv for x in vals]
    if round_digits is not None:
        rounded = [round(x, int(round_digits)) for x in unit]
        sq2 = sum(x * x for x in rounded)
        if sq2 <= 1e-20:
            return None
        return tuple(rounded)
    return tuple(unit)


def compute_l2_centroid_v2(embeddings: Sequence[Sequence[float]]) -> tuple[float, ...]:
    valid: list[tuple[float, ...]] = []
    dim: int | None = None
    for e in embeddings:
        u = normalize_embedding_v2(e)
        if u is None:
            continue
        if dim is None:
            dim = len(u)
        if len(u) == dim:
            valid.append(u)
    if not valid or dim is None:
        return ()
    acc = [0.0] * dim
    for u in valid:
        for i, v in enumerate(u):
            acc[i] += v
    normed = normalize_embedding_v2(acc)
    return normed if normed is not None else valid[0]


def cosine_similarity_v2(a: Sequence[float], b: Sequence[float]) -> float:
    ua = normalize_embedding_v2(a)
    ub = normalize_embedding_v2(b)
    if ua is None or ub is None or len(ua) != len(ub):
        return 0.0
    dot = sum(x * y for x, y in zip(ua, ub))
    return max(-1.0, min(1.0, float(dot)))


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Dataclasses: SpeakerProfile & SpeakerVerifyDecision
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SpeakerProfile:
    profile_id: str
    name: str
    role: str  # "owner" | "guest"
    enabled: bool = True
    created_at: str = ""
    embeddings: tuple[tuple[float, ...], ...] = ()

    @property
    def centroid(self) -> tuple[float, ...]:
        return compute_l2_centroid_v2(self.embeddings)

    @property
    def sample_count(self) -> int:
        return len(self.embeddings)

    @property
    def role_label_ru(self) -> str:
        return ROLE_LABELS_RU.get(self.role, "Домашний")

    def to_dict(self) -> dict:
        return {
            "profile_id": self.profile_id,
            "name": self.name,
            "role": self.role if self.role in VALID_SPEAKER_ROLES else "guest",
            "enabled": bool(self.enabled),
            "created_at": self.created_at or _utc_now_iso(),
            "embeddings": [[round(float(v), 5) for v in emb] for emb in self.embeddings],
        }


@dataclass(frozen=True)
class SpeakerVerifyDecision:
    decision: str  # "passthrough" | "accepted" | "rejected"
    allowed: bool
    matched_profile: SpeakerProfile | None = None
    speaker_name: str = ""
    speaker_role: str = ""  # "owner" | "guest" | ""
    best_score: float = 0.0
    threshold: float = 0.0
    best_candidate_name: str = ""
    reason: str = ""
    hint_ru: str = ""


# ---------------------------------------------------------------------------
# Speaker Passport Store (`runtime-<profile>/speaker_passport.json`)
# ---------------------------------------------------------------------------

class SpeakerPassportStoreV2:
    """R42-clean multi-user speaker passport store (up to 5 named profiles, up to 8 samples each)."""

    def __init__(self, profile_path: Path) -> None:
        self.profile_path = Path(profile_path).resolve(strict=False)
        self._enabled: bool = False
        self._strictness: str = DEFAULT_SPEAKER_STRICTNESS
        self._profiles: list[SpeakerProfile] = []
        self.reload()

    @property
    def path(self) -> Path:
        return speaker_passport_path(self.profile_path)

    @property
    def enabled(self) -> bool:
        return bool(self._enabled)

    @property
    def strictness(self) -> str:
        return self._strictness

    @property
    def profiles(self) -> list[SpeakerProfile]:
        return list(self._profiles)

    def active_profiles(self) -> list[SpeakerProfile]:
        return [p for p in self._profiles if p.enabled and len(p.embeddings) > 0]

    def has_active_owner(self) -> bool:
        return any(p.role == "owner" for p in self.active_profiles())

    def reload(self) -> None:
        p = self.path
        self._enabled = False
        self._strictness = DEFAULT_SPEAKER_STRICTNESS
        self._profiles = []
        if not os.path.lexists(p):
            return
        _check_safe_runtime_file(self.profile_path, p)
        if not p.is_file():
            return
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(doc, dict):
            return
        raw_en = doc.get("enabled", False)
        self._enabled = raw_en if type(raw_en) is bool else False
        raw_st = str(doc.get("strictness") or DEFAULT_SPEAKER_STRICTNESS).strip().lower()
        self._strictness = raw_st if raw_st in VALID_SPEAKER_STRICTNESS else DEFAULT_SPEAKER_STRICTNESS

        loaded: list[SpeakerProfile] = []
        raw_profiles = doc.get("profiles")
        if isinstance(raw_profiles, list):
            seen_ids: set[str] = set()
            for item in raw_profiles[:MAX_SPEAKER_PROFILES]:
                if not isinstance(item, dict):
                    continue
                pid = sanitize_speaker_name(str(item.get("profile_id") or "")) or f"spk-{secrets.token_hex(4)}"
                if pid in seen_ids:
                    pid = f"spk-{secrets.token_hex(4)}"
                seen_ids.add(pid)
                nm = sanitize_speaker_name(str(item.get("name") or ""))
                if not nm:
                    continue
                role = str(item.get("role") or "guest").strip().lower()
                if role not in VALID_SPEAKER_ROLES:
                    role = "guest"
                p_en = item.get("enabled", True)
                p_enabled = p_en if type(p_en) is bool else True
                created = str(item.get("created_at") or _utc_now_iso()).strip()
                raw_embs = item.get("embeddings")
                embs: list[tuple[float, ...]] = []
                dim: int | None = None
                if isinstance(raw_embs, list):
                    for raw_vec in raw_embs[:MAX_SAMPLES_PER_PROFILE]:
                        if isinstance(raw_vec, (list, tuple)):
                            u = normalize_embedding_v2(raw_vec)
                            if u is not None and (dim is None or len(u) == dim):
                                dim = len(u)
                                embs.append(u)
                loaded.append(
                    SpeakerProfile(
                        profile_id=pid,
                        name=nm,
                        role=role,
                        enabled=p_enabled,
                        created_at=created,
                        embeddings=tuple(embs),
                    )
                )
        # Safety repair on load: never allow active guests without an active owner
        active_owners = [pr for pr in loaded if pr.enabled and pr.role == "owner" and pr.embeddings]
        active_guests = [pr for pr in loaded if pr.enabled and pr.role == "guest" and pr.embeddings]
        if active_guests and not active_owners:
            loaded = [
                SpeakerProfile(
                    profile_id=pr.profile_id,
                    name=pr.name,
                    role=pr.role,
                    enabled=(False if pr.role == "guest" else pr.enabled),
                    created_at=pr.created_at,
                    embeddings=pr.embeddings,
                )
                for pr in loaded
            ]
        self._profiles = loaded

    def save(self) -> Path:
        p = self.path
        _check_safe_runtime_file(self.profile_path, p)
        p.parent.mkdir(parents=True, exist_ok=True)
        _check_safe_runtime_file(self.profile_path, p)
        payload = {
            "schema": SPEAKER_PASSPORT_SCHEMA,
            "enabled": bool(self._enabled),
            "strictness": self._strictness,
            "profiles": [pr.to_dict() for pr in self._profiles[:MAX_SPEAKER_PROFILES]],
        }
        raw = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        tmp = p.parent / f".{SPEAKER_PASSPORT_FILENAME}.{secrets.token_hex(4)}.tmp"
        _check_safe_runtime_file(self.profile_path, tmp)
        try:
            with tmp.open("wb") as fh:
                fh.write(raw)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, p)
        finally:
            if os.path.lexists(tmp):
                try:
                    tmp.unlink()
                except OSError:
                    pass
        return p

    def set_enabled(self, enabled: bool) -> bool:
        """Toggle master Speaker ID switch instantly WITHOUT modifying or clearing saved profiles."""
        self._enabled = bool(enabled)
        self.save()
        return self._enabled

    def set_strictness(self, strictness: str) -> str:
        norm = str(strictness or DEFAULT_SPEAKER_STRICTNESS).strip().lower()
        if norm not in VALID_SPEAKER_STRICTNESS:
            norm = DEFAULT_SPEAKER_STRICTNESS
        self._strictness = norm
        self.save()
        return self._strictness

    @staticmethod
    def _violates_owner_invariant(candidate_profiles: Sequence[SpeakerProfile], *, master_enabled: bool = False) -> str | None:
        active = [pr for pr in candidate_profiles if pr.enabled and len(pr.embeddings) > 0]
        active_owners = [pr for pr in active if pr.role == "owner"]
        active_guests = [pr for pr in active if pr.role == "guest"]
        if active_guests and not active_owners:
            return "Нельзя оставить активными только домашние профили без хотя бы одного голоса владельца."
        if master_enabled and candidate_profiles and not active_owners:
            return "При включённой проверке голоса должен оставаться хотя бы один активный профиль владельца."
        return None

    def add_profile(
        self,
        name: str,
        role: str,
        embeddings: Iterable[Sequence[float]],
        *,
        enabled: bool = True,
    ) -> tuple[SpeakerProfile | None, str]:
        if len(self._profiles) >= MAX_SPEAKER_PROFILES:
            return None, f"Достигнут лимит профилей голоса ({MAX_SPEAKER_PROFILES})."
        clean_name = sanitize_speaker_name(name)
        if len(clean_name) < MIN_SPEAKER_NAME_CHARS:
            return None, "Введите имя профиля голоса (от 1 до 32 символов)."
        norm_role = str(role or DEFAULT_SPEAKER_ROLE).strip().lower()
        if norm_role not in VALID_SPEAKER_ROLES:
            return None, "Недопустимая роль профиля голоса."

        norm_embs: list[tuple[float, ...]] = []
        dim: int | None = None
        for raw_vec in embeddings:
            u = normalize_embedding_v2(raw_vec)
            if u is None:
                continue
            if dim is None:
                dim = len(u)
            elif len(u) != dim:
                return None, "Несовместимая размерность голосового образца."
            if len(norm_embs) < MAX_SAMPLES_PER_PROFILE:
                norm_embs.append(u)
        if not norm_embs:
            return None, "Не удалось выделить голосовой образец. Произнесите фразу чётче."

        new_prof = SpeakerProfile(
            profile_id=f"spk-{secrets.token_hex(4)}",
            name=clean_name,
            role=norm_role,
            enabled=bool(enabled),
            created_at=_utc_now_iso(),
            embeddings=tuple(norm_embs),
        )
        candidate = [*self._profiles, new_prof]
        err = self._violates_owner_invariant(candidate, master_enabled=self._enabled)
        if err is not None:
            return None, err
        self._profiles = candidate
        self.save()
        return new_prof, ""

    def append_sample(
        self,
        profile_id: str,
        embedding: Sequence[float],
    ) -> tuple[SpeakerProfile | None, str]:
        u = normalize_embedding_v2(embedding)
        if u is None:
            return None, "Не удалось выделить тембр голоса из записи."
        pid = str(profile_id or "").strip()
        updated_prof: SpeakerProfile | None = None
        new_list: list[SpeakerProfile] = []
        for pr in self._profiles:
            if pr.profile_id != pid:
                new_list.append(pr)
                continue
            if len(pr.embeddings) >= MAX_SAMPLES_PER_PROFILE:
                return None, f"У профиля «{pr.name}» уже записано максимум образцов ({MAX_SAMPLES_PER_PROFILE})."
            if pr.embeddings and len(pr.embeddings[0]) != len(u):
                return None, "Несовместимая размерность голосового образца."
            updated_prof = SpeakerProfile(
                profile_id=pr.profile_id,
                name=pr.name,
                role=pr.role,
                enabled=pr.enabled,
                created_at=pr.created_at,
                embeddings=(*pr.embeddings, u),
            )
            new_list.append(updated_prof)
        if updated_prof is None:
            return None, "Профиль голоса не найден."
        self._profiles = new_list
        self.save()
        return updated_prof, ""

    def set_profile_enabled(self, profile_id: str, enabled: bool) -> tuple[bool, str]:
        pid = str(profile_id or "").strip()
        found = False
        candidate: list[SpeakerProfile] = []
        for pr in self._profiles:
            if pr.profile_id == pid:
                found = True
                candidate.append(
                    SpeakerProfile(
                        profile_id=pr.profile_id,
                        name=pr.name,
                        role=pr.role,
                        enabled=bool(enabled),
                        created_at=pr.created_at,
                        embeddings=pr.embeddings,
                    )
                )
            else:
                candidate.append(pr)
        if not found:
            return False, "Профиль голоса не найден."
        err = self._violates_owner_invariant(candidate, master_enabled=self._enabled)
        if err is not None:
            return False, err
        self._profiles = candidate
        self.save()
        return True, ""

    def set_profile_role(self, profile_id: str, role: str) -> tuple[bool, str]:
        norm_role = str(role or "").strip().lower()
        if norm_role not in VALID_SPEAKER_ROLES:
            return False, "Недопустимая роль профиля."
        pid = str(profile_id or "").strip()
        found = False
        candidate: list[SpeakerProfile] = []
        for pr in self._profiles:
            if pr.profile_id == pid:
                found = True
                candidate.append(
                    SpeakerProfile(
                        profile_id=pr.profile_id,
                        name=pr.name,
                        role=norm_role,
                        enabled=pr.enabled,
                        created_at=pr.created_at,
                        embeddings=pr.embeddings,
                    )
                )
            else:
                candidate.append(pr)
        if not found:
            return False, "Профиль голоса не найден."
        err = self._violates_owner_invariant(candidate, master_enabled=self._enabled)
        if err is not None:
            return False, err
        self._profiles = candidate
        self.save()
        return True, ""

    def delete_profile(self, profile_id: str) -> tuple[bool, str]:
        pid = str(profile_id or "").strip()
        candidate = [pr for pr in self._profiles if pr.profile_id != pid]
        if len(candidate) == len(self._profiles):
            return False, "Профиль голоса не найден."
        err = self._violates_owner_invariant(candidate, master_enabled=self._enabled)
        if err is not None:
            return False, err
        self._profiles = candidate
        self.save()
        return True, ""

    def verify(
        self,
        emb: Sequence[float] | None,
        *,
        duration_s: float = 1.5,
        is_short_utterance: bool = False,
    ) -> SpeakerVerifyDecision:
        return verify_speaker_embedding(
            self,
            emb,
            duration_s=duration_s,
            is_short_utterance=is_short_utterance,
        )


# ---------------------------------------------------------------------------
# Multi-Profile Cosine Verification & Role Security Rules
# ---------------------------------------------------------------------------

def verify_speaker_embedding(
    store: SpeakerPassportStoreV2,
    emb: Sequence[float] | None,
    *,
    duration_s: float = 1.5,
    is_short_utterance: bool = False,
) -> SpeakerVerifyDecision:
    """Verify `emb` against all active profiles using `max(cosine(emb, centroid), max_i cosine(emb, sample_i))`."""
    if not bool(getattr(store, "enabled", False)):
        return SpeakerVerifyDecision(
            decision="passthrough",
            allowed=True,
            matched_profile=None,
            speaker_name="",
            speaker_role="owner",
            best_score=0.0,
            threshold=0.0,
            reason="disabled",
            hint_ru="",
        )

    profiles = list(getattr(store, "profiles", ()))
    active = [p for p in profiles if p.enabled and len(p.embeddings) > 0]
    active_owners = [p for p in active if p.role == "owner"]
    if not active or not active_owners:
        return SpeakerVerifyDecision(
            decision="passthrough",
            allowed=True,
            matched_profile=None,
            speaker_name="",
            speaker_role="owner",
            best_score=0.0,
            threshold=0.0,
            reason="no_active_owner",
            hint_ru=NO_OWNER_PASSTHROUGH_HINT_RU,
        )

    strictness = str(getattr(store, "strictness", DEFAULT_SPEAKER_STRICTNESS) or DEFAULT_SPEAKER_STRICTNESS).lower()
    base_thr = STRICTNESS_THRESHOLDS.get(strictness, STRICTNESS_THRESHOLDS[DEFAULT_SPEAKER_STRICTNESS])
    is_short = bool(is_short_utterance or float(duration_s) < SHORT_UTTERANCE_MAX_SEC)
    eff_thr = round(max(0.25, base_thr - (SHORT_UTTERANCE_THRESHOLD_DELTA if is_short else 0.0)), 4)

    unit = normalize_embedding_v2(emb)
    if unit is None:
        return SpeakerVerifyDecision(
            decision="rejected",
            allowed=False,
            matched_profile=None,
            speaker_name="",
            speaker_role="",
            best_score=0.0,
            threshold=eff_thr,
            reason="missing_embedding",
            hint_ru=STAGE_STRANGER_HINT_RU,
        )

    best_prof: SpeakerProfile | None = None
    best_score = -1.0
    for prof in active:
        cent = prof.centroid
        c_sim = cosine_similarity_v2(unit, cent) if cent else -1.0
        s_sim = max((cosine_similarity_v2(unit, s) for s in prof.embeddings), default=-1.0)
        score = max(c_sim, s_sim)
        # Tie-break slightly in favor of owner if identical to 4 decimals
        if score > best_score + 1e-6 or (
            abs(score - best_score) <= 1e-6 and prof.role == "owner" and (best_prof is None or best_prof.role != "owner")
        ):
            best_score = score
            best_prof = prof

    clamped_best = round(max(0.0, float(best_score)), 4)
    if best_prof is not None and best_score >= eff_thr:
        return SpeakerVerifyDecision(
            decision="accepted",
            allowed=True,
            matched_profile=best_prof,
            speaker_name=best_prof.name,
            speaker_role=best_prof.role,
            best_score=clamped_best,
            threshold=eff_thr,
            best_candidate_name=best_prof.name,
            reason="matched",
            hint_ru="",
        )

    return SpeakerVerifyDecision(
        decision="rejected",
        allowed=False,
        matched_profile=None,
        speaker_name="",
        speaker_role="",
        best_score=clamped_best,
        threshold=eff_thr,
        best_candidate_name=best_prof.name if best_prof is not None else "",
        reason="below_threshold",
        hint_ru=STAGE_STRANGER_HINT_RU,
    )


def is_unconditional_stop_or_cancel_v2(text: str, *, has_active_ask: bool = False) -> bool:
    """Rule 1: Interruption/stop commands («стоп», «замолчи», «тихо», «хватит») and ASK reject ALWAYS pass."""
    raw = " ".join(str(text or "").strip().split())
    if not raw:
        return False
    body = _WAKE_PREFIX_RE.sub("", raw).strip()
    norm = " ".join(body.lower().replace("ё", "е").strip(" .,!?;:—–-«»\"'").split())
    if not norm:
        return False
    if norm in _STOP_WORDS_SET:
        return True
    if has_active_ask and norm in _ASK_REJECT_WORDS_SET:
        return True
    return False


def is_guest_restricted_skill_v2(skill: str) -> bool:
    sk = str(skill or "").strip().upper()
    if not sk:
        return False
    if sk in GUEST_RESTRICTED_SKILLS or sk.startswith("DEVTUNNEL"):
        return True
    return False


def format_guest_restriction_reply_ru(speaker_name: str = "") -> str:
    clean = sanitize_speaker_name(speaker_name)
    if clean:
        return f"{clean}, это системное действие доступно только владельцу."
    return "Это системное действие доступно только владельцу."


def parse_speaker_filter_toggle_command_v2(text: str) -> bool | None:
    """Parse explicit command to disable (`False`) or enable (`True`) Speaker ID verification."""
    raw = " ".join(str(text or "").strip().split())
    if len(raw) < 10:
        return None
    body = _WAKE_PREFIX_RE.sub("", raw).strip()
    if not body:
        return None
    norm = body.replace("ё", "е")
    if _TOGGLE_OFF_CMD_RE.match(norm):
        return False
    if _TOGGLE_ON_CMD_RE.match(norm):
        return True
    return None
