"""Rebuild two isolated test-only packages from a clean reconstructed 0.8.6 tree."""
import argparse
from pathlib import Path
import subprocess
import sys
from nacl.signing import SigningKey

HERE = Path(__file__).resolve().parent


def run(args):
    key = SigningKey((args.stand/"test.secret").read_bytes()).verify_key.encode().hex()
    public = "dd2f7bc63b328f58a766b19529d5b386bedbf602c5b9f3a8c9041e57b2fb9a97"
    assert key != public and key in (args.stand/"manager/modules/desktop_release.py").read_text()
    for name in ("measure", "ui"):
        branch = args.work / (name+"-src")
        subprocess.run(["git","-C",args.src,"worktree","add","--detach",branch,"HEAD"],check=True)
        version = branch/"modules/desktop_release.py"
        data = version.read_text("utf8")
        assert public in data and 'VERSION = "0.8.6"' in data
        if name == "measure":
            data = data.replace('VERSION = "0.8.6"', 'VERSION = "0.8.7"')
        else:
            data = data.replace(public, key).replace("PORT = 38742","PORT = 41863")
        version.write_text(data, "utf8")
        subprocess.run(["git","commit","-am",f"Test only: {name} fixture"],cwd=branch,check=True)
        build = args.work / (name+"-build")
        subprocess.run([sys.executable,"-B",branch/"desktop/build.py","--models",args.models,
                        "--voice-files",args.voices,"--output",build],check=True)
        subprocess.run([sys.executable,"-B",HERE.parent/"desktop_083/archive.py",branch,
                        build/"dist/SkynetVS",args.work/(name+".zip"),args.work/(name+".json")],check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("src","work","stand","models","voices"):
        parser.add_argument("--"+name, type=Path, required=True)
    run(parser.parse_args())

