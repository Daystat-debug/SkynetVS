"""One owner-authorized live cycle. Never invoked by normal checks or Desktop."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/path) for path in ("src","ops","verification")]
from package import exclusive,verify,checked_slot,state,sources
from skynet.profile import LAB,check
from volume_trials import Assets,sha,sequence

STAGE = LAB/"B16-afe96736"
PIN = "fe46271c7eea4382f441edcb51ba49d538d86045aac702715c0bf09df844e4ed"


def run():
    check(sys.argv[1:]==["--authorized-once-100-99-mute-unmute-98-99-100"] and
          STAGE.resolve(strict=True)==STAGE,"explicit isolated trial only")
    with exclusive(STAGE):
        doc = verify(STAGE/"build47",PIN)
        check(doc["sources"]==sources("current"),"version")
        slot = checked_slot(STAGE,state(STAGE)[0],doc)
        runner = sha(ROOT/"verification/volume_trials.py")
        check(runner=="2c290c0ad82421b32ea189dded97e3dbab4f75ebada32b495ca5e7a91e0c0fce","test inputs")
        result = STAGE/"levels-live-47.json"
        with result.open("x",encoding="utf-8",newline="\n") as out:
            data = sequence(Assets(slot/"assets",stand=STAGE),"irina")
            json.dump(dict(physical=True,zip=doc["zip"],driver=sha(Path(__file__)),
                           runner=runner,cycle=data),out,ensure_ascii=False,indent=2)
            out.write("\n")
        print(result)


if __name__=="__main__":
    run()
