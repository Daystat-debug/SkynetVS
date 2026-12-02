"""Exercise the unpacked listening candidate under an isolated local app data root."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop_06_stability"))
import verify_speech as qa


def manager_exit(r):
    args = r.worker.cmdline()
    link = Path(args[args.index("--desktop-worker")+1]).resolve(strict=True)
    store = (Path(os.environ["LOCALAPPDATA"])/"SkynetVS-Packages/lab").resolve(strict=True)
    assert link.parent.parent == store and link.name.startswith("run-")
    assert r.worker.ppid() == r.process.pid and Path(args[args.index("--profile")+1]) == r.profile
    start = time.monotonic()
    (link/"stop").touch(exist_ok=False)
    assert r.process.wait(8) == 0
    assert not r.worker.is_running()
    assert any(x.get("event") == "LOOP_EXITED" for x in r.rows())
    return round(time.monotonic()-start,3)


def sample_run(env, scenario, connections):
    r = qa.Run(env)
    try:
        extra = {}
        if scenario.startswith("commands"):
            r.submit(1)
            r.returned(1)
            r.submit(2)
            r.returned(2)
            r.skip(3)
            r.submit(4)
            r.returned(3)
            assert [x.get("provider") for x in r.rows() if x.get("kind") == "speech_playback_completed"] == ["piper"]*3
            elapsed = manager_exit(r)
        else:
            r.skip(1)
            phase = "piper_synthesis" if scenario == "cancel_synthesis" else "piper_playback"
            r.submit(2)
            def target():
                if not any(x.get("phase")==phase and x["kind"]=="speech_phase_started" for x in r.phases()):
                    return None
                for child in r.worker.children():
                    if phase=="piper_synthesis" and child.name().lower()=="piper.exe":
                        return child
                    if phase=="piper_playback" and "--play-wave" in child.cmdline():
                        return child
            child = qa.wait(target, 5)
            child.suspend()
            if scenario=="timeout_playback":
                r.returned(1)
                assert any(x.get("outcome")=="timeout" and x["phase"]==phase for x in r.phases())
                assert any(x.get("kind")=="command_reply_failed_after_execution" and x.get("retry_queued") is False
                           for x in r.rows())
                r.skip(3)
                r.submit(4)
                r.returned(2)
                assert any(x.get("kind")=="speech_playback_completed" and x.get("provider")=="piper" for x in r.rows())
            elapsed = manager_exit(r)
            if scenario.startswith("cancel"):
                assert any(x.get("outcome")=="cancelled" and x["phase"]==phase for x in r.phases())
            assert not child.is_running()
            extra["speech_child_gone"] = True
        assert len(r.reminders())==1
        assert not any(x.get("provider") in ("edge","windows_sapi") for x in r.phases())
        assert not connections
        return dict(case=scenario, exit_s=elapsed, reminders=1, proxy_connections=len(connections),
                    phases=r.phases(), **extra)
    finally:
        r.cleanup()


if __name__=="__main__":
    exe, output = map(Path, sys.argv[1:])
    qa.EXE = exe.resolve(strict=True)
    with tempfile.TemporaryDirectory() as root:
        os.environ["LOCALAPPDATA"] = root
        results = []
        for scenario in ("commands_online","commands_blocked_proxy","cancel_synthesis","cancel_playback","timeout_playback"):
            if scenario=="commands_online":
                result = sample_run({}, scenario, [])
            else:
                with qa.silent_proxy() as (env, connections):
                    result = sample_run(dict(env,TTS_VOICE="offline-test"), scenario, connections)
            results.append(result)
            output.write_text(json.dumps(results,indent=2)+"\n","utf8")
            print(scenario,result["exit_s"],flush=True)
