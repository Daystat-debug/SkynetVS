"""One opt-in test of three fixed public URLs and one weather request. No user text."""
import json
from pathlib import Path
import sys
import time

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/"src"),str(root/"ops")]
from package import verify,inventory
from skynet.native import Windows
from skynet.host import Host
from skynet.language import Understanding
from skynet.classifier import Classifier
from skynet.profile import check,LAB
from skynet.assets import Assets


def main():
    directory = Path(sys.argv[1]).resolve()
    work = directory/sys.argv[2]
    check(directory.is_relative_to(LAB) and sys.argv[4:]==["--three-public-tabs-one-minsk"],"opt in")
    check(verify(work,sys.argv[3])["sources"]==inventory(root/"src"),"signed source set")
    assets = Assets(directory/"assets")
    port = Windows(assets,Understanding(Classifier(assets.get("nlu").read_bytes())),dict(network=True,city="Minsk"))
    h = Host("desk-b16-public-test",True,platform=port)
    try:
        cases = [
            ("открой github","https://github.com"),
            ("найди в интернете SkynetVS test","https://www.google.com/search?q=SkynetVS+test"),
            ("найди на youtube SkynetVS test","https://www.youtube.com/results?search_query=SkynetVS+test"),
            ("какая погода","wttr.in · Minsk")]
        rows = []
        for text,expected in cases:
            q = h.submit(h.event(text))
            check(q.get("code")=="windows" and q["preview"]["target"]==expected,"outside approved set")
            r = h.confirm(q["nonce"])
            rows.append([q["preview"]["skill"],expected,r["status"],r["code"]])
            print(rows[-1],flush=True)
            time.sleep(2)
        with (directory/"web.json").open("x") as f:
            json.dump(rows,f)
    finally:
        h.close()


if __name__=="__main__":
    main()
