"""Run 0.8A's frozen-worker failure cases with Ruslan explicitly selected."""
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop_08a"))
from verify_candidate import qa, sample_run

class RuslanRun(qa.Run):
    def __init__(self,env):
        super().__init__(env)
        (self.profile/"desktop-voice.json").write_text(json.dumps(dict(voice="ruslan",speed=100,volume=85)))

if __name__=="__main__":
    exe,report=map(Path,sys.argv[1:])
    qa.EXE=exe.resolve()
    qa.Run=RuslanRun
    results=[]
    with tempfile.TemporaryDirectory() as root:
        os.environ["LOCALAPPDATA"]=root
        for case in ("cancel_synthesis","cancel_playback","timeout_playback"):
            with qa.silent_proxy() as (env,connections):
                results.append(sample_run(env,case,connections))
                report.write_text(json.dumps(results,indent=2)+"\n","utf8")
