"""Bounded real providers and the actual worker. Route only the test process through a stalled proxy."""
import json
import os
from pathlib import Path
import sys
import tempfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"desktop_08a"))
from verify_candidate import qa, manager_exit

def run(root,exe,report):
    os.environ["LOCALAPPDATA"]=str(root)
    qa.EXE=exe
    rows=[]
    def record(label,r,**fields):
        rows.append(dict(case=label,phases=r.phases(),**fields))
        report.write_text(json.dumps(rows,indent=2)+"\n","utf8")
        print(label,flush=True)
    for i in range(3):
        r=qa.Run({})
        try:
            r.submit(1)
            r.returned(1)
            events=r.rows()
            edge=any(p.get("kind")=="speech_playback_completed" and p.get("provider")=="edge" for p in events)
            assert not (r.profile/"desktop-voice.json").exists()
            elapsed=manager_exit(r)
            record("default_live",r,served_by_edge=edge,exit_s=elapsed)
            if edge:break
        finally:r.cleanup()
    for cancel in (True,False):
        with qa.silent_proxy() as (env,connections):
            r=qa.Run(env)
            try:
                r.skip(1)
                r.submit(2)
                children=r.mark("edge_synthesis")
                qa.wait(lambda:connections,6)
                if cancel:
                    elapsed=manager_exit(r)
                    assert any(p.get("phase")=="edge_synthesis" and p.get("outcome")=="cancelled" for p in r.phases())
                    assert not any(e.get("kind")=="speech_fallback" for e in r.rows())
                    assert all(not child.is_running() for child in children)
                else:
                    r.returned(1)
                    assert any(p.get("phase")=="edge_synthesis" and p.get("outcome")=="timeout" for p in r.phases())
                    assert any(e.get("kind")=="speech_fallback" and e.get("actual")=="piper" for e in r.rows())
                    assert any(e.get("kind")=="speech_playback_completed" and e.get("provider")=="piper" for e in r.rows())
                    (r.profile/"desktop-voice.json").write_text(json.dumps(dict(voice="pavel",volume=75,speed=110)))
                    r.skip(3)
                    r.submit(4)
                    r.returned(2)
                    assert any(e.get("kind")=="speech_playback_completed" and e.get("provider")=="windows_local" for e in r.rows())
                    elapsed=manager_exit(r)
                assert len(r.reminders())==1
                record("cancel_edge" if cancel else "timeout_edge_then_next_command",r,exit_s=elapsed,reminders=1)
            finally:r.cleanup()

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as work:
        run(Path(work),Path(sys.argv[1]).resolve(),Path(sys.argv[2]))
