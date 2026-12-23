"""Stage ESpeech-Skynet v2_3 model weights per docs/desktop/models.md and deploy voice-engine-v23 runtime.

- Copies weights/assets cleanly (resolving symlinks to plain files) into:
    C:\\Project\\SkynetVS\\models\\vendor\\espeech-skynet-v23\\
- Writes verifiable registry passport:
    C:\\Project\\SkynetVS\\models\\registry\\espeech-skynet-v23.json
- Deploys permanent production sidecar contour into:
    D:\\SkynetVS-Lab\\desktop-b-runtime\\voice-engine-v23\\
- Writes discovery pointer into %LOCALAPPDATA%\\SkynetVS-Models\\lab\\voice-engine-v23.json
  ONLY if %LOCALAPPDATA%\\SkynetVS-Models\\lab already exists.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "ops"))

from skynet.assets import sha, tree
from vault import REGISTRY, STORE, freeze

AUDITION_DIR = Path(r"D:\SkynetVS-Lab\tts-audition")
RUNTIME_DIR = Path(r"D:\SkynetVS-Lab\desktop-b-runtime\voice-engine-v23")
DEST_MODEL_REL = "vendor/espeech-skynet-v23"
DEST_MODEL_DIR = STORE / DEST_MODEL_REL
GPU_PYTHON = AUDITION_DIR / ".venv_gpu" / "Scripts" / "python.exe"

SRC_FILES: dict[str, Path] = {
    "skynet_ft_step080.pt": AUDITION_DIR / "tmp" / "ft_ckpts" / "skynet_ft_step080.pt",
    "vocab.txt": AUDITION_DIR
    / "cache"
    / "hf"
    / "hub"
    / "models--ESpeech--ESpeech-TTS-1_RL-V2"
    / "snapshots"
    / "f582b6e5897fe8a5835059405a8439d13bdf7684"
    / "vocab.txt",
    "ref_A_clean_v2.wav": AUDITION_DIR / "samples_espeech_v2" / "_refs" / "ref_A_clean_v2.wav",
    "ltas_minphase_fir_v22.npy": AUDITION_DIR / "distill_skynet" / "ltas_minphase_fir_v22.npy",
}
SRC_DIRS: dict[str, Path] = {
    "ruaccent": AUDITION_DIR / "models" / "ruaccent",
    "vocos-mel-24khz": AUDITION_DIR
    / "cache"
    / "hf"
    / "models--charactr--vocos-mel-24khz"
    / "snapshots"
    / "0feb3fdd929bcd6649e0e7c5a688cf7dd012ef21",
}


def _copy_plain_file(src: Path, dst: Path) -> None:
    real_src = src.resolve(strict=True)
    if not real_src.is_file():
        raise FileNotFoundError(f"Missing source file: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        if dst.is_symlink() or dst.is_junction():
            raise ValueError(f"Refusing linked destination: {dst}")
        if dst.stat().st_size == real_src.stat().st_size and sha(dst) == sha(real_src):
            return
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    shutil.copyfile(real_src, tmp)
    os.replace(tmp, dst)


def _copy_plain_dir(src_dir: Path, dst_dir: Path) -> None:
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Missing source directory: {src_dir}")
    for p in src_dir.rglob("*"):
        if p.is_file() or p.is_symlink():
            real = p.resolve(strict=True)
            if real.is_file():
                rel = p.relative_to(src_dir)
                _copy_plain_file(real, dst_dir / rel)


def _collect_files_sha(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or p.is_junction():
            raise ValueError(f"Unexpected link in staged model: {p}")
        if p.is_file():
            out[p.relative_to(root).as_posix()] = sha(p)
    return out


def _extract_report_metrics() -> dict:
    rep_path = AUDITION_DIR / "espeech_prod_engine_report.json"
    if not rep_path.is_file():
        return {}
    rep = json.loads(rep_path.read_text(encoding="utf-8"))
    ab = rep.get("fp16_bf16_nfe_ablation", {})
    fp16_24 = ab.get("grid", {}).get("fp16_nfe24", {})
    return {
        "hardware": rep.get("hardware", {}),
        "selected_prod_config": ab.get("selected_prod_config", {}),
        "fp16_nfe24_ablation": fp16_24,
        "engine_init": rep.get("engine_init_and_precaching", {}),
        "vram_parking": rep.get("vram_parking", {}),
        "streaming_benchmark": rep.get("streaming_benchmark", {}),
    }


def main() -> int:
    if STORE.resolve() != Path(r"C:\Project\SkynetVS\models"):
        raise ValueError("Must run against primary model store C:\\Project\\SkynetVS\\models")

    # 1. Stage versioned weights into models/vendor/espeech-skynet-v23/
    DEST_MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for rel_name, src in SRC_FILES.items():
        _copy_plain_file(src, DEST_MODEL_DIR / rel_name)
    for rel_dir, src_dir in SRC_DIRS.items():
        _copy_plain_dir(src_dir, DEST_MODEL_DIR / rel_dir)

    files_sha = _collect_files_sha(DEST_MODEL_DIR)
    tree_sha = tree(DEST_MODEL_DIR)
    total_bytes = sum((DEST_MODEL_DIR / rel).stat().st_size for rel in files_sha)

    passport = {
        "group": "vendor",
        "path": DEST_MODEL_REL,
        "version": "espeech-skynet-v23-step080",
        "sha256": tree_sha,
        "role": "TTS",
        "status": "local_neural_v23",
        "license": "Apache-2.0",
        "source": (
            "ESpeech-TTS-1_RL-V2 (Apache-2.0) fine-tuned checkpoint skynet_ft_step080.pt + "
            "ref_A_clean_v2.wav + ltas_minphase_fir_v22.npy + RuAccent ONNX + Vocos-24kHz"
        ),
        "origin_dir": str(AUDITION_DIR),
        "sample_rate": 24000,
        "file_count": len(files_sha),
        "total_bytes": total_bytes,
        "files_sha256": files_sha,
        "metrics": _extract_report_metrics(),
    }
    reg_path = REGISTRY / "espeech-skynet-v23.json"
    reg_path.write_bytes(freeze(passport))
    print(f"Registered {reg_path} (tree_sha256={tree_sha}, files={len(files_sha)}, bytes={total_bytes})")

    # 2. Deploy production sidecar runtime in D:\SkynetVS-Lab\desktop-b-runtime\voice-engine-v23\
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    runtime_copies = (
        (AUDITION_DIR / "scripts" / "espeech_prod_engine.py", RUNTIME_DIR / "espeech_prod_engine.py"),
        (AUDITION_DIR / "scripts" / "ru_accent_onnx.py", RUNTIME_DIR / "ru_accent_onnx.py"),
        (AUDITION_DIR / "distill_skynet" / "skynet_lexicon.py", RUNTIME_DIR / "skynet_lexicon.py"),
        (ROOT / "ops" / "espeech_daemon.py", RUNTIME_DIR / "espeech_daemon.py"),
    )
    for src, dst in runtime_copies:
        _copy_plain_file(src, dst)

    manifest = {
        "schema": "sv-voice-engine-v23",
        "version": "espeech-skynet-v23-step080",
        "license": "Apache-2.0",
        "python_exe": str(GPU_PYTHON),
        "daemon_script": str(RUNTIME_DIR / "espeech_daemon.py"),
        "weights_dir": str(DEST_MODEL_DIR),
        "checkpoint": str(DEST_MODEL_DIR / "skynet_ft_step080.pt"),
        "vocab": str(DEST_MODEL_DIR / "vocab.txt"),
        "ref_wav": str(DEST_MODEL_DIR / "ref_A_clean_v2.wav"),
        "ltas_fir": str(DEST_MODEL_DIR / "ltas_minphase_fir_v22.npy"),
        "ruaccent_dir": str(DEST_MODEL_DIR / "ruaccent"),
        "vocos_dir": str(DEST_MODEL_DIR / "vocos-mel-24khz"),
        "hf_cache_dir": str(AUDITION_DIR / "cache" / "hf"),
        "gpu_dtype": "fp16",
        "nfe_step": 24,
        "sample_rate": 24000,
        "registry_sha256": tree_sha,
    }
    manifest_path = RUNTIME_DIR / "engine_manifest.json"
    manifest_path.write_bytes(freeze(manifest))
    print(f"Deployed runtime manifest: {manifest_path}")

    # 3. Write discovery pointer into %LOCALAPPDATA%\SkynetVS-Models\lab\voice-engine-v23.json if folder exists
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        lab_models = Path(local_appdata) / "SkynetVS-Models" / "lab"
        if lab_models.is_dir():
            pointer_path = lab_models / "voice-engine-v23.json"
            pointer = {
                "schema": "sv-voice-engine-pointer-v1",
                "version": "espeech-skynet-v23-step080",
                "manifest": str(manifest_path),
                "runtime_dir": str(RUNTIME_DIR),
                "registry_sha256": tree_sha,
            }
            pointer_path.write_bytes(freeze(pointer))
            print(f"Wrote discovery pointer: {pointer_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
