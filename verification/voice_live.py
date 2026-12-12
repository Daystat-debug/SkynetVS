"""One previously approved microphone window and a low-gain utterance. Do not retain input."""
from pathlib import Path
import json
import sys
import threading
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from skynet.assets import Assets
from skynet.profile import LAB,check
from skynet.sound import Speech,capture


def main():
    stage = Path(sys.argv[1]).resolve()
    check(stage.is_relative_to(LAB) and sys.argv[2:]==["--one-approved-window"],"approval")
    speech = Speech(Assets(stage/"assets"))
    speech.load("small")
    cancel = threading.Event()
    with (stage/"voice-live.json").open("x") as f:
        start = time.monotonic()
        frames = capture(3.2,cancel)
        elapsed = time.monotonic()-start
        check(elapsed<=5,"capture limit")
        ok = isinstance(speech.transcribe(frames),str)
        count = len(frames)//2
        del frames
        data = dict(seconds=elapsed,samples=count,decoder_completed=ok)
        data["played"] = speech.play("Проверка.",dict(voice="irina",speed=100,gain=2),cancel)
        print(data)
        json.dump(data,f)


if __name__=="__main__":
    main()
