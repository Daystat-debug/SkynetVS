"""Prepare ONLY the already published Core 0.54/0.55 examples for a reduced mechanical run."""
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from inputs import encode, validate
from acquisition import proposal

api = runpy.run_path(str(HERE.parent/"core_55/open_checks.py"))


def build(root):
    root.mkdir(exist_ok=False)
    snap,_ = api["fixture"](root)
    def task(pair):
        q,events = pair
        return dict(snap,question=q,events=events,knowledge=True)
    originals = api["OPEN"]
    plan = dict(format="core55-experiment-v1",series=[])
    bank = dict(lessons=[],clarifications={"source":"из второго текста"})
    for k,(theory,names) in enumerate([("text",["origin","place"]),("integer",["range","consequence"])]):
        tasks = [task(pair) for pair in originals[2*k:2*k+2]]
        provided = []
        for name in names:
            event = api["BANK"][name]
            view = proposal(event)
            provided.extend([event,dict(step="confirm",id=name,fingerprint=view["fingerprint"],replaces=None)])
            if name=="consequence":
                continue  # Deliberately unavailable teacher; keep the transfer in the schedule.
            glosses = {d["question"][slice(*d["span"])]:d["explanation"] for d in event["examples"]}
            if name=="range":
                glosses = {"между отметками {int:a} и {int:b}":"от {a} до {b} включительно"}
            bank["lessons"].append(dict(glosses=glosses,scope=event["scope"],positive=event["examples"],
                 negative=[event["counterexample"]],accept={key:view["rule"][key] for key in ("name","pattern","bindings")}))
        controls = [task((api["PREFIX"]+"для первой позиции склейки?",api["TEXT"]))] if k==0 else []
        familiar = [task((api["PREFIX"]+"из первого текста для первой позиции склейки?",api["TEXT"]))] if k==0 else []
        transfer = task((api["TRANSFER"][k],(api["TEXT"],api["NUMBER"])[k]))
        concepts = []
        if k==1:
            events = api["definitions"]("scale","меры","Восьмеричный разряд номер 2 абсолютного числа.","new-public")
            concepts = [task((originals[2][0].replace("отметки,","меры,"),events))]
        plan["series"].append(dict(theory=theory,lessons=tasks,provided=provided,
                  transfers=dict(usage=([task((api["PREFIX"]+"сырьё слева для второй позиции склейки?",api["TEXT"]))] if k==0 else []),
                      concept=concepts,composition=[transfer]),familiar=familiar,special=controls))
    for key,value in (("plan",plan),("bank",bank)):
        (root/(key+".json")).write_bytes(encode(value)+b"\n")


if __name__=="__main__":
    root = Path(sys.argv[1]).resolve()
    if Path("D:/SkynetVS-Lab").resolve() not in root.parents:
        raise ValueError("use a new public lab directory")
    build(root)
