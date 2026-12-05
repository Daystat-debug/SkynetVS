"""Interrupt the real offline Windows renderer on an isolated Desktop profile."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"desktop_08a"))
from verify_candidate import qa, manager_exit

if __name__=="__main__":
    exe,output=map(Path,sys.argv[1:])
    qa.EXE=exe.resolve()
    rows=[]
    with tempfile.TemporaryDirectory() as work:
        os.environ["LOCALAPPDATA"]=work
        for cancel in (True,False):
            r=qa.Run({})
            try:
                (r.profile/"desktop-voice.json").write_text(json.dumps(dict(voice="pavel",speed=100,volume=80)))
                r.skip(1)
                r.submit(2)
                children=r.mark("windows_local_synthesis")
                renderer=next(p for p in children if p.name().lower()=="powershell.exe")
                renderer.suspend()
                if not cancel:
                    r.returned(1)
                    assert any(p.get("phase")=="windows_local_synthesis" and p.get("outcome")=="timeout" for p in r.phases())
                    assert any(p.get("kind")=="command_reply_failed_after_execution" and p.get("retry_queued") is False for p in r.rows())
                    r.skip(3)
                    r.submit(4)
                    r.returned(2)
                    assert any(x.get("kind")=="speech_playback_completed" and x.get("provider")=="windows_local" for x in r.rows())
                elapsed=manager_exit(r)
                assert not renderer.is_running() and len(r.reminders())==1
                expected="cancelled" if cancel else "timeout"
                assert any(p.get("outcome")==expected for p in r.phases())
                rows.append(dict(case=expected,manager_exit_s=elapsed,reminders=len(r.reminders()),
                                 child_gone=True,next_command_spoken=not cancel,phases=r.phases()))
                output.write_text(json.dumps(rows,indent=2)+"\n","utf8")
            finally:
                r.cleanup()
