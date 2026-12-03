"""Run the established Desktop slot test with the supplied 087 -> 088 delta."""
import argparse
from pathlib import Path
import runpy

parser = argparse.ArgumentParser(description=__doc__)
for name in ("run", "src", "prior-src", "stand", "prior", "target", "delta"):
    parser.add_argument("--"+name, type=Path, required=True)
args = parser.parse_args()
prior_sha = "b46c561702b251568d3d804384f2068be0514e14b864062a84d5a00615b7a560"
runpy.run_path(str(Path(__file__).resolve().parents[1]/"desktop_087/verify_update.py"))["run"](
    args, prior_version="0.8.7", prior_sha=prior_sha, download_label="087_to_088", supplied_delta=args.delta)
