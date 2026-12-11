"""Complete measurement entry point, including separate frozen public controls."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from runner import FLAGS, load_json, run, save, sha, stream


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("plan","bank","objects","historical-objects","output"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--public-smoke",action="store_true",help="allow reduced public dimensions")
    args = parser.parse_args()
    root = args.output.resolve()
    run(args)
    argv = FLAGS+[str(HERE/"guards.py"),str(root/"guards"),str(args.historical_objects.resolve())]
    env = {k:os.environ[k] for k in ("PATH","SystemRoot","WINDIR","COMSPEC","PATHEXT") if k in os.environ}
    env.update({k:str(root/"run-2/tmp") for k in ("TEMP","TMP","TMPDIR","LOCALAPPDATA","PIP_CACHE_DIR")})
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT="0")
    proc = subprocess.run(argv,cwd=HERE,env=env,input=b"",capture_output=True)
    save(root/"guards-process.json",dict(argv=argv,cwd=str(HERE),env=env,exit=proc.returncode,stdin="",
         stdout=stream(proc.stdout),stderr=stream(proc.stderr)))
    proc.check_returncode()
    save(root/"complete.json",dict(public_smoke=args.public_smoke,sha256={
        k:sha((root/k).read_bytes()) for k in ("inputs.json","comparison.json","guards/comparison.json","guards-process.json")}))
