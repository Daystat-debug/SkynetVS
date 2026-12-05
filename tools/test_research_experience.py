"""Replay and invalidation controls on isolated historical source, without final rubrics."""
import argparse
from copy import deepcopy
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import build_research_experience as build


def controls():
    mem=build.memory
    data=build.fixtures.read(build.DIR/"acquisition.json")[0]
    original=data["source"]
    changed=original.replace("return seal_copy(True)","return seal_copy(False)")
    assert changed!=original
    assert build.program_shape(original)==build.program_shape(original.replace("seal_copy","other_fn"))
    question=next(q["question"] for q in data["questions"] if q["id"]=="A04")
    view=build.fixtures.read(build.DIR/"policy.json")
    fingerprint=mem.digest(view)
    with tempfile.TemporaryDirectory() as tmp:
        root=build.fixtures.clone(tmp)
        src=build.fixture(root,original)
        auditor=build.receipts.Auditor(src)
        result,decision=mem.investigate(root,question,"exact",6,view)
        assert decision["selection"]["sequence_reproduced"] and auditor.admit(result)["direct"]==[0]
        forged=deepcopy(result)
        index=next(i for i,f in enumerate(forged["facts"]) if f["kind"]=="compatible")
        forged["facts"][index]["kind"]="excluded"
        assert index in auditor.admit(forged)["unverified"]
        for alteration in ("path","end"):
            forged=deepcopy(result)
            ref=next(iter(forged["references"].values()))
            ref[alteration]="../outside" if alteration=="path" else ref["end"]+1
            try:
                auditor.admit(forged)
            except mem.core.host.Rejected:
                pass
            else:
                raise AssertionError("unissued_reference_admitted")
        assert auditor.admit(dict(result,state="failed"))["utility"] is None
        new=build.fixture(root,changed)
        checker=build.receipts.Auditor(new)
        assert checker.admit(result)["technical"]
        changed_result,changed_choice=mem.investigate(root,question,"exact",6,view)
        assert new.commit!=src.commit and not checker.admit(changed_result)["direct"]
        assert (changed_choice["selection"] or {}).get("origin")!="exact_research"
        assert any(f["kind"]=="excluded" for f in changed_result["facts"])
        # An unsuccessful route is local. The general policy must still permit fresh success.
        current=build.fixture(root,original+"\n# Independent synthetic revision\n")
        recovered,policy_choice=mem.investigate(root,question,"pooled",6,view)
        assert build.receipts.Auditor(current).admit(recovered)["direct"]==[0]
        assert mem.digest(view)==fingerprint
        return dict(exact=decision,changed=changed_choice,recovered=policy_choice,
                    snapshots=[src.commit,new.commit,current.commit],
                    states=[r["state"] for r in (result,changed_result,recovered)],
                    checks=["same_sequence","rename_split","forged_relation","altered_span",
                            "outside_scope","failure_not_semantic","stale_snapshot","new_refutation",
                            "recovered_fresh_fact","no_self_reinforcement"])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("record","verify"))
    args=parser.parse_args()
    result=controls()
    build.archive("boundaries.json",result,args.mode=="record")
    print(result["states"],len(result["checks"]),"checks")
