"""Generate pre-baked 100% offline Russian neural voice bank `skynet-voice-v1` on RTX 5070 Ti.

Synthesizes ~300-340+ unique phrases in ONE GPU pass using SkynetESpeechEngine (FP16, nfe_step=24):
- All EDGE_PREWARM_PHRASES (normalized via normalize_for_tts_ru)
- All conversational & gaming reply variants from reply_variants_v2.py
- Open / close / ASK / not-open phrases for Top-45 popular apps & games from App Atlas
- Core greetings & diagnostic preview phrases

Outputs into C:\\Project\\SkynetVS\\models\\vendor\\skynet-voice-v1\\:
- voice_bank.json          (index mapping normalized lookup keys -> offsets & byte lengths)
- voice_bank_hall.bin      (24000 Hz mono int16 PCM, Mainframe Hall, <= 36 MiB)
- voice_bank_dry.bin       (24000 Hz mono int16 PCM, Dry Cinema, total <= 65 MiB)
And registers C:\\Project\\SkynetVS\\models\\registry\\skynet-voice-v1.json.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_DIR = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\voice-engine-v23")
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "ops"))
sys.path.insert(0, str(RUNTIME_DIR))

import numpy as np
import scipy.signal as sps

from skynet.assets import sha, tree
from skynet.nlu.app_atlas import get_atlas_entries
from skynet.nlu.reply_variants_v2 import all_bank_phrases
from skynet.nlu.tts_norm_ru import normalize_for_tts_ru
from skynet.sound import EDGE_PREWARM_PHRASES
from vault import REGISTRY, STORE, freeze

DEST_REL = "vendor/skynet-voice-v1"
DEST_DIR = STORE / DEST_REL
MAX_HALL_BYTES = 36 * 1024 * 1024
MAX_TOTAL_BYTES = 65 * 1024 * 1024

# Top-45 popular apps and games (spoken Russian names matching Atlas + core Windows apps)
TOP_APPS_SPOKEN_RU: tuple[str, ...] = (
    "Стим",
    "Дискорд",
    "Телеграм",
    "Эклипс",
    "Гугл Хром",
    "Яндекс Браузер",
    "Яндекс Музыка",
    "Ви Эс Код",
    "Блокнот",
    "Проводник",
    "Калькулятор",
    "Диспетчер задач",
    "О Би Эс Студио",
    "Спотифай",
    "Лига Легенд",
    "Дота два",
    "Контр-Страйк два",
    "Валорант",
    "Райот Клиент",
    "Эпик Геймс",
    "Батл Нет",
    "Пайчарм",
    "Курсор",
    "Антигравити",
    "Обсидиан",
    "Файрфокс",
    "Опера",
    "Майкрософт Эдж",
    "Брейв",
    "Ворд",
    "Эксель",
    "Пауэрпоинт",
    "Пейнт",
    "Ви Эл Си",
    "Блендер",
    "Терминал",
    "Пауэршелл",
    "Командная строка",
    "Ватсап",
    "Вайбер",
    "Фотошоп",
    "Премьер Про",
    "Майнкрафт",
    "Ведьмак три",
    "Киберпанк",
)

EXTRA_CORE_PHRASES: tuple[str, ...] = (
    "Скайнет на связи.",
    "Проверка локального голоса Скайнет.",
    "Проверка голоса Скайнет пройдена.",
    "Открыла Стим.",
    "Открыла Дискорд.",
    "Открыла Телеграм.",
    "Открыла Эклипс.",
    "Открыла Блокнот.",
    "Открыла браузер.",
    "Доступна новая версия, но сейчас запущен стендовый режим.",
    "Не удалось открыть папку снимков.",
    "Не удалось открыть папку записей.",
)


def voice_lookup_key(normalized_text: str) -> str:
    s = str(normalized_text or "").strip().lower()
    s = re.sub(r"[^а-яёa-z0-9\s\-]+", " ", s)
    return " ".join(s.split())


def collect_bank_phrases() -> list[tuple[str, str]]:
    """Return deduplicated list of `(lookup_key, normalized_tts_text)` preserving priority order."""
    ordered: dict[str, str] = {}

    def _add(raw_phrase: str) -> None:
        norm = normalize_for_tts_ru(raw_phrase)
        if not norm:
            return
        key = voice_lookup_key(norm)
        if not key:
            return
        if key not in ordered:
            ordered[key] = norm

    # 1. All EDGE_PREWARM_PHRASES
    for ph in EDGE_PREWARM_PHRASES:
        _add(ph)

    # 2. All conversational + gaming variants from reply_variants_v2
    for ph in all_bank_phrases():
        _add(ph)

    # 3. Extra core & preview phrases
    for ph in EXTRA_CORE_PHRASES:
        _add(ph)

    # 4. Top-45 apps/games (open, close, ASK, not-open)
    for app_ru in TOP_APPS_SPOKEN_RU:
        _add(f"Запускаю {app_ru}.")
        _add(f"Окно {app_ru} закрыто.")
        _add(f"Закрыть окно {app_ru}?")
        _add(f"{app_ru} сейчас не открыто.")

    return list(ordered.items())


def _trim_tail_silence(audio: np.ndarray, *, sr: int = 24000, thresh_db: float = -54.0, keep_ms: float = 55.0) -> np.ndarray:
    """Trim dead trailing silence below thresh_db while keeping natural decay + smooth fade-out."""
    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    if arr.size < int(sr * 0.2):
        return arr
    thr = float(10.0 ** (thresh_db / 20.0))
    idx = np.flatnonzero(np.abs(arr) >= thr)
    if idx.size == 0:
        return arr
    keep = int(round(sr * keep_ms / 1000.0))
    end = min(arr.size, int(idx[-1]) + keep)
    out = arr[:end].copy()
    fo = min(int(round(sr * 0.012)), out.size // 4)
    if fo > 1:
        out[-fo:] *= (0.5 * (1.0 + np.cos(np.pi * np.arange(fo) / fo))).astype(np.float32)
    return out


def _to_pcm16(audio: np.ndarray) -> tuple[bytes, float, int]:
    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
    if not np.all(np.isfinite(arr)):
        raise ValueError("Non-finite audio sample detected (NaN/Inf)")
    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    clipped_cnt = int(np.sum(np.abs(arr) >= 0.9999))
    pcm = (np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    return pcm, peak, clipped_cnt


def _synthesize_dry_and_hall(engine, text: str) -> tuple[np.ndarray, np.ndarray]:
    """Run one single GPU inference pass per sentence and produce BOTH dry_cinema and mainframe_hall audio."""
    from espeech_prod_engine import _StreamingFDNState, split_sentences, studio_normalize, vad_trim_sentence

    sentences = split_sentences(text)
    if not sentences:
        empty = np.zeros(engine.lead_zero_samples, dtype=np.float32)
        return empty, empty

    n_total = len(sentences)
    fdn = _StreamingFDNState(
        engine.h_wet,
        engine._h_wet_fft_cache,
        sr=engine.sr,
        tail_s=engine.cfg.reverb_tail_s,
        limiter_peak_dbfs=engine.cfg.limiter_peak_dbfs,
        lead_zero_samples=engine.lead_zero_samples,
    )
    gap_zeros = np.zeros(engine.pause_samples, dtype=np.float32)
    dry_parts: list[np.ndarray] = []
    hall_parts: list[np.ndarray] = []

    for idx, sent in enumerate(sentences):
        marked = engine.accent_sentence(sent)
        is_q = marked.rstrip().endswith("?")
        cfg_val = engine.cfg.cfg_question if is_q else engine.cfg.cfg_statement
        raw_wav, _, _ = engine._infer_sentence_raw(
            marked_plus=marked,
            cfg_strength=cfg_val,
            nfe_step=engine.cfg.nfe_step,
            speed=engine.cfg.speed,
            seed=engine.cfg.seed + idx,
        )
        trimmed = vad_trim_sentence(raw_wav, sr=engine.sr)
        ltas_wav = sps.oaconvolve(trimmed.astype(np.float64), engine.h_ltas, mode="full")[: len(trimmed)].astype(
            np.float32
        )
        if idx == 0:
            dry_chunk = studio_normalize(
                ltas_wav,
                target_rms_dbfs=engine.cfg.target_rms_dbfs,
                limiter_peak_dbfs=engine.cfg.limiter_peak_dbfs,
                lead_zero_samples=engine.lead_zero_samples,
                sr=engine.sr,
            )
        else:
            norm_body = studio_normalize(
                ltas_wav,
                target_rms_dbfs=engine.cfg.target_rms_dbfs,
                limiter_peak_dbfs=engine.cfg.limiter_peak_dbfs,
                lead_zero_samples=0,
                sr=engine.sr,
            )
            dry_chunk = np.concatenate([gap_zeros, norm_body])

        is_last = idx == (n_total - 1)
        hall_chunk = fdn.process(dry_chunk, is_last=is_last)
        if is_last and engine.tail_zero_samples > 0:
            dry_final = np.concatenate([dry_chunk, np.zeros(engine.tail_zero_samples, dtype=np.float32)])
        else:
            dry_final = dry_chunk

        dry_parts.append(dry_final)
        hall_parts.append(hall_chunk)

    dry_full = _trim_tail_silence(np.concatenate(dry_parts), sr=engine.sr, thresh_db=-52.0, keep_ms=45.0)
    hall_full = _trim_tail_silence(np.concatenate(hall_parts), sr=engine.sr, thresh_db=-50.0, keep_ms=90.0)
    return dry_full, hall_full


def main() -> int:
    manifest_path = RUNTIME_DIR / "engine_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    from espeech_prod_engine import EngineConfig, SkynetESpeechEngine

    os.environ["HF_HOME"] = str(manifest["hf_cache_dir"])
    cfg = EngineConfig(
        ckpt_path=Path(manifest["checkpoint"]),
        ref_wav_path=Path(manifest["ref_wav"]),
        vocab_path=Path(manifest["vocab"]),
        vocos_dir=Path(manifest["vocos_dir"]),
        ruaccent_dir=Path(manifest["ruaccent_dir"]),
        ltas_fir_path=Path(manifest["ltas_fir"]),
        device="cuda",
        gpu_dtype="fp16",
        nfe_step=24,
    )
    print("Loading SkynetESpeechEngine (FP16, nfe=24)...", flush=True)
    engine = SkynetESpeechEngine(cfg)
    engine.warmup()

    phrases = collect_bank_phrases()
    print(f"Collected {len(phrases)} unique normalized phrases to synthesize.", flush=True)

    hall_buf = bytearray()
    dry_buf = bytearray()
    entries: dict[str, dict] = {}
    max_peak = 0.0
    total_clipped = 0
    t0 = time.perf_counter()

    try:
        for i, (key, norm_text) in enumerate(phrases, 1):
            dry_wav, hall_wav = _synthesize_dry_and_hall(engine, norm_text)
            hall_pcm, h_peak, h_clip = _to_pcm16(hall_wav)
            dry_pcm, d_peak, d_clip = _to_pcm16(dry_wav)
            max_peak = max(max_peak, h_peak, d_peak)
            total_clipped += h_clip + d_clip

            h_off = len(hall_buf)
            d_off = len(dry_buf)
            # Budget guard: keep hall strictly <= 36 MiB and total <= 65 MiB
            if (h_off + len(hall_pcm)) > MAX_HALL_BYTES or (
                h_off + len(hall_pcm) + d_off + len(dry_pcm) + 262_144
            ) > MAX_TOTAL_BYTES:
                print(
                    f"Budget ceiling reached at phrase {i}/{len(phrases)} "
                    f"(hall={h_off / 1048576:.2f} MiB, dry={d_off / 1048576:.2f} MiB); stopping cleanly.",
                    flush=True,
                )
                break

            hall_buf.extend(hall_pcm)
            dry_buf.extend(dry_pcm)
            entries[key] = {
                "text": norm_text,
                "hall_offset": h_off,
                "hall_bytes": len(hall_pcm),
                "dry_offset": d_off,
                "dry_bytes": len(dry_pcm),
            }
            if i % 40 == 0 or i == len(phrases):
                elapsed = time.perf_counter() - t0
                print(
                    f"[{i}/{len(phrases)}] elapsed={elapsed:.1f}s "
                    f"hall={len(hall_buf)/1048576:.2f} MiB dry={len(dry_buf)/1048576:.2f} MiB "
                    f"peak={max_peak:.4f} clipped={total_clipped}",
                    flush=True,
                )
    finally:
        if engine.use_cuda:
            engine.park_to_ram()

    if total_clipped > 0:
        raise RuntimeError(f"Clipping detected in voice bank: {total_clipped} samples")
    if len(entries) < 280:
        raise RuntimeError(f"Too few phrases baked: {len(entries)} < 280")

    DEST_DIR.mkdir(parents=True, exist_ok=True)
    hall_path = DEST_DIR / "voice_bank_hall.bin"
    dry_path = DEST_DIR / "voice_bank_dry.bin"
    index_path = DEST_DIR / "voice_bank.json"

    hall_path.write_bytes(bytes(hall_buf))
    dry_path.write_bytes(bytes(dry_buf))

    index_doc = {
        "schema": "sv-voice-bank-v1",
        "version": "1.0.0",
        "engine": "ESpeech-Skynet v2_3",
        "sample_rate": 24000,
        "channels": 1,
        "sample_width": 2,
        "phrase_count": len(entries),
        "max_peak": round(max_peak, 5),
        "clipped_samples": total_clipped,
        "files": {
            "mainframe_hall": "voice_bank_hall.bin",
            "dry_cinema": "voice_bank_dry.bin",
        },
        "files_sha256": {
            "voice_bank_hall.bin": sha(hall_path),
            "voice_bank_dry.bin": sha(dry_path),
        },
        "entries": entries,
    }
    index_path.write_bytes(freeze(index_doc))

    total_size = hall_path.stat().st_size + dry_path.stat().st_size + index_path.stat().st_size
    assert hall_path.stat().st_size <= MAX_HALL_BYTES, f"hall oversize: {hall_path.stat().st_size}"
    assert total_size <= MAX_TOTAL_BYTES, f"total oversize: {total_size}"

    bank_tree_sha = tree(DEST_DIR)
    passport = {
        "group": "vendor",
        "path": DEST_REL,
        "version": "skynet-voice-v1-20261223",
        "sha256": bank_tree_sha,
        "role": "TTS",
        "status": "prebaked_bank_v1",
        "license": "Apache-2.0",
        "source": "Pre-baked offline 24 kHz mono PCM16 voice bank synthesized with ESpeech-Skynet v2_3 (FP16, nfe=24)",
        "phrase_count": len(entries),
        "sample_rate": 24000,
        "hall_bytes": hall_path.stat().st_size,
        "dry_bytes": dry_path.stat().st_size,
        "total_bytes": total_size,
        "files_sha256": {
            "voice_bank.json": sha(index_path),
            "voice_bank_hall.bin": sha(hall_path),
            "voice_bank_dry.bin": sha(dry_path),
        },
    }
    reg_path = REGISTRY / "skynet-voice-v1.json"
    reg_path.write_bytes(freeze(passport))

    elapsed_total = time.perf_counter() - t0
    print(
        f"DONE skynet-voice-v1: phrases={len(entries)}, hall={hall_path.stat().st_size/1048576:.2f} MiB, "
        f"dry={dry_path.stat().st_size/1048576:.2f} MiB, total={total_size/1048576:.2f} MiB, "
        f"tree_sha256={bank_tree_sha}, elapsed={elapsed_total:.1f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
