"""Build from a clean Git tree. All writable build outputs go outside that tree."""
import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from modules.desktop_assets import ASSETS
from modules.desktop_release import VERSION, CHANNEL


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--voice-files", type=Path, required=True)
    parser.add_argument("--embedded-python", type=Path, help="Pinned CPython 3.12.10 embeddable ZIP")
    parser.add_argument("--git-distribution", type=Path, help="Pinned Git for Windows distribution root")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.is_relative_to(ROOT) or output.exists():
        raise ValueError("Choose a fresh output directory outside the source tree")
    if git("status", "--porcelain") or sys.version_info[:3] != (3, 12, 10):
        raise ValueError("Expected clean sources and CPython 3.12.10")
    for line in (ROOT / "desktop/requirements.lock").read_text().splitlines():
        package, expected = line.split("==")
        if version(package) != expected:
            raise ValueError(f"{package} requires {expected}")
    assets = output / "assets"
    assets.mkdir(parents=True)
    if CHANNEL == "lab":
        from build_chat import prepare
        if not (args.embedded_python and args.git_distribution):
            parser.error("Lab requires --embedded-python and --git-distribution")
        prepare(assets / "cognitive", args.embedded_python, args.git_distribution)
    bundled = {name: digest for name, digest in ASSETS.items() if not name.startswith("models/model_small/")}
    for name, digest in bundled.items():
        dest = assets / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if name.startswith("models/"):
            shutil.copyfile(args.models / Path(name).relative_to("models"), dest)
        else:
            dest.write_bytes(git("show", "HEAD:" + name))
        if hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Wrong asset: {name}")
    voice = assets / "voice"
    voice.mkdir()
    for name, expected in {
        "piper.zip": "f3c58906402b24f3a96d92145f58acba6d86c9b5db896d207f78dc80811efcea",
        "ruslan.onnx": "72a5f88e0b20928064eb45d88e1daa21f8af62d18613580d32cbb4aed48dcf7f",
        "ruslan.onnx.json": "706a4fb17bc304abd07809b552deae615e64dcbffbfbd09854ba37ca59e88117",
    }.items():
        source = args.voice_files / name
        with source.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError(f"Unexpected voice asset: {name}")
            f.seek(0)
            if name == "piper.zip":
                with ZipFile(f) as archive:
                    for member in archive.infolist():
                        rel = Path(member.filename).relative_to("piper")
                        # Variant eSpeak voices are unused by the pinned Russian neural voice.
                        if rel.parts[:3] == ("espeak-ng-data", "voices", "!v"):
                            continue
                        if member.is_dir() or not (rel.suffix in {".dll", ".exe"} or rel.parts[0] == "espeak-ng-data"):
                            continue
                        dest = voice / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(archive.read(member))
            else:
                with (voice / name).open("wb") as target:
                    shutil.copyfileobj(f, target)
    config = json.loads((voice / "ruslan.onnx.json").read_bytes())
    config["phoneme_type"] = "text"
    (voice / "ruslan-ipa.json").write_text(json.dumps(config), encoding="utf8")
    shutil.copyfile(ROOT / "desktop/VOICE-NOTICES.md", voice / "NOTICES.md")
    subprocess.run([str(ROOT/"desktop/build_recorder.cmd"), str(assets/"recorder.exe")],
                   cwd=output, check=True)
    icon = output/"SkynetVS.ico"
    subprocess.run([sys.executable,"-B",ROOT/"desktop/make_icon.py",icon],check=True)
    receipt = dict(channel=CHANNEL, install_protocol=2, profile_schema=1, version=f"Desktop Preview {VERSION}", commit=git("rev-parse","HEAD").decode().strip(),
                   tree=git("rev-parse","HEAD^{tree}").decode().strip(), sha256=bundled)
    (assets / "desktop-build.json").write_text(json.dumps(receipt, indent=2), encoding="utf8")
    subprocess.run([sys.executable, "-m", "PyInstaller", "--onedir", "--windowed", "--noupx",
                    "--icon",str(icon),"--name", "SkynetVS", "--workpath", str(output / "work"),
                    "--specpath", str(output), "--distpath", str(output / "dist"),
                    "--paths", str(ROOT), "--add-data", f"{assets};.",
                    "--collect-binaries", "vosk", "--hidden-import", "_cffi_backend",
                    "--hidden-import", "sklearn.calibration", "--hidden-import", "sklearn.svm",
                    "--hidden-import", "sklearn.pipeline", "--hidden-import", "sklearn.feature_extraction.text",
                    str(ROOT / "desktop_preview.py")], check=True, cwd=output)


if __name__ == "__main__":
    main()
