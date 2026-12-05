"""A deliberately adversarial ordering probe outside the prospective transfer cohort."""
import argparse
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import eval_research_experience as ev


def measure():
    probe=ev.read(ev.DIR/"reversal.json")
    ev.distinct([*ev.read(ev.DIR/"acquisition.json"),ev.read(ev.DIR/"calibration.json"),
                 *ev.read(ev.DIR/"final.json"),probe])
    view=ev.read(ev.DIR/"policy.json")
    margin=ev.read(ev.DIR/"calibrated.json")["margin"]
    results={}
    with tempfile.TemporaryDirectory() as tmp:
        root=ev.build.fixtures.clone(tmp)
        src=ev.build.fixture(root,probe["source"])
        pins=ev.grading.pin_map(src)
        for case in probe["cases"]:
            for cap in (4,6):
                rows={}
                for arm in ("sequential","discriminate","nearest","pooled"):
                    out,pick=ev.mem.investigate(root,case["question"],arm,cap,view,margin)
                    grade=ev.grading.score(case,out,src,pins,probe["truth"],arm)
                    rows[arm]=dict(grade=grade,result=out,selection=pick)
                results[f'{case["id"]}/{cap}']=rows
    return results


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("record","verify"))
    args=parser.parse_args()
    results=measure()
    ev.build.archive("reversal_trace.json.gz",results,args.mode=="record")
    for key,rows in results.items():
        print(key,[(arm,len(row["grade"]["facts"]),row["grade"]["full"]) for arm,row in rows.items()])
